"""Only uses the shared isolated PostgreSQL fixture; never sends real email."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import secrets
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from app.main import app
from app.models import User, EmailVerification, RateBucket, now
from app.security import cipher, digest, verify_password
from app import config
from app.email_worker import process_one

ORIGIN={'Origin':'http://localhost:5173'}
EMAIL='alice@example.com'
PASSWORD='test signup password'

@pytest.fixture
def email_db(isolated,monkeypatch):
    settings=config.get_settings()
    settings.email_mode='development'
    monkeypatch.setattr('app.email_identity.get_settings',lambda:settings)
    monkeypatch.setattr('app.email_worker.get_settings',lambda:settings)
    return isolated[0]

def register(email=EMAIL,password=PASSWORD):
    return TestClient(app).post('/api/v1/auth/register',headers=ORIGIN,json={'email':email,'password':password})

def token(engine):
    with Session(engine) as db:
        row=db.scalar(select(EmailVerification))
        url=cipher().decrypt(row.encrypted_message.encode()).decode()
        raw=url.split('#verify-email=')[1]
        assert row.token_hash==digest(raw) and raw not in row.encrypted_message
        assert url.startswith('http://localhost:5173/#verify-email=')
        return raw

def redeem(raw):
    return TestClient(app).post('/api/v1/auth/verify-email',headers=ORIGIN,json={'token':raw})

def test_registration_race_never_overwrites(email_db):
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda p:register(' Alice@Example.com ',p),[PASSWORD,'another safe password']))
    assert [r.status_code for r in responses]==[202,202]
    assert responses[0].json()==responses[1].json()
    with Session(email_db) as db:
        users=db.scalars(select(User).where(User.email==EMAIL)).all()
        assert len(users)==1 and not users[0].demo_compat and users[0].email_verified_at is None
        original=users[0].password_hash
    assert register(password='replacement password').status_code==202
    with Session(email_db) as db:
        assert db.scalar(select(User.password_hash).where(User.email==EMAIL))==original
        from sqlalchemy.exc import IntegrityError
        db.add(User(email=' ALICE@EXAMPLE.COM ',password_hash=original,totp_encrypted=''))
        with pytest.raises(IntegrityError): db.commit()
        db.rollback()

def test_lifecycle_scanner_and_concurrent_redemption(email_db):
    assert register().status_code==202
    raw=token(email_db)
    client=TestClient(app)
    assert client.get('/api/v1/auth/verify-email',params={'token':raw}).status_code==405
    assert client.get('/api/v1/auth/status').status_code==401
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses=list(pool.map(lambda _:redeem(raw).status_code,range(2)))
    assert sorted(statuses)==[200,400]
    assert redeem(raw).status_code==400
    with Session(email_db) as db:
        assert db.scalar(select(User).where(User.email==EMAIL)).email_verified_at is not None
        assert db.scalar(select(EmailVerification)) is None

@pytest.mark.parametrize('invalid',['expired','purpose','random','resend'])
def test_invalid_tokens_and_resend(email_db,invalid):
    register(); raw=token(email_db)
    with Session(email_db) as db:
        row=db.scalar(select(EmailVerification))
        if invalid=='expired': row.expires_at=now()-timedelta(seconds=1)
        if invalid=='purpose': row.purpose='reset_password'
        db.commit()
    if invalid=='random': raw=secrets.token_urlsafe(32)
    if invalid=='resend':
        response=TestClient(app).post('/api/v1/auth/resend',headers=ORIGIN,json={'email':EMAIL})
        assert response.status_code==202 and token(email_db)!=raw
    assert redeem(raw).status_code==400

@pytest.mark.parametrize('verified',[False,True])
def test_pending_session_isolation(email_db,verified):
    register()
    if verified: assert redeem(token(email_db)).status_code==200
    client=TestClient(app)
    response=client.post('/api/v1/auth/login',headers=ORIGIN,json={'email':EMAIL.upper(),'password':PASSWORD})
    assert response.status_code==200
    assert response.json()['account_status']==('pending_account' if verified else 'pending_email')
    csrf={**ORIGIN,'X-CSRF-Token':response.json()['csrf_token']}
    for path in ['/instructions','transactions','notifications','audit','organizations/unknown/members']:
        assert client.get('/api/v1/'+path.lstrip('/')).status_code==403
    assert client.post('/api/v1/auth/step-up',headers=csrf,json={'code':'000000'}).status_code==403
    assert client.get('/api/v1/auth/status').json()['email_verified']==verified
    assert client.post('/api/v1/auth/logout',headers=csrf).status_code==204
    assert client.get('/api/v1/auth/status').status_code==401

def test_enumeration_and_persistent_resend_limits(email_db):
    register(); client=TestClient(app)
    known=client.post('/api/v1/auth/resend',headers=ORIGIN,json={'email':EMAIL})
    unknown=client.post('/api/v1/auth/resend',headers=ORIGIN,json={'email':'unknown@example.com'})
    assert known.status_code==unknown.status_code==202 and known.json()==unknown.json()
    assert EMAIL not in known.text and 'token' not in known.text
    assert client.post('/api/v1/auth/resend',headers=ORIGIN,json={'email':EMAIL}).status_code==202
    assert TestClient(app).post('/api/v1/auth/resend',headers=ORIGIN,json={'email':EMAIL}).status_code==429
    with Session(email_db) as db: assert db.scalar(select(func.count()).select_from(RateBucket))>0

def test_delivery_failure_retry_and_acceptance_not_verification(email_db,monkeypatch):
    register(); raw=token(email_db)
    def fail(*args): raise RuntimeError('sensitive provider error '+raw)
    monkeypatch.setattr('app.email_worker.deliver',fail)
    for attempt in range(3):
        assert process_one(email_db)
        with Session(email_db) as db:
            row=db.scalar(select(EmailVerification)); assert row.attempts==attempt+1
            assert raw not in (row.encrypted_message or '')
            row.next_attempt_at=now(); db.commit()
    with Session(email_db) as db:
        row=db.scalar(select(EmailVerification)); assert row.delivery_status=='failed' and row.encrypted_message is None
    client=TestClient(app)
    client.post('/api/v1/auth/resend',headers=ORIGIN,json={'email':EMAIL})
    monkeypatch.setattr('app.email_worker.deliver',lambda *args:'provider_accepted')
    assert process_one(email_db)
    with Session(email_db) as db:
        assert db.scalar(select(User).where(User.email==EMAIL)).email_verified_at is None
        row=db.scalar(select(EmailVerification)); assert row.delivery_status=='provider_accepted' and row.encrypted_message is None

def test_development_suppression_and_demo_policy(email_db):
    register(); assert process_one(email_db)
    with Session(email_db) as db:
        assert db.scalar(select(EmailVerification)).delivery_status=='development_suppressed'
    client=TestClient(app)
    result=client.post('/api/v1/auth/login',headers=ORIGIN,json={'email':'requester@demo','password':'test password'})
    assert result.json()['demo_compatibility'] and not result.json()['email_verified']
    config.get_settings().demo_login_enabled=False
    assert client.get('/api/v1/instructions').status_code==403


def test_resend_and_redemption_race(email_db):
    register(); old=token(email_db)
    def resend():
        return TestClient(app).post('/api/v1/auth/resend',headers=ORIGIN,json={'email':EMAIL})
    with ThreadPoolExecutor(max_workers=2) as pool:
        redemption=pool.submit(redeem,old)
        replacement=pool.submit(resend)
        result=redemption.result()
        assert replacement.result().status_code==202
    with Session(email_db) as db:
        user=db.scalar(select(User).where(User.email==EMAIL))
        row=db.get(EmailVerification,user.id)
        if result.status_code==200:
            assert user.email_verified_at is not None and row is None
        else:
            assert result.status_code==400 and user.email_verified_at is None
            assert row.token_hash!=digest(old)
    assert redeem(old).status_code==400
