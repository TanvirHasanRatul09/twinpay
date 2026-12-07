"""Module 5 PostgreSQL acceptance; never uses the shared demo database."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from sqlalchemy import text,select,func
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError
from fastapi.testclient import TestClient
from app.main import app
from app.models import ValidationRecord,NotificationOutbox,InstructionSuspension
from test_transactions_postgres import context,create_transaction,confirmation,revised_body
from test_registry_postgres import signed_client,DETAILS
from test_reviews_postgres import verify,approve,activation


def both_confirm(c,t):
    root='/api/v1/transactions/'+t['id']
    for key in ('e','b'):
        result=c[key].post(root+'/attest',headers=c[key+'h'],json=confirmation(t));assert result.status_code==201,result.text


def validate(c,t,key='e'):
    return c[key].post('/api/v1/transactions/'+t['id']+'/validate',headers=c[key+'h'],json=confirmation(t))


def new_proposal(c):
    current=c['r'].get('/api/v1/instructions/'+c['data']['id']).json()
    response=c['r'].post('/api/v1/instructions/'+c['data']['id']+'/changes',headers=c['rh'],json={'expected_current_version_id':current['current_version']['id'],'expected_latest_version_number':current['latest_version_number'],'details':{**DETAILS,'account_number':'DEMO-NEW-9037'}})
    assert response.status_code==201,response.text
    proposal={'id':c['data']['id'],'proposal':response.json()}
    verification=verify(c['v'],c['vh'],proposal);approval=approve(c['a'],c['ah'],proposal,verification['id'])
    return proposal,approval


def activate_proposal(c,proposal,approval):
    result=c['a'].post('/api/v1/changes/'+proposal['proposal']['change_request_id']+'/activate',headers=c['ah'],json=activation(proposal,approval['id']))
    assert result.status_code==200,result.text
    return result.json()


def test_fresh_checks_require_both_current_authorized_confirmations(context):
    c=context;t=create_transaction(c)
    first=validate(c,t);assert first.status_code==200,first.text
    assert first.json()['outcome']=='PENDING_CONFIRMATION'
    c['e'].post('/api/v1/transactions/'+t['id']+'/attest',headers=c['eh'],json=confirmation(t))
    assert validate(c,t).json()['outcome']=='PENDING_CONFIRMATION'
    c['b'].post('/api/v1/transactions/'+t['id']+'/attest',headers=c['bh'],json=confirmation(t))
    checked=validate(c,t);assert checked.status_code==200,checked.text
    assert checked.json()['outcome']=='VALID'
    assert checked.json()['revision_id']==t['current_revision_id']
    assert checked.json()['fingerprint']==t['current_revision']['fingerprint']
    assert checked.json()['bound_instruction_version_id']==checked.json()['current_instruction_version_id']
    history=c['b'].get('/api/v1/transactions/'+t['id']+'/validations').json()
    assert history['historical_snapshots'] is True and len(history['records'])==3


def test_activation_marks_open_transactions_and_stopped_worker_cannot_allow_stale_validation(context):
    c=context;t=create_transaction(c);both_confirm(c,t)
    assert validate(c,t).json()['outcome']=='VALID'
    proposal,approval=new_proposal(c)
    activated=activate_proposal(c,proposal,approval)
    assert activated['affected_open_transactions']==1
    detail=c['e'].get('/api/v1/transactions/'+t['id']).json()
    assert detail['revalidation_required'] is True
    assert detail['required_instruction_version_id']==proposal['proposal']['id']
    # No notification worker runs. Queue rows remain pending integration.
    result=validate(c,t)
    assert result.status_code==200,result.text
    assert result.json()['outcome']=='REVALIDATION_REQUIRED'
    with Session(c['engine']) as db:
        assert db.scalar(select(NotificationOutbox.id).where(NotificationOutbox.event_type=='TRANSACTION_REVALIDATION_REQUIRED'))
    # A marker is a display hint; even clearing it cannot make V01 pass against V02.
    with c['engine'].begin() as db:
        db.execute(text('UPDATE twinpay.transactions SET revalidation_required=false,revalidation_reason=NULL,revalidation_at=NULL,required_instruction_version_id=NULL WHERE id=:id'),{'id':t['id']})
    assert validate(c,t).json()['outcome']=='REVALIDATION_REQUIRED'
    revised=c['e'].post('/api/v1/transactions/'+t['id']+'/revisions',headers=c['eh'],json=revised_body(t,amount='25000.00',instruction_version_id=proposal['proposal']['id']))
    assert revised.status_code==201,revised.text
    fresh=revised.json();assert fresh['revalidation_required'] is False
    assert validate(c,fresh).json()['outcome']=='PENDING_CONFIRMATION'
    both_confirm(c,fresh)
    assert validate(c,fresh).json()['outcome']=='VALID'


def test_suspension_fails_validation_and_cannot_be_replaced_or_reinstated(context):
    c=context;t=create_transaction(c);both_confirm(c,t)
    proposal,approval=new_proposal(c)
    root='/api/v1/instructions/'+c['data']['id']
    body={'expected_version_id':c['data']['proposal']['id'],'reason':'Suspicious bank details under review'}
    assert c['r'].post(root+'/suspend',headers=c['rh'],json=body).status_code==403
    suspended=c['a'].post(root+'/suspend',headers=c['ah'],json=body)
    assert suspended.status_code==200,suspended.text
    assert suspended.json()['affected_open_transactions']==1
    assert validate(c,t).json()['outcome']=='SUSPENDED'
    assert c['b'].post('/api/v1/transactions/'+t['id']+'/attest',headers=c['bh'],json=confirmation(t)).status_code==409
    assert c['a'].post('/api/v1/changes/'+proposal['proposal']['change_request_id']+'/activate',headers=c['ah'],json=activation(proposal,approval['id'])).status_code==409
    assert c['a'].post(root+'/reinstate',headers=c['ah'],json={}).status_code==404
    assert c['a'].post(root+'/suspend',headers=c['ah'],json=body).status_code==409


def test_unauthorized_validation_returns_no_result_and_persists_no_outcome(context):
    c=context;t=create_transaction(c)
    outsider,headers=signed_client(c['secret'],email='outsider-op@demo')
    root='/api/v1/transactions/'+t['id']
    response=outsider.post(root+'/validate',headers=headers,json=confirmation(t))
    assert response.status_code==403
    assert set(response.json())=={'detail'}
    assert outsider.get(root+'/validations').status_code==403
    with Session(c['engine']) as db:assert db.scalar(select(func.count()).select_from(ValidationRecord))==0
    with c['engine'].begin() as db:db.execute(text('UPDATE twinpay.relationships SET active=false'))
    denied=validate(c,t);assert denied.status_code==403
    assert set(denied.json())=={'detail'}
    with Session(c['engine']) as db:assert db.scalar(select(func.count()).select_from(ValidationRecord))==0


def test_revoked_attestation_never_revalidates_after_role_restoration(context):
    c=context;t=create_transaction(c);both_confirm(c,t)
    assert validate(c,t).json()['outcome']=='VALID'
    with c['engine'].begin() as db:
        uid=db.scalar(text("SELECT id FROM twinpay.users WHERE email='exporter-op@demo'"))
        db.execute(text('UPDATE twinpay.memberships SET active=false WHERE user_id=:id'),{'id':uid})
        db.execute(text('UPDATE twinpay.memberships SET active=true WHERE user_id=:id'),{'id':uid})
    assert validate(c,t).status_code==401
    result=validate(c,t,key='b')
    assert result.status_code==200,result.text
    assert result.json()['outcome']=='PENDING_CONFIRMATION'
    assert result.json()['exporter_confirmed'] is False


def test_cancelled_transaction_and_stale_revision_cannot_validate(context):
    c=context;t=create_transaction(c)
    fresh=c['e'].post('/api/v1/transactions/'+t['id']+'/revisions',headers=c['eh'],json=revised_body(t)).json()
    assert validate(c,t).status_code==409
    cancelled=c['e'].post('/api/v1/transactions/'+t['id']+'/cancel',headers=c['eh'],json={'expected_revision_id':fresh['current_revision_id']})
    assert cancelled.status_code==200,cancelled.text
    assert validate(c,fresh).json()['outcome']=='NOT_OPEN'


def test_validation_and_suspension_history_cannot_be_edited_or_deleted(context):
    c=context;t=create_transaction(c);validate(c,t)
    body={'expected_version_id':c['data']['proposal']['id'],'reason':'Controlled security suspension'}
    assert c['a'].post('/api/v1/instructions/'+c['data']['id']+'/suspend',headers=c['ah'],json=body).status_code==200
    for sql in ['DELETE FROM twinpay.validation_records',"UPDATE twinpay.validation_records SET outcome='VALID'",'DELETE FROM twinpay.instruction_suspensions',"UPDATE twinpay.instruction_suspensions SET reason='rewritten'"]:
        with pytest.raises(DBAPIError):
            with c['engine'].begin() as db:db.execute(text(sql))


def test_concurrent_validation_and_activation_produce_consistent_snapshots(context):
    c=context;t=create_transaction(c);both_confirm(c,t)
    proposal,approval=new_proposal(c);barrier=Barrier(2)
    def check():
        client=TestClient(app);client.cookies.set('twinpay_session',c['b'].cookies.get('twinpay_session'),path='/api/v1');barrier.wait(timeout=10)
        return client.post('/api/v1/transactions/'+t['id']+'/validate',headers=c['bh'],json=confirmation(t))
    def activate():
        client=TestClient(app);client.cookies.set('twinpay_session',c['a'].cookies.get('twinpay_session'),path='/api/v1');barrier.wait(timeout=10)
        return client.post('/api/v1/changes/'+proposal['proposal']['change_request_id']+'/activate',headers=c['ah'],json=activation(proposal,approval['id']))
    with ThreadPoolExecutor(max_workers=2) as pool:
        checked=pool.submit(check);activated=pool.submit(activate)
        result=checked.result(timeout=20);assert result.status_code==200,result.text
        assert activated.result(timeout=20).status_code==200
    snapshot=result.json()
    assert snapshot['outcome'] in ('VALID','REVALIDATION_REQUIRED')
    if snapshot['outcome']=='VALID':assert snapshot['bound_instruction_version_id']==snapshot['current_instruction_version_id']
    else:assert snapshot['current_instruction_version_id']==proposal['proposal']['id']
    assert validate(c,t).json()['outcome']=='REVALIDATION_REQUIRED'
