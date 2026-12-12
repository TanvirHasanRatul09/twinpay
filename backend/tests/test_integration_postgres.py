"""Cross-upgrade acceptance. Synthetic transport and disposable PostgreSQL only."""
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,text,func,event
from sqlalchemy.orm import Session
from app.main import app
from app.auth import database
from app.models import (NotificationOutbox,NotificationRecipient,TrustedContact,CompanyConfirmationEvidence,NotificationDeliveryEvent,InstructionActivation,Approval,SmsAttempt,AuditEvent,now)
from app.worker import process_once
from app.sms_adapter import SmsResult
from app import notifications as notice
from test_transactions_postgres import context,create_transaction
from test_representative_reports_postgres import flow,designated,REASON
from test_company_confirmation_postgres import confirmation
from test_safe_activation_postgres import ready,contact_channel,confirm,approve,activate,grant,callback,unchanged
from test_notifications_postgres import Adapter

@pytest.mark.parametrize('invalid',['unsupported','recipient_revoked','contact_revoked','missing'])
def test_live_worker_never_calls_adapter_for_unusable_recipient(isolated,invalid):
    import json
    from app.security import cipher
    from app.notifications import address_hash
    engine,_,(owner,_)=isolated;settings=notice.get_settings();settings.applink_mode='live'
    with Session(engine) as db:
        contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==owner))
        address='tel:+8801700000000'
        recipient=NotificationRecipient(organization_id=owner,contact_id=contact.id,
            encrypted_address=cipher().encrypt(json.dumps({'organization_id':owner,'contact_id':contact.id,'address':address}).encode()).decode(),
            address_hash=address_hash(address),masked_address='***0000',support_confirmed=invalid!='unsupported',active=invalid!='recipient_revoked')
        db.add(recipient);db.flush()
        if invalid=='contact_revoked':contact.active=False
        alert=NotificationOutbox(event_key='upgrade7-generic',event_type='SMS_INTEGRATION_TEST',organization_id=owner,object_ref='synthetic-ref',transport_mode='live',status='QUEUED',recipient_id=None if invalid=='missing' else recipient.id)
        db.add(alert);db.commit();identifier=alert.id
    adapter=Adapter(SmsResult('API_ACCEPTED','SYNTHETIC'))
    assert process_once(engine,settings,adapter) and adapter.calls==0
    with Session(engine) as db:assert db.get(NotificationOutbox,identifier).status=='PORTAL_ONLY'

@pytest.mark.parametrize('confirmation',['live_stub'],indirect=True)
def test_duplicate_out_of_order_and_concurrent_receipts_do_not_confirm(ready):
    s=ready;settings=notice.get_settings();fake=Adapter(SmsResult('API_ACCEPTED','SYNTHETIC','integration-request','integration-message'))
    assert process_once(s['engine'],settings,fake)
    settings.applink_callback_enabled=True;settings.applink_callback_cidrs='192.0.2.0/24'
    receipt={'destinationAddress':'tel:+8801700000000','timeStamp':'20261212120000','requestId':'integration-message','deliveryStatus':'DELIVERED'}
    def send(status):return TestClient(app,client=('192.0.2.1',1234)).post('/api/v1/applink/delivery',json={**receipt,'deliveryStatus':status})
    with ThreadPoolExecutor(2) as pool:assert [r.status_code for r in pool.map(send,['DELIVERED','DELIVERED'])]==[200,200]
    for status in ('UNDELIVERABLE','ACCEPTED','EXPIRED','DELIVERED'):assert send(status).status_code==200
    with Session(s['engine']) as db:
        alert=db.scalar(select(NotificationOutbox).where(NotificationOutbox.event_type=='COMPANY_CONFIRMATION_REQUESTED'))
        assert alert.status=='DELIVERED'
        assert db.scalar(select(func.count()).select_from(CompanyConfirmationEvidence))==0
        assert db.scalar(select(func.count()).select_from(NotificationDeliveryEvent).where(NotificationDeliveryEvent.status=='DELIVERED'))==1
    assert s['rep'].get(s['path']).json()['status']=='PENDING'
    assert approve(s).status_code==409
    unchanged(s)
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json={**s['body'],'decision':'DENY'}).status_code==201
    assert send('DELIVERED').status_code==200 and send('ACCEPTED').status_code==200
    assert s['rep'].get(s['path']).json()['status']=='DENIED'
    with Session(s['engine']) as db:assert db.scalar(select(func.count()).select_from(CompanyConfirmationEvidence).where(CompanyConfirmationEvidence.decision=='CONFIRM'))==0

