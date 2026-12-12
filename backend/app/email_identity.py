"""Mailbox verification. GET never redeems; public responses never contain tokens."""
import re
import secrets
from datetime import timedelta
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field, ConfigDict, field_validator
from sqlalchemy import select, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session
from app.auth import router, database, require_origin, rate_limit
from app.config import get_settings
from app.models import User, EmailVerification, now, uid
from app.security import cipher, digest, password_hash

def generic_response():
    development = get_settings().email_mode == 'development'
    return {'message': ('DEVELOPMENT MODE: no email will be sent. ' if development else '') +
            'If eligible, verification instructions will be sent. Check your inbox.',
            'status':'accepted', 'delivery_mode':'development_no_email' if development else 'email'}

def normalize_email(value: str, *, demo=False):
    value = value.strip().lower()
    local, sep, domain = value.partition('@')
    if (not sep or len(value)>160 or len(local)>64 or not local or local.startswith('.') or local.endswith('.')
        or '..' in local or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+", local)
        or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', domain)
        or any(not label or len(label)>63 or label.startswith('-') or label.endswith('-') for label in domain.split('.'))
        or (not demo and ('.' not in domain or len(domain.rsplit('.',1)[1])<2))):
        raise ValueError('Invalid email')
    return value

class EmailInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(min_length=3, max_length=160)
    @field_validator('email')
    @classmethod
    def email_address(cls, value): return normalize_email(value)

class Signup(EmailInput):
    password: str = Field(min_length=12, max_length=256)

class Redeem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    token: str = Field(pattern=r'^[A-Za-z0-9_-]{43}$')

def available():
    settings = get_settings()
    if settings.email_mode == 'disabled': raise HTTPException(503, 'Email registration is not enabled')
    try: cipher()
    except (ValueError, RuntimeError): raise HTTPException(503, 'Email configuration unavailable')
    if settings.email_mode == 'smtp' and not (settings.email_smtp_host and settings.email_from):
        raise HTTPException(503, 'Email configuration unavailable')

def limits(db, request, email, operation):
    rate_limit(db, operation+':ip:'+(request.client.host if request.client else 'unknown'), 20)
    rate_limit(db, 'email-send:account:'+email, 3)

def issue(db, user):
    token = secrets.token_urlsafe(32)
    settings = get_settings()
    # Fragment is not sent in HTTP access logs or Referer. Explicit POST required.
    url = settings.email_public_origin + '/#verify-email=' + token
    row = db.get(EmailVerification, user.id)
    if row is None:
        row = EmailVerification(user_id=user.id)
        db.add(row)
    row.token_hash=digest(token); row.purpose='verify_email'
    row.expires_at=now()+timedelta(minutes=settings.email_token_minutes)
    row.encrypted_message=cipher().encrypt(url.encode()).decode()
    row.attempts=0; row.next_attempt_at=now(); row.delivery_status='queued'

@router.post('/auth/register', status_code=202)
def register(body: Signup, request: Request, db: Session=Depends(database)):
    require_origin(request); available(); limits(db,request,body.email,'register')
    hashed = password_hash(body.password)
    user_id = db.execute(insert(User).values(id=uid(), email=body.email,password_hash=hashed,totp_encrypted='',demo_compat=False)
        .on_conflict_do_nothing().returning(User.id)).scalar_one_or_none()
    if user_id: issue(db, db.get(User,user_id))
    db.commit()
    return generic_response()

@router.post('/auth/resend', status_code=202)
def resend(body: EmailInput, request: Request, db: Session=Depends(database)):
    require_origin(request); available(); limits(db,request,body.email,'resend')
    user=db.scalar(select(User).where(func.lower(func.btrim(User.email))==body.email).with_for_update())
    if user and user.active and not user.demo_compat and user.email_verified_at is None: issue(db,user)
    db.commit()
    return generic_response()

@router.post('/auth/verify-email')
def redeem(body: Redeem, request: Request, db: Session=Depends(database)):
    require_origin(request)
    rate_limit(db,'verify:ip:'+(request.client.host if request.client else 'unknown'),30)
    # Lock user before token, same order as resend/worker; recheck after lock.
    user_id=db.scalar(select(EmailVerification.user_id).where(EmailVerification.token_hash==digest(body.token)))
    user=db.scalar(select(User).where(User.id==user_id).with_for_update()) if user_id else None
    row=db.get(EmailVerification,user_id,populate_existing=True) if user else None
    if (not row or row.token_hash!=digest(body.token) or row.purpose!='verify_email' or row.expires_at<=now()
        or user.email_verified_at is not None or not user.active or user.demo_compat):
        raise HTTPException(400,'Verification link is invalid or expired. Request a new link.')
    user.email_verified_at=now()
    db.delete(row); db.commit()
    return {'status':'email_verified', 'message':'Email verified. Sign in to view your pending account.'}
