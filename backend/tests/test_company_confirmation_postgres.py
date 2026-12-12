from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import time
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,text,func
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError
from app.main import app
from app.models import CompanyConfirmationEvidence as Evidence, CompanyConfirmationRequest as RequestRecord, InstructionVersion, PaymentInstruction
from app.security import totp
from test_transactions_postgres import context
from test_representative_reports_postgres import flow,designated,report,adopt,REASON
from test_registry_postgres import ORIGIN

@pytest.fixture
def confirmation(designated,request,monkeypatch):
    state=designated
    if hasattr(request,'param') and isinstance(request.param,(int,float)):
        from types import SimpleNamespace
        monkeypatch.setattr('app.confirmations.get_settings',lambda:SimpleNamespace(company_confirmation_minutes=request.param))
    if getattr(request,'param',None) in ('mock','live_stub'):
        import json
        from app.models import NotificationRecipient,TrustedContact
        from app.notifications import get_settings,address_hash
        from app.security import cipher
        get_settings().applink_mode='live' if request.param=='live_stub' else 'mock'
        with Session(state['engine']) as db:
            contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==state['owner']))
            address='tel:+8801700000000'
            db.add(NotificationRecipient(organization_id=state['owner'],contact_id=contact.id,
                encrypted_address=cipher().encrypt(json.dumps({'organization_id':state['owner'],'contact_id':contact.id,'address':address}).encode()).decode(),
                address_hash=address_hash(address),masked_address='***0000',support_confirmed=True))
            db.commit()
    response=adopt(state,report(state).json()['id']);assert response.status_code==201,response.text
    client=TestClient(app)
    login=client.post('/api/v1/auth/login',headers=ORIGIN,json={'email':'representative@example.com','password':'test password'})
    headers={**ORIGIN,'X-CSRF-Token':login.json()['csrf_token']}
    step=client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(state['secret'],int(time.time()//30))})
    assert step.status_code==200,step.text
    headers={**ORIGIN,'X-CSRF-Token':step.json()['identity']['csrf_token']}
    listing=client.get('/api/v1/company-confirmations').json();assert len(listing)==1
    path='/api/v1/company-confirmations/'+listing[0]['id']
    detail=client.get(path).json()
    body={key:detail[key] for key in ('request_id','change_id','version_id','fingerprint','base_version_id','representative_revision')}
    state.update(rep=client,headers=headers,path=path,body={**body,'decision':'CONFIRM'},detail=detail)
    return state

def evidence_count(state):
    with Session(state['engine']) as db:return db.scalar(select(func.count()).select_from(Evidence))

@pytest.mark.parametrize('decision',['CONFIRM','DENY'])
def test_explicit_commit_and_single_use(confirmation,decision):
    s=confirmation
    for _ in range(2):assert s['rep'].get(s['path']).status_code==200
    assert evidence_count(s)==0 and s['detail']['proposed']['account_number']=='0000048210'
    response=s['rep'].post(s['path']+'/decision',headers=s['headers'],json={**s['body'],'decision':decision})
    assert response.status_code==201,response.text
    assert evidence_count(s)==1
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==409
    with Session(s['engine']) as db:
        version=db.get(InstructionVersion,s['body']['version_id'])
        assert version.status==('REJECTED' if decision=='DENY' else 'PROPOSED')
        assert db.get(PaymentInstruction,s['data']['id']).current_version_id==s['body']['base_version_id']
    if decision=='DENY':
        with pytest.raises(DBAPIError),s['engine'].begin() as connection:
            connection.execute(text("UPDATE twinpay.instruction_versions SET status='PROPOSED' WHERE id=:id"),{'id':s['body']['version_id']})

@pytest.mark.parametrize('field,value',[('request_id','a'*36),('version_id','b'*36),('change_id','c'*36),('fingerprint','0'*64),('base_version_id',None),('representative_revision',2)])
def test_wrong_binding(confirmation,field,value):
    s=confirmation
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json={**s['body'],field:value}).status_code==409
    assert evidence_count(s)==0

@pytest.mark.parametrize('boundary',['csrf','other','buyer','mfa','revoked','rejected'])
def test_authority_and_session_boundaries(confirmation,boundary):
    s=confirmation;client=s['rep'];headers=s['headers']
    if boundary=='csrf':headers=ORIGIN
    if boundary=='other':client=s['r'];headers=s['rh_requester']
    if boundary=='buyer':client=s['b'];headers=s['bh']
    if boundary=='mfa':
        with s['engine'].begin() as connection:connection.execute(text("UPDATE twinpay.sessions SET step_up_at=now()-interval '6 minutes'"))
    if boundary=='revoked':
        assert s['reviewer'].post('/api/v1/representative/revoke',headers=s['rh'],json={'expected_revision':1,'reason':REASON}).status_code==200
    if boundary=='rejected':
        assert s['a'].post('/api/v1/changes/'+s['body']['change_id']+'/decision',headers=s['ah'],json={'fingerprint':s['body']['fingerprint'],'decision':'REJECT','reason':REASON}).status_code==201
    assert client.post(s['path']+'/decision',headers=headers,json=s['body']).status_code in (403,404,409)
    assert evidence_count(s)==0

def test_conflicting_concurrent_decisions(confirmation):
    s=confirmation
    def send(decision):return s['rep'].post(s['path']+'/decision',headers=s['headers'],json={**s['body'],'decision':decision}).status_code
    with ThreadPoolExecutor(2) as pool:results=list(pool.map(send,['CONFIRM','DENY']))
    assert sorted(results)==[201,409] and evidence_count(s)==1

def test_evidence_and_requests_immutable(confirmation):
    s=confirmation
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==201
    for table in ('company_confirmation_requests','company_confirmation_evidence'):
        with pytest.raises(DBAPIError),s['engine'].begin() as connection:connection.execute(text('DELETE FROM twinpay.'+table))

def test_confirmation_stales_after_revocation(confirmation):
    s=confirmation
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==201
    assert s['rep'].get(s['path']).json()['valid']
    assert s['reviewer'].post('/api/v1/representative/revoke',headers=s['rh'],json={'expected_revision':1,'reason':REASON}).status_code==200
    assert s['rep'].get(s['path']).json()['status']=='STALE'

@pytest.mark.parametrize('confirmation',[0.0001],indirect=True)
def test_expired_request_cannot_decide(confirmation):
    s=confirmation
    assert s['rep'].get(s['path']).json()['status']=='EXPIRED'
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==409
    assert evidence_count(s)==0

@pytest.mark.parametrize('confirmation',[0.05],indirect=True)
def test_expiry_at_commit_rolls_back_decision_and_denial(confirmation,monkeypatch):
    s=confirmation
    monkeypatch.setattr('app.confirmations.audit',lambda *args:time.sleep(3.1))
    response=s['rep'].post(s['path']+'/decision',headers=s['headers'],json={**s['body'],'decision':'DENY'})
    assert response.status_code==409,response.text
    assert evidence_count(s)==0
    with Session(s['engine']) as db:assert db.get(InstructionVersion,s['body']['version_id']).status=='PROPOSED'

def test_restoration_does_not_revive_confirmation(confirmation):
    from test_representative_reports_postgres import designate
    s=confirmation
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==201
    assert s['reviewer'].post('/api/v1/representative/revoke',headers=s['rh'],json={'expected_revision':1,'reason':REASON}).status_code==200
    designate(s,revision=2)
    assert s['rep'].get(s['path']).json()['status']=='STALE'

def test_parallel_revocation_and_confirmation_serializes(confirmation):
    s=confirmation
    def revoke():return s['reviewer'].post('/api/v1/representative/revoke',headers=s['rh'],json={'expected_revision':1,'reason':REASON}).status_code
    def confirm():return s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code
    with ThreadPoolExecutor(2) as pool:
        a=pool.submit(revoke);b=pool.submit(confirm)
        assert a.result()==200 and b.result() in (201,409)
    assert not s['rep'].get(s['path']).json()['valid']

def test_parallel_rejection_and_confirmation_serializes(confirmation):
    s=confirmation
    def reject():return s['a'].post('/api/v1/changes/'+s['body']['change_id']+'/decision',headers=s['ah'],json={'fingerprint':s['body']['fingerprint'],'decision':'REJECT','reason':REASON}).status_code
    def confirm():return s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code
    with ThreadPoolExecutor(2) as pool:
        a=pool.submit(reject);b=pool.submit(confirm)
        assert a.result()==201 and b.result() in (201,409)
    assert not s['rep'].get(s['path']).json()['valid']

def test_missing_delivery_and_alert_clicks_never_create_evidence(confirmation):
    from app.models import NotificationOutbox
    s=confirmation
    with Session(s['engine']) as db:
        alert=db.scalar(select(NotificationOutbox).where(NotificationOutbox.event_type=='COMPANY_CONFIRMATION_REQUESTED'))
        assert alert.object_ref==s['body']['request_id'] and alert.status=='PORTAL_ONLY' and alert.recipient_id is None
    assert s['rep'].get(s['path']).json()['status']=='PENDING'
    assert s['rep'].get(s['path']+'/decision').status_code==405
    assert s['rep'].post('/api/v1/applink/reply',json={'decision':'CONFIRM'}).status_code==404
    assert evidence_count(s)==0
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==201

@pytest.mark.parametrize('confirmation',['mock'],indirect=True)
@pytest.mark.parametrize('outcome',['MOCK_ACCEPTED','FAILED'])
def test_mock_alert_acceptance_or_failure_never_confirms(confirmation,outcome):
    from app.models import NotificationOutbox
    from app.notifications import get_settings
    from app.worker import process_once
    from app.sms_adapter import SmsResult
    from test_notifications_postgres import Adapter
    s=confirmation
    # Historical disabled rows are deliberately not promoted into the mock transport.
    adapter=Adapter(SmsResult(outcome,'SYNTHETIC_TEST'))
    assert process_once(s['engine'],get_settings(),adapter)
    assert adapter.calls==1 and evidence_count(s)==0
    with Session(s['engine']) as db:
        alert=db.scalar(select(NotificationOutbox).where(NotificationOutbox.event_type=='COMPANY_CONFIRMATION_REQUESTED'))
        assert alert.status==outcome
    assert s['rep'].get(s['path']).json()['status']=='PENDING'
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==201

def test_confirmation_request_cannot_be_renewed_or_rerouted(confirmation):
    s=confirmation
    path='/api/v1/changes/'+s['body']['change_id']+'/company-confirmation-request'
    assert s['r'].post(path,headers=s['rh_requester'],json={}).status_code==409
    assert s['r'].post(path,headers=s['rh_requester'],json={'recipient_id':s['ids']['alternate@example.com']}).status_code==422


@pytest.mark.parametrize('confirmation',[0.05],indirect=True)
def test_committed_confirmation_expires(confirmation):
    s=confirmation
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==201
    assert s['rep'].get(s['path']).json()['valid']
    time.sleep(3.1)
    status=s['rep'].get(s['path']).json()
    assert status['status']=='EXPIRED' and not status['valid'] and evidence_count(s)==1
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==409

def test_failed_decision_attempts_are_persistently_limited(confirmation,monkeypatch):
    s=confirmation
    stamp=time.time()
    monkeypatch.setattr('app.auth.time.time',lambda:stamp)
    bad={**s['body'],'fingerprint':'0'*64}
    for _ in range(30):assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=bad).status_code==409
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==429
    assert evidence_count(s)==0

