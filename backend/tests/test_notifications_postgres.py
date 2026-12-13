"""Real migration/claim/ledger checks; explicit disposable PostgreSQL required."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import NotificationOutbox,SmsAttempt,Organization,AuditEvent,NotificationDeliveryEvent,InboundSms,now
from app.config import Settings
from app.worker import process_once
from app.sms_adapter import SmsResult

class Adapter:
    def __init__(self,result):self.result=result;self.calls=0
    def send(self,address,message):self.calls+=1;return self.result

def queue(engine,org,mode='mock',event='SMS_INTEGRATION_TEST'):
    with Session(engine) as db:
        row=NotificationOutbox(event_key=str(uuid4()),event_type=event,organization_id=org,object_ref=str(uuid4()),status='QUEUED',transport_mode=mode)
        db.add(row);db.commit();return row.id

def test_mock_processing_records_one_attempt_and_never_promotes_to_live(isolated):
    engine,_,orgs=isolated;row_id=queue(engine,orgs[0]);s=Settings(_env_file=None,applink_mode='mock')
    adapter=Adapter(SmsResult('MOCK_ACCEPTED','SIMULATED_NO_SMS'))
    assert process_once(engine,s,adapter)
    assert not process_once(engine,s,adapter)
    with Session(engine) as db:
        assert db.get(NotificationOutbox,row_id).status=='MOCK_ACCEPTED'
        attempts=db.scalars(select(SmsAttempt).where(SmsAttempt.notification_id==row_id)).all()
        assert len(attempts)==1 and attempts[0].status=='MOCK_ACCEPTED' and attempts[0].mode=='mock'
        assert attempts[0].provider_request_id is None and attempts[0].provider_message_id is None
        assert len(db.scalars(select(AuditEvent.id).where(AuditEvent.event=='SMS_SIMULATED',AuditEvent.object_ref==row_id)).all())==1
        assert not db.scalar(select(NotificationDeliveryEvent.id).where(NotificationDeliveryEvent.notification_id==row_id))
        assert not db.scalar(select(InboundSms.id))
    queue(engine,orgs[0],mode='disabled');s.applink_mode='live'
    assert not process_once(engine,s,adapter) and adapter.calls==1

def test_concurrent_workers_claim_once(isolated):
    engine,_,orgs=isolated;queue(engine,orgs[0]);s=Settings(_env_file=None,applink_mode='mock');adapter=Adapter(SmsResult('MOCK_ACCEPTED','SIMULATED_NO_SMS'))
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda _:process_once(engine,s,adapter),range(2)))
    assert sum(results)==1 and adapter.calls==1

def test_ambiguous_result_is_never_automatically_resent(isolated):
    engine,_,orgs=isolated;row_id=queue(engine,orgs[0]);s=Settings(_env_file=None,applink_mode='mock');adapter=Adapter(SmsResult('UNKNOWN','REQUEST_OUTCOME_UNCERTAIN'))
    assert process_once(engine,s,adapter)
    assert not process_once(engine,s,adapter) and adapter.calls==1
    with Session(engine) as db:
        assert db.get(NotificationOutbox,row_id).status=='UNKNOWN'
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.object_ref==row_id,AuditEvent.event=='SMS_OUTCOME_UNKNOWN'))

def test_revoked_organization_is_portal_only(isolated):
    engine,_,orgs=isolated;row_id=queue(engine,orgs[0]);s=Settings(_env_file=None,applink_mode='mock');adapter=Adapter(SmsResult('MOCK_ACCEPTED','SIMULATED_NO_SMS'))
    with Session(engine) as db:db.get(Organization,orgs[0]).eligible=False;db.commit()
    assert process_once(engine,s,adapter) and adapter.calls==0
    with Session(engine) as db:
        assert db.get(NotificationOutbox,row_id).status=='PORTAL_ONLY'
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.object_ref==row_id,AuditEvent.event=='SMS_PORTAL_ONLY'))

def test_orphaned_send_becomes_unknown_without_retry(isolated):
    engine,_,orgs=isolated;row_id=queue(engine,orgs[0]);lease=str(uuid4())
    with Session(engine) as db:
        row=db.get(NotificationOutbox,row_id);row.status='PROCESSING';row.attempts=1;row.lease_id=lease;row.claimed_at=now()-timedelta(minutes=10)
        db.add(SmsAttempt(id=lease,notification_id=row_id,number=1,mode='mock'));db.commit()
    s=Settings(_env_file=None,applink_mode='mock');adapter=Adapter(SmsResult('MOCK_ACCEPTED','SIMULATED_NO_SMS'))
    assert not process_once(engine,s,adapter) and adapter.calls==0
    with Session(engine) as db:
        assert db.get(NotificationOutbox,row_id).status=='UNKNOWN'
        assert db.get(SmsAttempt,lease).status=='UNKNOWN'
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.object_ref==row_id,AuditEvent.event=='SMS_OUTCOME_UNKNOWN'))
    assert not process_once(engine,s,adapter)
    with Session(engine) as db:
        assert len(db.scalars(select(AuditEvent.id).where(AuditEvent.object_ref==row_id,AuditEvent.event=='SMS_OUTCOME_UNKNOWN')).all())==1


def test_retry_budget_exhausts_and_final_attempt_is_immutable(isolated):
    import pytest
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError
    engine,_,orgs=isolated;row_id=queue(engine,orgs[0]);s=Settings(_env_file=None,applink_mode='mock',applink_max_attempts=2)
    adapter=Adapter(SmsResult('RETRY_WAIT','CONNECT_FAILED'))
    assert process_once(engine,s,adapter)
    with Session(engine) as db:
        row=db.get(NotificationOutbox,row_id);assert row.status=='RETRY_WAIT';row.next_attempt_at=now()-timedelta(seconds=1);db.commit()
    assert process_once(engine,s,adapter)
    assert not process_once(engine,s,adapter) and adapter.calls==2
    with Session(engine) as db:
        assert db.get(NotificationOutbox,row_id).status=='FAILED'
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.object_ref==row_id,AuditEvent.event=='SMS_FAILED'))
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.object_ref==row_id,AuditEvent.event=='SMS_RETRY_SCHEDULED'))
        assert len(db.scalars(select(SmsAttempt).where(SmsAttempt.notification_id==row_id)).all())==2
        with pytest.raises(DBAPIError):
            db.execute(text("UPDATE twinpay.sms_attempts SET status='DELIVERED' WHERE notification_id=:id"),{'id':row_id});db.commit()
        db.rollback()

def test_notification_api_is_scoped_and_test_is_role_mfa_protected(isolated,monkeypatch):
    from test_registry_postgres import signed_client
    engine,secret,orgs=isolated
    s=Settings(_env_file=None,applink_mode='mock');monkeypatch.setattr('app.notifications.get_settings',lambda:s)
    own=queue(engine,orgs[0],event='TRANSACTION_CREATED');other=queue(engine,orgs[1])
    client,headers=signed_client(secret,email='requester@demo')
    rows=client.get('/api/v1/notifications').json()
    assert own in {r['id'] for r in rows} and other not in {r['id'] for r in rows}
    assert client.get('/api/v1/notifications/'+other+'/events').status_code==404
    assert client.post('/api/v1/notifications/test',headers=headers,json={}).status_code==403
    reviewer,rh=signed_client(secret,email='reviewer@demo')
    response=reviewer.post('/api/v1/notifications/test',headers=rh,json={})
    assert response.status_code==200 and response.json()['mode']=='mock'
    with Session(engine) as db:
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.event=='SMS_QUEUED',AuditEvent.object_ref==response.json()['id']))
    assert reviewer.post('/api/v1/notifications/test',headers=rh,json={}).status_code==429

def test_delivery_callback_deduplicates_correlates_and_does_not_regress(isolated,monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    from app.models import NotificationDeliveryEvent
    from app.notifications import address_hash
    engine,_,orgs=isolated;row_id=queue(engine,orgs[0],mode='live');lease=str(uuid4())
    s=Settings(_env_file=None,applink_callback_enabled=True,applink_callback_cidrs='192.0.2.0/24')
    monkeypatch.setattr('app.sms_callback.get_settings',lambda:s)
    with Session(engine) as db:
        db.get(NotificationOutbox,row_id).status='API_ACCEPTED'
        db.add(SmsAttempt(id=lease,notification_id=row_id,number=1,mode='live',status='API_ACCEPTED',destination_hash=address_hash('tel:+8801912345678'),provider_message_id='msg-1',provider_request_id='req-1'));db.commit()
    client=TestClient(app,client=('192.0.2.1',1234));body={'destinationAddress':'tel:+8801912345678','timeStamp':'20261207120000','requestId':'msg-1','deliveryStatus':'DELIVERED'}
    assert client.post('/api/v1/applink/delivery',json=body).status_code==200
    assert client.post('/api/v1/applink/delivery',json=body).status_code==200
    assert client.post('/api/v1/applink/delivery',json={**body,'deliveryStatus':'UNDELIVERABLE'}).status_code==200
    assert client.post('/api/v1/applink/delivery',json={**body,'requestId':'req-1'}).status_code==503
    with Session(engine) as db:
        assert db.get(NotificationOutbox,row_id).status=='DELIVERED'
        assert len(db.scalars(select(NotificationDeliveryEvent).where(NotificationDeliveryEvent.notification_id==row_id)).all())==2
        assert len(db.scalars(select(AuditEvent).where(AuditEvent.event=='SMS_DELIVERED',AuditEvent.object_ref==row_id)).all())==1
