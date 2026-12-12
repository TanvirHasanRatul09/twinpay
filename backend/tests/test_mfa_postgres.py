"""Upgrade 2 acceptance; real PostgreSQL, temporary identities, no providers."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,delete
from sqlalchemy.orm import Session
from app.main import app
from app.auth import COOKIE
from app.models import User,SessionRecord,MFAEnrollment,Membership,now
from app.security import password_hash,cipher,digest,totp,verify_totp

ORIGIN={'Origin':'http://localhost:5173'}
PASSWORD='temporary MFA test password'
EMAIL='real@example.com'
CLOCK=1800000000
STEP=CLOCK//30

@pytest.fixture
def real_account(isolated,monkeypatch):
    engine,_,organizations=isolated
    with Session(engine) as db:
        user=User(email=EMAIL,password_hash=password_hash(PASSWORD),totp_encrypted='',email_verified_at=now())
        db.add(user);db.commit();user_id=user.id
    monkeypatch.setattr('app.mfa.verify_totp',lambda secret,code,previous:verify_totp(secret,code,previous,timestamp=CLOCK))
    client,headers=login()
    return engine,user_id,client,headers,organizations


def login(email=EMAIL,password=PASSWORD):
    client=TestClient(app)
    result=client.post('/api/v1/auth/login',headers=ORIGIN,json={'email':email,'password':password})
    assert result.status_code==200
    return client,{**ORIGIN,'X-CSRF-Token':result.json()['csrf_token']}


def start(client,headers):
    result=client.post('/api/v1/auth/mfa/enroll',headers=headers,json={'password':PASSWORD})
    assert result.status_code==200
    assert result.headers['Cache-Control']=='no-store'
    return result.json()['secret']


def confirm(client,headers,secret):
    return client.post('/api/v1/auth/mfa/confirm',headers=headers,json={'code':totp(secret,STEP)})


def enabled(real_account):
    engine,user_id,client,headers,organizations=real_account
    secret=start(client,headers)
    response=confirm(client,headers,secret)
    assert response.status_code==200
    headers={**ORIGIN,'X-CSRF-Token':response.json()['identity']['csrf_token']}
    return engine,user_id,client,headers,secret,organizations


def invalid_code(secret):
    forbidden={totp(secret,step) for step in (STEP-1,STEP,STEP+1)}
    return next(f'{value:06d}' for value in range(10) if f'{value:06d}' not in forbidden)


def test_enrollment_confirmation_encryption_and_response_privacy(real_account):
    engine,user_id,client,headers,_=real_account
    secret=start(client,headers)
    with Session(engine) as db:
        user=db.get(User,user_id);row=db.get(MFAEnrollment,user_id)
        assert user.totp_encrypted=='' and secret not in row.encrypted_secret
        payload=json.loads(cipher().decrypt(row.encrypted_secret.encode()))
        assert payload['user_id']==user_id and payload['session_hash']==row.session_hash
    assert client.get('/api/v1/auth/mfa/status').json()=={'enabled':False,'enrollment_pending':True,'step_up_valid':False}
    response=confirm(client,headers,secret)
    assert response.status_code==200 and response.json()['identity']['mfa_enabled']
    assert not response.json()['identity']['step_up_valid']
    for path in ('/auth/me','/auth/status','/auth/mfa/status'):
        data=client.get('/api/v1'+path)
        assert secret not in data.text
        assert all(key not in data.json() for key in ('secret','otpauth_uri','totp_encrypted','password_hash','token'))
    with Session(engine) as db:
        user=db.get(User,user_id)
        assert user.totp_encrypted!=secret and cipher().decrypt(user.totp_encrypted.encode()).decode()==secret
        assert user.last_totp_step==STEP and db.get(MFAEnrollment,user_id) is None
        assert db.scalar(select(Membership).where(Membership.user_id==user_id)) is None


def test_invalid_code_cannot_enable_mfa(real_account):
    engine,user_id,client,headers,_=real_account
    secret=start(client,headers)
    result=client.post('/api/v1/auth/mfa/confirm',headers=headers,json={'code':invalid_code(secret)})
    assert result.status_code==401
    with Session(engine) as db: assert db.get(User,user_id).totp_encrypted==''
    assert confirm(client,headers,secret).status_code==200


def test_confirmation_code_cannot_be_reused_for_step_up(real_account):
    _,_,client,headers,secret,_=enabled(real_account)
    assert client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(secret,STEP)}).status_code==401
    result=client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(secret,STEP+1)})
    assert result.status_code==200 and result.json()['identity']['step_up_valid']
    assert result.json()['expires_in']==300


def test_expired_enrollment_restarts_without_enabling(real_account):
    engine,user_id,client,headers,_=real_account
    old=start(client,headers)
    with Session(engine) as db:
        row=db.get(MFAEnrollment,user_id);row.expires_at=now()-timedelta(seconds=1);db.commit()
    assert not client.get('/api/v1/auth/mfa/status').json()['enrollment_pending']
    assert confirm(client,headers,old).status_code==400
    fresh=start(client,headers)
    assert fresh!=old
    assert confirm(client,headers,fresh).status_code==200


def test_password_origin_csrf_and_public_fields_required(real_account):
    _,_,client,headers,_=real_account
    path='/api/v1/auth/mfa/enroll'
    assert TestClient(app).post(path,headers=ORIGIN,json={'password':PASSWORD}).status_code==401
    assert client.post(path,headers=ORIGIN,json={'password':PASSWORD}).status_code==403
    assert client.post(path,headers={**headers,'Origin':'https://attacker.example'},json={'password':PASSWORD}).status_code==403
    assert client.post(path,headers=headers,json={'password':'incorrect'}).status_code==401
    for extra in ('user_id','role','organization_id','secret','mfa_enabled'):
        assert client.post(path,headers=headers,json={'password':PASSWORD,extra:'injected'}).status_code==422
    assert client.get(path).status_code==405
    assert client.get('/api/v1/auth/mfa/confirm').status_code==405
    secret=start(client,headers)
    assert client.post('/api/v1/auth/mfa/confirm',headers=ORIGIN,json={'code':totp(secret,STEP)}).status_code==403


def test_unverified_account_cannot_enroll(real_account):
    engine,user_id,client,headers,_=real_account
    with Session(engine) as db:
        db.get(User,user_id).email_verified_at=None;db.commit()
    assert client.post('/api/v1/auth/mfa/enroll',headers=headers,json={'password':PASSWORD}).status_code==403


def test_session_binding_rotation_revokes_other_sessions_and_preserves_expiry(real_account):
    engine,user_id,client,headers,_=real_account
    other,other_headers=login()
    old=client.cookies.get(COOKIE)
    with Session(engine) as db:
        original_expiry=db.get(SessionRecord,digest(old)).expires_at
    secret=start(client,headers)
    assert confirm(other,other_headers,secret).status_code==400
    assert not other.get('/api/v1/auth/mfa/status').json()['enrollment_pending']
    response=confirm(client,headers,secret)
    assert response.status_code==200 and client.cookies.get(COOKIE)!=old
    assert other.get('/api/v1/auth/me').status_code==401
    assert client.post('/api/v1/auth/logout',headers=headers).status_code==403
    with Session(engine) as db:
        assert db.get(SessionRecord,digest(old)) is None
        assert db.scalar(select(SessionRecord).where(SessionRecord.user_id==user_id)).expires_at==original_expiry
    stale=TestClient(app);stale.cookies.set(COOKIE,old)
    assert stale.get('/api/v1/auth/me').status_code==401


def test_established_and_demo_authenticators_cannot_be_replaced(real_account):
    engine,user_id,client,headers,secret,_=enabled(real_account)
    with Session(engine) as db: original=db.get(User,user_id).totp_encrypted
    assert client.post('/api/v1/auth/mfa/enroll',headers=headers,json={'password':PASSWORD}).status_code==409
    assert confirm(client,headers,secret).status_code==409
    with Session(engine) as db: assert db.get(User,user_id).totp_encrypted==original
    demo,demo_headers=login('requester@demo','test password')
    with Session(engine) as db:
        demo_user=db.scalar(select(User).where(User.email=='requester@demo'));demo_id=demo_user.id;demo_secret=demo_user.totp_encrypted
    assert demo.post('/api/v1/auth/mfa/enroll',headers=demo_headers,json={'password':'test password'}).status_code==403
    assert demo.post('/api/v1/auth/mfa/confirm',headers=demo_headers,json={'code':'123456'}).status_code==403
    with Session(engine) as db: assert db.get(User,demo_id).totp_encrypted==demo_secret


def test_concurrent_confirmation_is_single_use(real_account):
    engine,user_id,client,headers,_=real_account
    secret=start(client,headers);old=client.cookies.get(COOKIE)
    def submit(_):
        concurrent=TestClient(app);concurrent.cookies.set(COOKIE,old)
        return confirm(concurrent,headers,secret).status_code
    with ThreadPoolExecutor(max_workers=2) as pool: statuses=list(pool.map(submit,range(2)))
    assert sorted(statuses)==[200,401]
    with Session(engine) as db:
        assert db.get(User,user_id).last_totp_step==STEP
        assert len(db.scalars(select(SessionRecord).where(SessionRecord.user_id==user_id)).all())==1


def test_concurrent_step_up_across_sessions_rejects_reuse(real_account):
    _,_,first,headers,secret,_=enabled(real_account)
    second,second_headers=login()
    def submit(pair):
        client,csrf=pair
        return client.post('/api/v1/auth/step-up',headers=csrf,json={'code':totp(secret,STEP+1)}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool: statuses=list(pool.map(submit,[(first,headers),(second,second_headers)]))
    assert sorted(statuses)==[200,401]


def test_rate_limits_persist_across_clients(real_account):
    engine,user_id,client,headers,_=real_account
    secret=start(client,headers)
    for _ in range(5):
        assert client.post('/api/v1/auth/mfa/confirm',headers=headers,json={'code':invalid_code(secret)}).status_code==401
    assert confirm(client,headers,secret).status_code==429
    another,another_headers=login()
    assert another.post('/api/v1/auth/step-up',headers=another_headers,json={'code':totp(secret,STEP)}).status_code==429
    with Session(engine) as db: assert db.get(User,user_id).totp_encrypted==''


@pytest.mark.parametrize('boundary',['logout','expired','revoked','inactive'])
def test_session_boundaries_prevent_confirmation(real_account,boundary):
    engine,user_id,client,headers,_=real_account
    secret=start(client,headers)
    if boundary=='logout': assert client.post('/api/v1/auth/logout',headers=headers).status_code==204
    else:
        with Session(engine) as db:
            user=db.get(User,user_id)
            if boundary=='expired': db.get(SessionRecord,digest(client.cookies.get(COOKIE))).expires_at=now()-timedelta(seconds=1)
            if boundary=='revoked': user.auth_revision+=1
            if boundary=='inactive': user.active=False
            db.commit()
    assert confirm(client,headers,secret).status_code==401
    with Session(engine) as db:
        assert db.get(User,user_id).totp_encrypted==''
        if boundary=='logout': assert db.get(MFAEnrollment,user_id) is None


def test_step_up_rotation_expiry_and_pending_company_isolation(real_account):
    engine,user_id,client,headers,secret,organizations=enabled(real_account)
    old=client.cookies.get(COOKIE)
    result=client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(secret,STEP+1)})
    assert result.status_code==200 and client.cookies.get(COOKIE)!=old
    assert result.json()['identity']['account_status']=='pending_account'
    with Session(engine) as db:
        # Even an accidental membership cannot silently promote a pending identity.
        db.add(Membership(user_id=user_id,organization_id=organizations[0],role='reviewer'))
        db.get(SessionRecord,digest(client.cookies.get(COOKIE))).step_up_at=now()-timedelta(seconds=301);db.commit()
    assert not client.get('/api/v1/auth/mfa/status').json()['step_up_valid']
    assert not client.get('/api/v1/auth/me').json()['step_up_valid']
    for path in ('/instructions','/transactions','/notifications','/audit','/organizations/'+organizations[0]):
        assert client.get('/api/v1'+path).status_code==403


def test_concurrent_starts_do_not_replace_pending_secret(real_account):
    engine,user_id,client,headers,_=real_account
    old=client.cookies.get(COOKIE)
    def submit(_):
        concurrent=TestClient(app);concurrent.cookies.set(COOKIE,old)
        return concurrent.post('/api/v1/auth/mfa/enroll',headers=headers,json={'password':PASSWORD})
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(submit,range(2)))
    assert sorted(result.status_code for result in results)==[200,409]
    secret=next(result.json()['secret'] for result in results if result.status_code==200)
    assert confirm(client,headers,secret).status_code==200


@pytest.mark.parametrize('operation',['start','confirm','step-up'])
def test_revocation_between_rate_limit_and_locked_recheck(real_account,monkeypatch,operation):
    engine,user_id,client,headers,_=real_account
    if operation=='confirm': secret=start(client,headers)
    if operation=='step-up': _,_,client,headers,secret,_=enabled(real_account)
    from app import mfa
    original=mfa.limit
    def revoke(db,request,user_id,action):
        original(db,request,user_id,action)
        db.execute(delete(SessionRecord).where(SessionRecord.user_id==user_id));db.commit()
    monkeypatch.setattr(mfa,'limit',revoke)
    path='/api/v1/auth/mfa/enroll' if operation=='start' else '/api/v1/auth/mfa/confirm' if operation=='confirm' else '/api/v1/auth/step-up'
    body={'password':PASSWORD} if operation=='start' else {'code':totp(secret,STEP if operation=='confirm' else STEP+1)}
    assert client.post(path,headers=headers,json=body).status_code==401


def test_confirmation_preserves_secure_cookie_policy(real_account):
    _,_,client,headers,_=real_account
    secret=start(client,headers)
    from app import config
    config.get_settings().cookie_secure=True
    client.base_url='https://testserver'
    result=confirm(client,headers,secret)
    assert result.status_code==200
    cookie=result.headers['set-cookie']
    assert 'Secure' in cookie and 'HttpOnly' in cookie and 'SameSite=strict' in cookie
    assert 'Path=/api/v1' in cookie
    assert client.get('/api/v1/auth/me').status_code==200


def test_start_attempt_budget_is_persistent(real_account):
    _,_,client,headers,_=real_account
    for _ in range(3):
        assert client.post('/api/v1/auth/mfa/enroll',headers=headers,json={'password':'wrong'}).status_code==401
    other,other_headers=login()
    assert other.post('/api/v1/auth/mfa/enroll',headers=other_headers,json={'password':PASSWORD}).status_code==429


@pytest.mark.parametrize('isolated',['0009_email_identity'],indirect=True)
def test_additive_migration_preserves_demo_and_grants_narrow_runtime_permissions(isolated):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    engine,_,_=isolated
    with Session(engine) as db:
        demo=db.scalar(select(User).where(User.email=='requester@demo'))
        prior=(demo.totp_encrypted,demo.last_totp_step,demo.auth_revision,demo.email_verified_at)
        assert not db.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime'"))
        db.execute(text('CREATE ROLE twinpay_runtime NOLOGIN'));db.commit()
    try:
        command.upgrade(Config(str(Path(__file__).resolve().parents[1]/'alembic.ini')),'head')
        with Session(engine) as db:
            demo=db.scalar(select(User).where(User.email=='requester@demo'))
            assert (demo.totp_encrypted,demo.last_totp_step,demo.auth_revision,demo.email_verified_at)==prior
            for privilege in ('SELECT','INSERT','DELETE'):
                assert db.scalar(text("SELECT has_table_privilege('twinpay_runtime','twinpay.mfa_enrollments',:privilege)"),{'privilege':privilege})
            assert not db.scalar(text("SELECT has_table_privilege('twinpay_runtime','twinpay.mfa_enrollments','UPDATE')"))
            for column in ('totp_encrypted','auth_revision'):
                assert db.scalar(text("SELECT has_column_privilege('twinpay_runtime','twinpay.users',:column,'UPDATE')"),{'column':column})
            assert not db.scalar(text("SELECT has_column_privilege('twinpay_runtime','twinpay.users','password_hash','UPDATE')"))
    finally:
        # This test creates the NOLOGIN role only in the explicitly isolated test DB.
        with engine.begin() as connection:
            connection.execute(text('DROP OWNED BY twinpay_runtime'))
            connection.execute(text('DROP ROLE twinpay_runtime'))
