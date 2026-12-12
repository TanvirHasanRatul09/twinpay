import hmac
import secrets
import time
from dataclasses import dataclass
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Request, Response, Query
from pydantic import BaseModel, Field, ConfigDict, field_validator
from sqlalchemy import select, delete, text, func
from cryptography.fernet import InvalidToken
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from app.access_policy import company_identity_allowed
from app.config import get_settings
from app.db import get_engine
from app.models import User, Membership, Organization, SessionRecord, AuditEvent, RateBucket, PlatformAuthority, GovernanceEvent, now
from app.security import password_hash, verify_password, digest, csrf_token, cipher, verify_totp

router = APIRouter(prefix='/api/v1')
COOKIE = 'twinpay_session'
# Equal-cost password verification for unknown accounts; no user enumeration response.
DUMMY_HASH = password_hash(secrets.token_urlsafe(24))

def database():
    try:
        engine = get_engine()
    except ValueError:
        raise HTTPException(503, 'Database is not configured')
    with Session(engine) as db:
        yield db

def require_origin(request: Request):
    if request.headers.get('origin') not in get_settings().trusted_frontend_origins:
        raise HTTPException(403, 'Untrusted request origin')

def rate_limit(db: Session, key: str, limit: int):
    # Shared across processes. A committed attempt survives failed authentication.
    window = int(time.time() // 300)
    key_hash = digest(key)
    statement = insert(RateBucket).values(key=key_hash, window=window, count=1)
    statement = statement.on_conflict_do_update(index_elements=['key','window'], set_={'count': RateBucket.count+1}).returning(RateBucket.count)
    count = db.execute(statement).scalar_one()
    db.execute(delete(RateBucket).where(RateBucket.window < window-2))
    db.commit()
    if count > limit:
        raise HTTPException(429, 'Too many attempts. Try again in five minutes.')

@dataclass
class Actor:
    user: User
    membership: Membership
    organization: Organization
    session: SessionRecord
    raw_token: str

def actor(request: Request, db: Session = Depends(database)):
    raw = request.cookies.get(COOKIE, '')
    if not raw: raise HTTPException(401, 'Login required')
    record = db.get(SessionRecord, digest(raw))
    if record is None or record.expires_at <= now(): raise HTTPException(401, 'Session expired')
    user = db.get(User, record.user_id)
    platform=db.get(PlatformAuthority,user.id) if user else None
    if platform and platform.active: raise HTTPException(403,'Platform authority grants no company access')
    membership = db.scalar(select(Membership).where(Membership.user_id == record.user_id))
    if user and not user.demo_compat and not company_identity_allowed(user,membership): raise HTTPException(403,'Account has no approved organization access')
    if user is None or membership is None or not user.active or not membership.active:
        raise HTTPException(401, 'Session revoked')
    if not company_identity_allowed(user,membership): raise HTTPException(403,'Account has no approved organization access')
    if record.user_revision != user.auth_revision or record.membership_revision != membership.auth_revision:
        raise HTTPException(401, 'Session revoked')
    org = db.get(Organization, membership.organization_id)
    if org is None or not org.eligible: raise HTTPException(403, 'Organization unavailable')
    return Actor(user, membership, org, record, raw)

def mutation(request: Request, current: Actor = Depends(actor)):
    require_origin(request)
    if not hmac.compare_digest(request.headers.get('x-csrf-token',''), csrf_token(current.raw_token)):
        raise HTTPException(403, 'CSRF validation failed')
    return current

def require_role(current: Actor, roles: set[str]):
    if current.membership.role not in roles: raise HTTPException(403, 'Action not permitted')

def require_step_up(current: Actor):
    if current.session.step_up_at is None or not 0 <= (now()-current.session.step_up_at).total_seconds() <= get_settings().step_up_seconds:
        raise HTTPException(403, 'Fresh TOTP verification required')

def identity(current: Actor):
    return {'mfa_enabled':bool(current.user.totp_encrypted), 'account_status':'organization_access', 'email_verified':current.user.email_verified_at is not None, 'demo_compatibility':current.user.demo_compat, 'email': current.user.email, 'organization': {'id':current.organization.id, 'name':current.organization.name,'kind':current.organization.kind}, 'role':current.membership.role,
            'csrf_token':csrf_token(current.raw_token), 'step_up_valid':current.session.step_up_at is not None and (now()-current.session.step_up_at).total_seconds() <= get_settings().step_up_seconds,
            'platform_authority':False, 'notices':[current.organization.review_status,'BANK_OWNERSHIP_NOT_VERIFIED']}

def audit(db, current, event, ref):
    db.add(AuditEvent(organization_id=current.organization.id, actor_id=current.user.id, event=event, object_ref=ref))

@router.get('/audit')
def audit_history(current: Actor = Depends(actor), db: Session = Depends(database), limit: int = Query(default=50,ge=1,le=100), offset: int = Query(default=0,ge=0,le=10000)):
    require_role(current, {'reviewer'})
    rows = db.execute(select(AuditEvent, User.email).outerjoin(User, User.id == AuditEvent.actor_id)
        .where(AuditEvent.organization_id == current.organization.id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(limit).offset(offset)).all()
    return [{'id': event.id, 'actor_email': email or 'SYSTEM', 'event': event.event,
             'object_ref': event.object_ref, 'created_at': event.created_at} for event, email in rows]

class Login(BaseModel):
    model_config = ConfigDict(extra='forbid')
    @field_validator('email')
    @classmethod
    def normalize(cls, value):
        from app.email_identity import normalize_email
        return normalize_email(value, demo=True)

    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=256)

class StepUp(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(min_length=6, max_length=6, pattern=r'^[0-9]{6}$')

@router.post('/auth/login')
def login(body: Login, request: Request, response: Response, db: Session = Depends(database)):
    require_origin(request)
    try:
        cipher()
    except (RuntimeError, ValueError):
        raise HTTPException(503, 'Authenticator configuration unavailable')
    email = body.email.strip().lower()
    rate_limit(db, 'login-ip:' + (request.client.host if request.client else 'unknown'), 30)
    rate_limit(db, 'login-account:' + email, 10)
    user = db.scalar(select(User).where(func.lower(func.btrim(User.email)) == email).with_for_update())
    valid = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if not valid or user is None or not user.active: raise HTTPException(401, 'Invalid credentials')
    member = db.scalar(select(Membership).where(Membership.user_id == user.id).with_for_update())
    org = db.get(Organization, member.organization_id) if member else None
    if user.demo_compat and not get_settings().demo_login_enabled: raise HTTPException(401, 'Invalid credentials')
    if user.demo_compat and (member is None or not member.active or org is None or not org.eligible): raise HTTPException(401, 'Invalid credentials')
    old = request.cookies.get(COOKIE)
    if old: db.execute(delete(SessionRecord).where(SessionRecord.token_hash == digest(old)))
    token = secrets.token_urlsafe(32)
    hours = get_settings().session_hours
    record = SessionRecord(token_hash=digest(token), user_id=user.id, user_revision=user.auth_revision, membership_revision=member.auth_revision if member else 0, expires_at=now()+timedelta(hours=hours))
    db.add(record)
    current = Actor(user,member,org,record,token)
    if member and org: audit(db,current,'LOGIN',user.id)
    db.commit()
    response.set_cookie(COOKIE,token,httponly=True,secure=get_settings().cookie_secure,samesite='strict',max_age=hours*3600,path='/api/v1')
    response.headers['Cache-Control']='no-store'
    authority=db.get(PlatformAuthority,user.id)
    return account_identity(current,platform=bool(authority and authority.active))

def account_session(request: Request, db: Session = Depends(database)):
    raw=request.cookies.get(COOKIE,'')
    record=db.get(SessionRecord,digest(raw)) if raw else None
    user=db.get(User,record.user_id) if record else None
    if not record or record.expires_at<=now() or not user or not user.active or record.user_revision!=user.auth_revision:
        raise HTTPException(401,'Login required')
    return user,record,raw

def account_mutation(request: Request, credentials=Depends(account_session)):
    require_origin(request)
    if not hmac.compare_digest(request.headers.get('x-csrf-token',''),csrf_token(credentials[2])):
        raise HTTPException(403,'CSRF validation failed')
    return credentials


def account_identity(current,*,platform=False):
    user=current.user
    if not platform and company_identity_allowed(user,current.membership) and current.organization and current.organization.eligible and current.session.membership_revision==current.membership.auth_revision:
        return identity(current)
    account_status='platform_review' if platform else 'pending_account' if user.email_verified_at else 'pending_email'
    if not platform and current.membership and (current.membership.access_approved or not current.membership.active):
        if current.organization and not current.organization.eligible: account_status='organization_suspended'
        elif not current.membership.active: account_status='membership_revoked'
    result={'mfa_enabled':bool(user.totp_encrypted),'step_up_valid':current.session.step_up_at is not None and 0 <= (now()-current.session.step_up_at).total_seconds() <= get_settings().step_up_seconds,
            'email':user.email,'email_verified':user.email_verified_at is not None,'account_status':account_status,
            'platform_authority':platform,'demo_compatibility':user.demo_compat,'csrf_token':csrf_token(current.raw_token)}
    if current.organization and account_status in ('organization_suspended','membership_revoked'):
        result['organization']={'id':current.organization.id,'name':current.organization.name}
    return result

@router.get('/auth/me')
@router.get('/auth/status')
def me(request: Request, credentials=Depends(account_session), db: Session=Depends(database)):
    user,record,raw=credentials
    if user.demo_compat: return identity(actor(request,db))
    member=db.scalar(select(Membership).where(Membership.user_id==user.id))
    org=db.get(Organization,member.organization_id) if member else None
    authority=db.get(PlatformAuthority,user.id)
    return account_identity(Actor(user,member,org,record,raw),platform=bool(authority and authority.active))

@router.post('/auth/logout', status_code=204)
def logout(request: Request, response: Response, credentials=Depends(account_session), db: Session=Depends(database)):
    require_origin(request)
    user,record,raw=credentials
    if not hmac.compare_digest(request.headers.get('x-csrf-token',''),csrf_token(raw)):
        raise HTTPException(403,'CSRF validation failed')
    if user.demo_compat:
        member=db.scalar(select(Membership).where(Membership.user_id==user.id))
        org=db.get(Organization,member.organization_id) if member else None
        if org: audit(db,Actor(user,member,org,record,raw),'LOGOUT',user.id)
    db.delete(record); db.commit()
    response.delete_cookie(COOKIE,path='/api/v1',secure=get_settings().cookie_secure,httponly=True,samesite='strict')

@router.post('/auth/step-up')
def step_up(body: StepUp, request: Request, response: Response, credentials=Depends(account_mutation), db: Session = Depends(database)):
    if not credentials[0].demo_compat:
        from app.mfa import account_step_up
        return account_step_up(body,request,response,credentials,db)
    current = actor(request,db)
    user_id = current.user.id
    rate_limit(db,'totp:' + user_id,5)
    # Reload under lock after rate_limit commits; serializes reuse across sessions.
    user = db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
    member = db.scalar(select(Membership).where(Membership.user_id == user_id).with_for_update().execution_options(populate_existing=True))
    record = db.scalar(select(SessionRecord).where(SessionRecord.token_hash == current.session.token_hash).with_for_update().execution_options(populate_existing=True))
    if not user or not member or not record or not user.active or not member.active or user.auth_revision != record.user_revision or member.auth_revision != record.membership_revision or record.expires_at <= now():
        raise HTTPException(401,'Session revoked')
    try:
        secret = cipher().decrypt(user.totp_encrypted.encode()).decode()
    except (InvalidToken, RuntimeError, ValueError):
        raise HTTPException(503, 'Authenticator configuration unavailable')
    accepted = verify_totp(secret,body.code,user.last_totp_step)
    if accepted is None: raise HTTPException(401,'Invalid or already used code')
    user.last_totp_step=accepted
    record.step_up_at=now()
    audit(db,current,'STEP_UP',user.id)
    db.commit()
    return {'status':'verified','expires_in':get_settings().step_up_seconds}

@router.get('/organizations/{organization_id}')
def organization(organization_id: str, current: Actor = Depends(actor)):
    if organization_id != current.organization.id: raise HTTPException(404,'Organization not found')
    return {'id':current.organization.id,'name':current.organization.name,'kind':current.organization.kind,'review_status':current.organization.review_status,'bank_ownership_verified':False}

@router.get('/organizations/{organization_id}/members')
def members(organization_id: str, current: Actor = Depends(actor), db: Session = Depends(database)):
    if organization_id != current.organization.id: raise HTTPException(404,'Organization not found')
    require_role(current,{'reviewer'})
    return [{'id':m.id,'email':u.email,'role':m.role,'active':m.active,'auth_revision':m.auth_revision,'access_approved':m.access_approved,'email_verified':u.email_verified_at is not None,'mfa_enabled':bool(u.totp_encrypted),'demo_compatibility':u.demo_compat} for m,u in db.execute(select(Membership,User).join(User,Membership.user_id==User.id).where(Membership.organization_id==organization_id))]

@router.post('/memberships/{membership_id}/revoke')
def revoke(membership_id: str, current: Actor = Depends(mutation), db: Session = Depends(database)):
    require_role(current,{'reviewer'})
    require_step_up(current)
    lock_organizations(db,[current.organization.id])
    target = db.get(Membership,membership_id)
    if target is None or target.organization_id != current.organization.id: raise HTTPException(404,'Membership not found')
    if target.user_id == current.user.id: raise HTTPException(409,'Cannot revoke your own reviewer membership')
    # Stable user/membership order serializes caller revocation with this action.
    user_ids = sorted([current.user.id,target.user_id])
    db.scalars(select(User).where(User.id.in_(user_ids)).order_by(User.id).with_for_update().execution_options(populate_existing=True)).all()
    db.scalars(select(Membership).where(Membership.user_id.in_(user_ids)).order_by(Membership.user_id).with_for_update().execution_options(populate_existing=True)).all()
    record = db.scalar(select(SessionRecord).where(SessionRecord.token_hash==current.session.token_hash).with_for_update().execution_options(populate_existing=True))
    if not record or not current.user.active or not current.membership.active or record.user_revision != current.user.auth_revision or record.membership_revision != current.membership.auth_revision or record.expires_at <= now():
        raise HTTPException(401,'Session revoked')
    require_role(current,{'reviewer'})
    require_step_up(current)
    if target.active:
        target.active=False
        target.auth_revision+=1
        db.get(User,target.user_id).auth_revision+=1
        db.add(GovernanceEvent(actor_id=current.user.id,subject_id=target.user_id,organization_id=current.organization.id,event='MEMBERSHIP_REVOKED',object_ref=target.id,reason='Authorized reviewer revoked membership',details={'role':target.role,'active':False,'membership_revision':target.auth_revision}))
        db.execute(delete(SessionRecord).where(SessionRecord.user_id==target.user_id))
        audit(db,current,'MEMBERSHIP_REVOKED',target.id)
        audit(db,current,'EVIDENCE_INVALIDATED',target.id)
    db.commit()
    return {'status':'revoked'}


def lock_actor(db: Session,current: Actor):
    """Refresh authorization while holding the locks used by revocation."""
    lock_organizations(db,[current.organization.id])
    user=db.scalar(select(User).where(User.id==current.user.id).with_for_update().execution_options(populate_existing=True))
    member=db.scalar(select(Membership).where(Membership.id==current.membership.id).with_for_update().execution_options(populate_existing=True))
    record=db.scalar(select(SessionRecord).where(SessionRecord.token_hash==current.session.token_hash).with_for_update().execution_options(populate_existing=True))
    if not user or not member or not record or not user.active or not member.active or record.expires_at<=now() or record.user_revision!=user.auth_revision or record.membership_revision!=member.auth_revision:
        raise HTTPException(401,'Session revoked')
    org=db.get(Organization,member.organization_id,populate_existing=True)
    if not org or not org.eligible: raise HTTPException(403,'Organization unavailable')
    authority=db.get(PlatformAuthority,user.id)
    if not company_identity_allowed(user,member) or (authority and authority.active): raise HTTPException(403,'Company access unavailable')
    return Actor(user,member,org,record,current.raw_token)


def lock_organizations(db: Session, organization_ids):
    # All review/activation/revocation operations use this scope before identity/row locks.
    for organization_id in sorted(set(organization_ids)):
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))"),{'scope':'twinpay:organization:'+organization_id})
