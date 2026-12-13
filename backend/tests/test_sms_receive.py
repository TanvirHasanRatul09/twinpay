from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.main import app
from app.models import InboundSms, NotificationRecipient, TrustedContact, AuditEvent, NotificationOutbox
from app.security import cipher
from app.notifications import address_hash
from app.config import Settings
from app.sms_receive import IncomingSms, trusted_peer
from cryptography.fernet import Fernet
from pydantic import ValidationError
import pytest

URL='/api/v1/applink/sms/receive'
BODY={'version':'1.0','applicationId':'APP_123','sourceAddress':'tel:+8801959979376',
      'message':'YES OTP 123456 bank details','requestId':'TAP_001','encoding':'0'}

def test_payload_contract_and_direct_peer_trust():
    assert IncomingSms.model_validate(BODY).requestId=='TAP_001'
    for change in ({'message':123},{'requestId':'!'},{'encoding':'1'},
                   {'applicationId':'x'},{'sourceAddress':123}):
        with pytest.raises(ValidationError):IncomingSms.model_validate({**BODY,**change})
    settings=Settings(_env_file=None,encryption_key=Fernet.generate_key().decode(),
        applink_application_id='APP_123',applink_receive_enabled=True,
        applink_receive_cidrs='192.0.2.0/24')
    assert trusted_peer('192.0.2.1',settings)
    assert not trusted_peer('198.51.100.1',settings)
    settings.applink_receive_cidrs=''
    assert not trusted_peer('192.0.2.1',settings)

def client(peer='192.0.2.1'):
    return TestClient(app,client=(peer,1234))

def configure(monkeypatch, settings):
    settings.applink_application_id='APP_123'
    settings.applink_receive_enabled=True
    settings.applink_receive_cidrs='192.0.2.0/24'
    monkeypatch.setattr('app.sms_receive.get_settings',lambda:settings)

def test_disabled_and_untrusted(isolated,monkeypatch):
    from app.config import get_settings
    settings=get_settings()
    assert client().post(URL,json=BODY).status_code==403
    configure(monkeypatch,settings)
    assert client('198.51.100.1').post(URL,json=BODY,headers={'X-Forwarded-For':'192.0.2.1'}).status_code==403
    settings.applink_receive_cidrs=''
    assert client().post(URL,json=BODY).status_code==403

def test_valid_duplicate_and_invalid(isolated,monkeypatch):
    from app.config import get_settings
    engine,_,_=isolated;configure(monkeypatch,get_settings())
    c=client()
    for _ in range(2):
        response=c.post(URL,json=BODY)
        assert response.status_code==200 and response.json()=={'statusCode':'S1000','statusDetail':'Success.'}
    for change in ({'applicationId':'APP_999'},{'encoding':'245','message':'xyz'},
                   {'requestId':'!'},{'message':123},{'sourceAddress':'bad'}):
        assert c.post(URL,json={**BODY,**change}).status_code in (403,422)
    assert c.post(URL,data=b'x'*4097,headers={'content-type':'application/json'}).status_code==413
    assert c.post(URL,data=b'{',headers={'content-type':'application/json'}).status_code==422
    with Session(engine) as db:
        rows=db.scalars(select(InboundSms)).all()
        assert len(rows)==1
        assert BODY['message'] not in rows[0].message_encrypted
        assert BODY['sourceAddress'] not in rows[0].source_encrypted
        assert cipher().decrypt(rows[0].message_encrypted.encode()).decode()==BODY['message']

def test_concurrent_duplicate(isolated,monkeypatch):
    from app.config import get_settings
    engine,_,_=isolated;configure(monkeypatch,get_settings())
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses=list(pool.map(lambda _:client().post(URL,json=BODY).status_code,range(4)))
    assert responses==[200]*4
    with Session(engine) as db:assert len(db.scalars(select(InboundSms)).all())==1

def test_database_failure(isolated,monkeypatch):
    from app.config import get_settings
    configure(monkeypatch,get_settings())
    from app.auth import database
    class Broken:
        def execute(self,*args,**kwargs):
            from sqlalchemy.exc import OperationalError
            raise OperationalError('insert',{},Exception('temporary'))
        def rollback(self):pass
    app.dependency_overrides[database]=lambda:Broken()
    try:assert client().post(URL,json=BODY).status_code==503
    finally:app.dependency_overrides.pop(database,None)

def test_reviewer_history_requires_unique_active_contact_and_sms_is_inert(isolated,monkeypatch):
    from app.config import get_settings
    from test_registry_postgres import signed_client
    engine,secret,(own,other)=isolated
    configure(monkeypatch,get_settings())
    tables=('payment_instructions','instruction_versions','company_confirmation_requests',
            'company_confirmation_evidence','memberships','transactions','validation_records',
            'notification_outbox','audit_events')
    def counts():
        with engine.connect() as connection:
            return {name:connection.scalar(text('SELECT count(*) FROM twinpay.'+name)) for name in tables}
    with Session(engine) as db:
        contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==own))
        db.add(NotificationRecipient(organization_id=own,contact_id=contact.id,
            encrypted_address=cipher().encrypt(b'synthetic-fixture').decode(),
            address_hash=address_hash(BODY['sourceAddress']),masked_address='***9376',support_confirmed=True))
        db.commit()
    before=counts()
    sender=client()
    for _ in range(2):
        response=sender.post(URL,json=BODY)
        assert response.status_code==200 and response.json()['statusCode']=='S1000'
    assert counts()==before
    reviewer,_=signed_client(secret,email='reviewer@demo')
    requester,_=signed_client(secret,email='requester@demo')
    assert requester.get('/api/v1/notifications/inbound').status_code==403
    visible=reviewer.get('/api/v1/notifications/inbound')
    assert visible.status_code==200
    assert len(visible.json())==1
    assert visible.json()[0]['source_masked']=='***9376'
    assert BODY['message'] not in visible.text and BODY['sourceAddress'] not in visible.text
    assert reviewer.get('/api/v1/notifications').json()==[]
    unmatched={**BODY,'sourceAddress':'tel:+8801959979377','requestId':'TAP_002','message':'ORG '+own}
    assert sender.post(URL,json=unmatched).status_code==200
    assert len(reviewer.get('/api/v1/notifications/inbound').json())==1
    with Session(engine) as db:
        other_contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==other))
        db.add(NotificationRecipient(organization_id=other,contact_id=other_contact.id,
            encrypted_address=cipher().encrypt(b'synthetic-ambiguous').decode(),
            address_hash=address_hash(BODY['sourceAddress']),masked_address='***9376',support_confirmed=True))
        db.commit()
    assert reviewer.get('/api/v1/notifications/inbound').json()==[]
    after=counts()
    for name in tables:
        if name!='audit_events':assert after[name]==before[name]
