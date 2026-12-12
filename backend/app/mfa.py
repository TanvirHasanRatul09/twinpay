"""TOTP enrollment for verified account-only identities. No recovery or replacement."""
import base64
import json
import secrets
from datetime import timedelta
from urllib.parse import quote, urlencode
from cryptography.fernet import InvalidToken
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, delete
from sqlalchemy.orm import Session
from app.auth import (router, database, account_mutation, account_session, rate_limit,
                      account_identity, Actor, COOKIE)
from app.config import get_settings
from app.models import User, Membership, Organization, PlatformAuthority, SessionRecord, MFAEnrollment, now
from app.security import cipher, verify_password, verify_totp, digest


class EnrollmentStart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    password: str = Field(min_length=1,max_length=256)


class EnrollmentConfirm(BaseModel):
    model_config = ConfigDict(extra='forbid')
    code: str = Field(min_length=6,max_length=6,pattern=r'^[0-9]{6}$')


def locked_account(db, credentials):
    # rate_limit commits; authorization is reloaded after those commits under locks.
    prior_user,prior_record,raw=credentials
    user=db.scalar(select(User).where(User.id==prior_user.id).with_for_update().execution_options(populate_existing=True))
    record=db.scalar(select(SessionRecord).where(SessionRecord.token_hash==digest(raw)).with_for_update().execution_options(populate_existing=True))
    if not user or not user.active or not record or record.user_id!=user.id or record.expires_at<=now() or record.user_revision!=user.auth_revision:
        raise HTTPException(401,'Session revoked')
    if user.demo_compat: raise HTTPException(403,'Demo authenticators are managed by private provisioning')
    if user.email_verified_at is None: raise HTTPException(403,'Verify your email before enrolling an authenticator')
    return user,record,raw


def limit(db,request,user_id,operation):
    rate_limit(db,'mfa:'+operation+':ip:'+(request.client.host if request.client else 'unknown'),30)
    # Confirmation and step-up share a single replay/guessing budget.
    rate_limit(db,('mfa-start:' if operation=='start' else 'totp:')+user_id,3 if operation=='start' else 5)


def encrypt_pending(secret,user_id,session_hash):
    return cipher().encrypt(json.dumps({'secret':secret,'user_id':user_id,'session_hash':session_hash}).encode()).decode()


def pending_secret(row):
    payload=json.loads(cipher().decrypt(row.encrypted_secret.encode()))
    if payload['user_id']!=row.user_id or payload['session_hash']!=row.session_hash:
        raise ValueError('Enrollment binding mismatch')
    return payload['secret']


def rotate(db,user,record,response,*,revoke_all=False,step_up_at=None):
    expiry=record.expires_at
    if revoke_all:
        user.auth_revision+=1
        db.execute(delete(SessionRecord).where(SessionRecord.user_id==user.id))
    else:
        db.delete(record)
    raw=secrets.token_urlsafe(32)
    fresh=SessionRecord(token_hash=digest(raw),user_id=user.id,user_revision=user.auth_revision,
                        membership_revision=record.membership_revision,expires_at=expiry,step_up_at=step_up_at)
    db.add(fresh)
    db.commit()
    response.set_cookie(COOKIE,raw,httponly=True,secure=get_settings().cookie_secure,samesite='strict',
                        max_age=max(1,int((expiry-now()).total_seconds())),path='/api/v1')
    member=db.scalar(select(Membership).where(Membership.user_id==user.id))
    org=db.get(Organization,member.organization_id) if member else None
    authority=db.get(PlatformAuthority,user.id)
    return account_identity(Actor(user,member,org,fresh,raw),platform=bool(authority and authority.active))


@router.get('/auth/mfa/status')
def status(credentials=Depends(account_session),db: Session=Depends(database)):
    user,record,raw=credentials
    pending=db.get(MFAEnrollment,user.id)
    return {'enabled':bool(user.totp_encrypted),
            'enrollment_pending':bool(pending and pending.session_hash==record.token_hash and pending.expires_at>now()),
            'step_up_valid':record.step_up_at is not None and 0 <= (now()-record.step_up_at).total_seconds() <= get_settings().step_up_seconds}