@pytest.mark.parametrize('confirmation',['live_stub'],indirect=True)
def test_synthetic_delivery_receipt_does_not_create_confirmation(confirmation):
    from app.models import NotificationOutbox
    from app.notifications import get_settings
    from app.worker import process_once
    from app.sms_adapter import SmsResult
    from test_notifications_postgres import Adapter
    s=confirmation;settings=get_settings()
    # Local fake adapter only; no provider client, credentials or network calls.
    fake=Adapter(SmsResult('API_ACCEPTED','SYNTHETIC','synthetic-request','synthetic-message'))
    assert process_once(s['engine'],settings,fake) and fake.calls==1
    assert evidence_count(s)==0
    settings.applink_callback_enabled=True;settings.applink_callback_cidrs='192.0.2.0/24'
    callback=TestClient(app,client=('192.0.2.1',1234))
    receipt={'destinationAddress':'tel:+8801700000000','timeStamp':'20261212120000','requestId':'synthetic-message','deliveryStatus':'DELIVERED'}
    assert callback.post('/api/v1/applink/delivery',json=receipt).status_code==200
    assert callback.post('/api/v1/applink/delivery',json=receipt).status_code==200
    with Session(s['engine']) as db:
        row=db.scalar(select(NotificationOutbox).where(NotificationOutbox.event_type=='COMPANY_CONFIRMATION_REQUESTED'))
        assert row.status=='DELIVERED'
    assert evidence_count(s)==0 and s['rep'].get(s['path']).json()['status']=='PENDING'
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']).status_code==201

def test_original_requester_can_request_for_existing_upgrade4_proposal(designated,monkeypatch):
    s=designated
    with monkeypatch.context() as patch:
        patch.setattr('app.confirmations.create_request',lambda *args:None)
        response=adopt(s,report(s).json()['id'])
    assert response.status_code==201
    version=response.json()['proposal']
    path='/api/v1/changes/'+version['change_request_id']+'/company-confirmation-request'
    response=s['r'].post(path,headers=s['rh_requester'],json={})
    assert response.status_code==201,response.text
    assert response.json()['status']=='PENDING'
    assert s['r'].post(path,headers=s['rh_requester'],json={}).status_code==409