def test_concurrent_approvals_bind_one_current_record(ready):
    s=ready;identifier=confirm(s)
    with ThreadPoolExecutor(2) as pool:responses=list(pool.map(lambda _:approve(s,identifier),range(2)))
    assert sorted(r.status_code for r in responses)==[201,409]
    with Session(s['engine']) as db:assert db.scalar(select(func.count()).select_from(Approval).where(Approval.confirmation_id==identifier))==1
    unchanged(s)

def test_direct_confirmation_invalidates_fallback_without_relabelling(ready):
    s=ready;grant_id=grant(s);verified=callback(s,grant_id);assert verified.status_code==201
    old=approve(s,fallback_grant_id=grant_id,verification_id=verified.json()['id']);assert old.status_code==201
    direct=confirm(s)
    assert activate(s,old.json()['id']).status_code==409
    fresh=approve(s,direct);assert fresh.status_code==201,fresh.text
    assert activate(s,fresh.json()['id']).status_code==200
    with Session(s['engine']) as db:
        historical=db.get(Approval,old.json()['id']);assert historical.confirmation_id is None and historical.fallback_grant_id==grant_id
    summary=s['rep'].get(s['path']).json();assert summary['status']=='USED' and not summary['valid'] and not summary['can_decide']

@pytest.mark.parametrize('failure',['audit','outbox'])
def test_activation_side_effect_failures_roll_back_complete_transaction(ready,monkeypatch,failure):
    from sqlalchemy.exc import SQLAlchemyError
    s=ready;approved=approve(s,confirm(s));assert approved.status_code==201
    def fail(*args,**kwargs):raise SQLAlchemyError('Synthetic private exception sentinel')
    monkeypatch.setattr('app.reviews.'+('audit' if failure=='audit' else 'queue_event'),fail)
    response=activate(s,approved.json()['id']);assert response.status_code==503
    assert 'sentinel' not in response.text
    unchanged(s)
    with Session(s['engine']) as db:assert not db.scalar(select(AuditEvent.id).where(AuditEvent.event=='INSTRUCTION_ACTIVATED',AuditEvent.object_ref==s['body']['version_id']))


def test_runtime_role_can_confirm_approve_activate_but_cannot_rewrite_evidence(ready):
    from app.setup_demo import grant_runtime
    from app.preflight import database_checks
    s=ready
    original=app.dependency_overrides[database]
    with s['engine'].begin() as connection:
        assert database_checks(connection)['runtime_not_administrator']=='blocked'
        connection.exec_driver_sql('CREATE ROLE twinpay_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT')
        grant_runtime(connection)
    def override():
        with Session(s['engine']) as db:
            def set_role(session,transaction,connection):connection.exec_driver_sql('SET LOCAL ROLE twinpay_runtime')
            event.listen(db,'after_begin',set_role)
            yield db
    app.dependency_overrides[database]=override
    try:
        with s['engine'].begin() as connection:
            connection.exec_driver_sql('SET LOCAL ROLE twinpay_runtime')
            assert set(database_checks(connection).values())=={'passed'}
        t=create_transaction(s)
        evidence=confirm(s);approved=approve(s,evidence);assert approved.status_code==201,approved.text
        response=activate(s,approved.json()['id']);assert response.status_code==200,response.text
        assert response.json()['affected_open_transactions']==1
        from sqlalchemy.exc import DBAPIError
        with pytest.raises(DBAPIError),s['engine'].begin() as connection:
            connection.exec_driver_sql('SET LOCAL ROLE twinpay_runtime')
            connection.execute(text('DELETE FROM twinpay.instruction_activations'))
    finally:
        app.dependency_overrides[database]=original
        with s['engine'].begin() as connection:
            connection.exec_driver_sql('DROP OWNED BY twinpay_runtime')
            connection.exec_driver_sql('DROP ROLE twinpay_runtime')


def test_portal_only_alert_does_not_claim_sms_was_queued(ready):
    s=ready;notice.get_settings().applink_mode='mock'
    with Session(s['engine']) as db:
        row=notice.enqueue(db,'COMPANY_CONFIRMATION_REQUESTED',s['owner'],s['body']['request_id'],event_key='upgrade7-portal-audit')
        db.flush();identifier=row.id;db.commit()
        assert row.status=='PORTAL_ONLY'
        assert not db.scalar(select(AuditEvent.id).where(AuditEvent.event=='SMS_QUEUED',AuditEvent.object_ref==identifier))