@router.post('/auth/mfa/enroll')
def enroll(body: EnrollmentStart,request: Request,credentials=Depends(account_mutation),db: Session=Depends(database)):
    limit(db,request,credentials[0].id,'start')
    user,record,raw=locked_account(db,credentials)
    if user.totp_encrypted: raise HTTPException(409,'An authenticator is already enabled; replacement is unavailable')
    if not verify_password(body.password,user.password_hash): raise HTTPException(401,'Invalid credentials')
    pending=db.get(MFAEnrollment,user.id)
    if pending and pending.expires_at>now():
        raise HTTPException(409,'Enrollment already in progress. Confirm in the original session or wait for it to expire.')
    if pending:
        db.delete(pending); db.flush()
    secret=base64.b32encode(secrets.token_bytes(20)).decode()
    expires_at=now()+timedelta(minutes=get_settings().mfa_enrollment_minutes)
    try: encrypted=encrypt_pending(secret,user.id,record.token_hash)
    except (RuntimeError,ValueError): raise HTTPException(503,'Authenticator configuration unavailable')
    db.add(MFAEnrollment(user_id=user.id,session_hash=record.token_hash,encrypted_secret=encrypted,expires_at=expires_at))
    db.commit()
    uri='otpauth://totp/'+quote('TWINPAY:'+user.email,safe='')+'?'+urlencode({'secret':secret,'issuer':'TWINPAY','algorithm':'SHA1','digits':6,'period':30})
    # Only this deliberate, password-authorized setup response contains the new secret.
    return {'secret':secret,'otpauth_uri':uri,'expires_at':expires_at,'status':'confirmation_required'}


@router.post('/auth/mfa/confirm')
def confirm(body: EnrollmentConfirm,request: Request,response: Response,credentials=Depends(account_mutation),db: Session=Depends(database)):
    limit(db,request,credentials[0].id,'confirm')
    user,record,raw=locked_account(db,credentials)
    if user.totp_encrypted: raise HTTPException(409,'An authenticator is already enabled; replacement is unavailable')
    pending=db.get(MFAEnrollment,user.id)
    if not pending or pending.session_hash!=record.token_hash or pending.expires_at<=now():
        raise HTTPException(400,'Enrollment is unavailable or expired. Start again.')
    try:
        secret=pending_secret(pending)
        accepted=verify_totp(secret,body.code,user.last_totp_step)
    except (InvalidToken,RuntimeError,ValueError,KeyError,TypeError):
        raise HTTPException(503,'Authenticator configuration unavailable')
    if accepted is None: raise HTTPException(401,'Invalid or already used code')
    user.totp_encrypted=cipher().encrypt(secret.encode()).decode()
    user.last_totp_step=accepted
    db.delete(pending); db.flush()
    # Enabling MFA consumes the confirmation code but grants no step-up or company access.
    identity=rotate(db,user,record,response,revoke_all=True)
    return {'status':'enabled','identity':identity}


def account_step_up(body,request,response,credentials,db):
    limit(db,request,credentials[0].id,'step-up')
    user,record,raw=locked_account(db,credentials)
    if not user.totp_encrypted: raise HTTPException(403,'Enroll and confirm an authenticator first')
    try:
        secret=cipher().decrypt(user.totp_encrypted.encode()).decode()
        accepted=verify_totp(secret,body.code,user.last_totp_step)
    except (InvalidToken,RuntimeError,ValueError):
        raise HTTPException(503,'Authenticator configuration unavailable')
    if accepted is None: raise HTTPException(401,'Invalid or already used code')
    user.last_totp_step=accepted
    identity=rotate(db,user,record,response,step_up_at=now())
    return {'status':'verified','expires_in':get_settings().step_up_seconds,'identity':identity}
