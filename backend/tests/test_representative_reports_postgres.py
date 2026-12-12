"""Upgrade 4 acceptance uses only fresh isolated PostgreSQL and synthetic identities."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,text,func
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError
from app.main import app
from app.auth import COOKIE
from app.models import (User,Membership,Organization,TrustedContact,PlatformAuthority,RepresentativeState,RepresentativeRequest,
                        BuyerReport,WorkflowOrigin,PaymentInstruction,InstructionVersion,NotificationOutbox,AuditEvent,now)
from app.security import password_hash,cipher,totp
from app.platform_admin import change_authority
from test_transactions_postgres import context
from test_registry_postgres import signed_client,DETAILS,ORIGIN
from test_reviews_postgres import verify,approve,activation

REASON='Independent established representative evidence reviewed'
SUSPECT={**DETAILS,'account_number':'0000048210'}

@pytest.fixture
def flow(context):
    state=context
    engine=state['engine']
    hashed=password_hash('test password')
    with Session(engine) as db:
        ids={}
        for email,role in [('representative@example.com','verifier'),('alternate@example.com','operator'),('platform@example.com',None),('real-requester@example.com','requester')]:
            user=User(email=email,password_hash=hashed,totp_encrypted=cipher().encrypt(state['secret'].encode()).decode(),email_verified_at=now())
            db.add(user);db.flush();ids[email]=user.id
            if role: db.add(Membership(user_id=user.id,organization_id=state['owner'],role=role,access_approved=True))
        db.commit();change_authority(db,ids['platform@example.com'],True,'Owner controlled synthetic provisioning')
        for email,user_id in list(ids.items()):
            member=db.scalar(select(Membership).where(Membership.user_id==user_id))
            if member: ids[email+':membership']=member.id
    reviewer,rh=signed_client(state['secret'],email='reviewer@demo')
    platform=TestClient(app)
    response=platform.post('/api/v1/auth/login',headers=ORIGIN,json={'email':'platform@example.com','password':'test password'})
    assert response.status_code==200
    ph={**ORIGIN,'X-CSRF-Token':response.json()['csrf_token']}
    stepped=platform.post('/api/v1/auth/step-up',headers=ph,json={'code':totp(state['secret'],int(__import__('time').time()//30))})
    assert stepped.status_code==200
    ph={**ORIGIN,'X-CSRF-Token':stepped.json()['identity']['csrf_token']}
    state.update(reviewer=reviewer,rh=rh,platform=platform,ph=ph,ids=ids)
    return state


def nominate(state,*,email='representative@example.com',revision=0):
    return state['reviewer'].post('/api/v1/representative/nominations',headers=state['rh'],json={
        'candidate_membership_id':state['ids'][email+':membership'],'expected_revision':revision,'justification':REASON})


def designate(state,*,email='representative@example.com',revision=0):
    row=nominate(state,email=email,revision=revision)
    assert row.status_code==201
    response=state['platform'].post('/api/v1/platform/representative-nominations/'+row.json()['id']+'/decide',headers=state['ph'],json={'decision':'APPROVE','reason':REASON})
    assert response.status_code==200
    return response.json()


def report(state,*,client=None,headers=None,details=None,note='Bank details looked suspicious; manual review only'):
    return (client or state['b']).post('/api/v1/instructions/'+state['data']['id']+'/buyer-reports',headers=headers or state['bh'],json={
        'observed_version_id':state['data']['proposal']['id'],'details':details or SUSPECT,'note':note})


def adopt(state,report_id,latest=1,*,client=None,headers=None):
    return (client or state['r']).post('/api/v1/buyer-reports/'+report_id+'/adopt',headers=headers or state['rh_requester'],json={
        'expected_current_version_id':state['data']['proposal']['id'],'expected_latest_version_number':latest})


@pytest.fixture
def designated(flow):
    flow['rh_requester']={**ORIGIN,'X-CSRF-Token':flow['r'].get('/api/v1/auth/me').json()['csrf_token']}
    designate(flow)
    return flow


def test_role_alone_and_missing_representative_do_not_enable_new_workflow(flow):
    assert flow['v'].get('/api/v1/representative').json()['available'] is False
    assert report(flow).status_code==409
    response=flow['r'].post('/api/v1/instructions/'+flow['data']['id']+'/reviewed-changes',headers=flow['rh_requester'] if 'rh_requester' in flow else {**ORIGIN,'X-CSRF-Token':flow['r'].get('/api/v1/auth/me').json()['csrf_token']},json={
        'expected_current_version_id':flow['data']['proposal']['id'],'expected_latest_version_number':1,'details':SUSPECT})
    assert response.status_code==409


def test_independent_designation_and_no_self_or_cross_organization_nomination(flow):
    with Session(flow['engine']) as db:
        own=db.scalar(select(Membership).where(Membership.user_id==db.scalar(select(User.id).where(User.email=='reviewer@demo'))))
        self_id=own.id
        buyer=db.scalar(select(Membership).where(Membership.user_id==db.scalar(select(User.id).where(User.email=='buyer-op@demo'))))
        buyer_id=buyer.id
    for membership_id,expected in [(self_id,403),(buyer_id,404)]:
        assert flow['reviewer'].post('/api/v1/representative/nominations',headers=flow['rh'],json={'candidate_membership_id':membership_id,'expected_revision':0,'justification':REASON}).status_code==expected
    assert flow['r'].post('/api/v1/representative/nominations',headers={**ORIGIN,'X-CSRF-Token':flow['r'].get('/api/v1/auth/me').json()['csrf_token']},json={'candidate_membership_id':flow['ids']['representative@example.com:membership'],'expected_revision':0,'justification':REASON}).status_code==403
    nomination=nominate(flow)
    assert nomination.status_code==201 and not flow['r'].get('/api/v1/representative').json()['available']
    path='/api/v1/platform/representative-nominations/'+nomination.json()['id']+'/decide'
    assert flow['reviewer'].post(path,headers=flow['rh'],json={'decision':'APPROVE','reason':REASON}).status_code==403
    assert flow['platform'].post(path,headers=flow['ph'],json={'decision':'APPROVE','reason':REASON}).status_code==200
    assert flow['platform'].post(path,headers=flow['ph'],json={'decision':'APPROVE','reason':REASON}).status_code==409
    status=flow['r'].get('/api/v1/representative').json()
    assert status['available'] and status['representative_id']==flow['ids']['representative@example.com'] and status['revision']==1


def test_report_is_a_signal_and_adoption_keeps_provenance_and_zeros(designated):
    state=designated
    with Session(state['engine']) as db:
        before=(db.get(PaymentInstruction,state['data']['id']).latest_version_number,db.scalar(select(func.count()).select_from(NotificationOutbox)))
    response=report(state,note='<img src="https://suspicious.invalid/image" onerror="alert(1)">')
    assert response.status_code==201 and response.json()['status']=='REPORTED'
    report_id=response.json()['id']
    with Session(state['engine']) as db:
        assert db.get(PaymentInstruction,state['data']['id']).latest_version_number==before[0]
        row=db.get(BuyerReport,report_id)
        assert SUSPECT['account_number'] not in row.encrypted_payload and 'https://' not in row.encrypted_note
        initiator=row.initiator_id
    detail=state['b'].get('/api/v1/buyer-reports/'+report_id)
    assert detail.json()['details']['account_number']=='0000048210'
    adopted=adopt(state,report_id)
    assert adopted.status_code==201
    proposal=adopted.json()['proposal']
    assert proposal['workflow']=='REVIEWED_REPRESENTATIVE' and proposal['activation_blocked_until_upgrade'] is None
    assert proposal['details']['account_number']=='0000048210'
    with Session(state['engine']) as db:
        origin=db.get(WorkflowOrigin,proposal['id']);row=db.get(BuyerReport,report_id)
        assert origin.initiator_id==initiator==row.initiator_id and origin.owner_authorized_by==row.adopted_by
        assert origin.owner_authorized_by!=origin.initiator_id
        assert db.get(PaymentInstruction,state['data']['id']).current_version_id==state['data']['proposal']['id']
        assert db.scalar(select(func.count()).select_from(NotificationOutbox))==before[1]+1
        assert not db.scalar(select(AuditEvent.id).where(AuditEvent.object_ref.like('%0000048210%')))
    assert adopt(state,report_id,latest=2).status_code==409


@pytest.mark.parametrize('unauthorized',['relationship','grant','outsider','owner','no_csrf'])
def test_unauthorized_buyer_reports_are_denied(designated,unauthorized):
    state=designated
    client,headers=state['b'],state['bh']
    if unauthorized in ('relationship','grant'):
        with state['engine'].begin() as connection:
            table='relationships' if unauthorized=='relationship' else 'instruction_access_grants'
            connection.execute(text('UPDATE twinpay.'+table+' SET active=false'))
    if unauthorized=='outsider': client,headers=signed_client(state['secret'],email='outsider-op@demo')
    if unauthorized=='owner': client,headers=state['e'],state['eh']
    if unauthorized=='no_csrf': headers=ORIGIN
    result=report(state,client=client,headers=headers)
    assert result.status_code in (403,404)
    with Session(state['engine']) as db: assert db.scalar(select(func.count()).select_from(BuyerReport))==0


def test_cross_organization_report_read_and_adoption_are_denied(designated):
    state=designated;row=report(state).json()
    outsider,oh=signed_client(state['secret'],email='outsider-op@demo')
    assert outsider.get('/api/v1/buyer-reports/'+row['id']).status_code==404
    assert outsider.get('/api/v1/buyer-reports').json()==[]
    assert state['b'].post('/api/v1/buyer-reports/'+row['id']+'/adopt',headers=state['bh'],json={'expected_current_version_id':state['data']['proposal']['id'],'expected_latest_version_number':1}).status_code==403
    with state['engine'].begin() as connection: connection.execute(text('UPDATE twinpay.instruction_access_grants SET active=false'))
    assert state['b'].get('/api/v1/buyer-reports/'+row['id']).status_code==404
    assert state['r'].get('/api/v1/buyer-reports/'+row['id']).status_code==200
    assert adopt(state,row['id']).status_code==404


@pytest.mark.parametrize('changed',['revoked','role_restore','contact','reassigned','reporter_restore'])
def test_revoked_or_reassigned_authority_blocks_stale_reports(designated,changed):
    state=designated;row=report(state).json()
    if changed=='revoked':
        assert state['reviewer'].post('/api/v1/representative/revoke',headers=state['rh'],json={'expected_revision':1,'reason':REASON}).status_code==200
    elif changed=='reassigned': designate(state,email='alternate@example.com',revision=1)
    elif changed=='contact':
        with Session(state['engine']) as db:
            contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==state['owner']))
            contact.active=False;contact.auth_revision+=1;db.commit()
    else:
        user_id=state['ids']['representative@example.com'] if changed=='role_restore' else row['initiating_user_id']
        with state['engine'].begin() as connection:
            connection.execute(text('UPDATE twinpay.memberships SET active=false WHERE user_id=:id'),{'id':user_id})
            connection.execute(text('UPDATE twinpay.memberships SET active=true WHERE user_id=:id'),{'id':user_id})
    assert adopt(state,row['id']).status_code==409
    with Session(state['engine']) as db: assert db.get(PaymentInstruction,state['data']['id']).latest_version_number==1


def test_activation_is_blocked_through_api_and_database(designated):
    state=designated;row=report(state).json();adopted=adopt(state,row['id'])
    assert adopted.status_code==201
    proposal=adopted.json()['proposal'];data={**state['data'],'proposal':proposal}
    # A historical/manual path cannot bypass current direct-confirmation requirements.
    assert state['v'].post('/api/v1/changes/'+proposal['change_request_id']+'/verify',headers=state['vh'],json={
        'fingerprint':proposal['fingerprint'],'method':'SIMULATED_INDEPENDENT_REVIEW','outcome':'PASS','evidence_reference':'DEMO-CALL-001'}).status_code==409
    assert state['a'].post('/api/v1/changes/'+proposal['change_request_id']+'/activate',headers=state['ah'],json=activation(data,'a'*36)).status_code==409
    for statement in ["UPDATE twinpay.instruction_versions SET status='ACTIVE' WHERE id=:version",
                      'UPDATE twinpay.payment_instructions SET current_version_id=:version WHERE id=:instruction',
                      "UPDATE twinpay.change_requests SET status='ACTIVATED' WHERE version_id=:version",
                      "UPDATE twinpay.instruction_versions SET workflow='LEGACY_DEMO' WHERE id=:version",
                      'DELETE FROM twinpay.workflow_origins WHERE version_id=:version']:
        with pytest.raises(DBAPIError):
            with state['engine'].begin() as connection:
                connection.execute(text(statement),{'version':proposal['id'],'instruction':state['data']['id']})


def test_report_and_designation_history_cannot_be_overwritten(designated):
    state=designated;row=report(state).json()
    for statement in ["UPDATE twinpay.buyer_reports SET initiator_id=:other WHERE id=:id",
                      "UPDATE twinpay.buyer_reports SET encrypted_payload='replacement' WHERE id=:id",
                      'DELETE FROM twinpay.buyer_reports WHERE id=:id',
                      "UPDATE twinpay.representative_requests SET contact_id=:other",
                      'UPDATE twinpay.representative_states SET revision=0',
                      "UPDATE twinpay.trusted_contacts SET label='replacement'",
                      'DELETE FROM twinpay.trusted_contacts']:
        with pytest.raises(DBAPIError):
            with state['engine'].begin() as connection:
                connection.execute(text(statement),{'id':row['id'],'other':state['ids']['alternate@example.com']})
    bad=state['reviewer'].post('/api/v1/representative/nominations',headers=state['rh'],json={
        'candidate_membership_id':state['ids']['alternate@example.com:membership'],'expected_revision':1,'justification':REASON,'contact_id':'chosen'})
    assert bad.status_code==422


def test_concurrent_adoption_is_single_use(designated):
    state=designated;row=report(state).json();cookie=state['r'].cookies.get(COOKIE)
    def submit(_):
        client=TestClient(app);client.cookies.set(COOKIE,cookie)
        return client.post('/api/v1/buyer-reports/'+row['id']+'/adopt',headers=state['rh_requester'],json={'expected_current_version_id':state['data']['proposal']['id'],'expected_latest_version_number':1}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool: statuses=list(pool.map(submit,range(2)))
    assert sorted(statuses)==[201,409]
    with Session(state['engine']) as db: assert db.get(PaymentInstruction,state['data']['id']).latest_version_number==2


def test_real_owner_cannot_use_legacy_proposal_to_bypass_new_workflow(flow):
    state=flow
    client=TestClient(app)
    response=client.post('/api/v1/auth/login',headers=ORIGIN,json={'email':'real-requester@example.com','password':'test password'})
    headers={**ORIGIN,'X-CSRF-Token':response.json()['csrf_token']}
    stepped=client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(state['secret'],int(__import__('time').time()//30))})
    headers={**ORIGIN,'X-CSRF-Token':stepped.json()['identity']['csrf_token']}
    body={'expected_current_version_id':state['data']['proposal']['id'],'expected_latest_version_number':1,'details':SUSPECT}
    assert client.post('/api/v1/instructions/'+state['data']['id']+'/changes',headers=headers,json=body).status_code==409
    designate(state)
    result=client.post('/api/v1/instructions/'+state['data']['id']+'/changes',headers=headers,json=body)
    assert result.status_code==201 and result.json()['workflow']=='REVIEWED_REPRESENTATIVE'


def test_requester_candidate_missing_contact_and_expired_review_step_up_are_denied(flow):
    state=flow
    assert nominate(state,email='real-requester@example.com').status_code==409
    nomination=nominate(state)
    assert nomination.status_code==201
    from app.models import SessionRecord
    from app.security import digest
    with Session(state['engine']) as db:
        record=db.get(SessionRecord,digest(state['platform'].cookies.get(COOKIE)))
        record.step_up_at=now()-timedelta(seconds=301);db.commit()
    path='/api/v1/platform/representative-nominations/'+nomination.json()['id']+'/decide'
    assert state['platform'].post(path,headers=state['ph'],json={'decision':'APPROVE','reason':REASON}).status_code==403
    with Session(state['engine']) as db:
        db.get(SessionRecord,digest(state['platform'].cookies.get(COOKIE))).step_up_at=now();db.commit()
    assert state['platform'].post(path,headers=state['ph'],json={'decision':'REJECT','reason':REASON}).status_code==200
    from app.trusted_contact_admin import revoke
    with Session(state['engine']) as db: revoke(db,state['owner'],REASON)
    assert nominate(state).status_code==409


def test_reapproving_same_identity_never_revives_old_proposal_epoch(designated):
    state=designated;row=report(state).json();adopted=adopt(state,row['id'])
    assert adopted.status_code==201
    proposal=adopted.json()['proposal']
    result=state['reviewer'].post('/api/v1/representative/revoke',headers=state['rh'],json={'expected_revision':1,'reason':REASON})
    assert result.status_code==200 and result.json()['revision']==2
    designate(state,revision=2)
    assert state['r'].get('/api/v1/representative').json()['revision']==3
    result=state['v'].post('/api/v1/changes/'+proposal['change_request_id']+'/verify',headers=state['vh'],json={
        'fingerprint':proposal['fingerprint'],'method':'SIMULATED_INDEPENDENT_REVIEW','outcome':'PASS','evidence_reference':'Independent callback test'})
    assert result.status_code==409


def test_concurrent_nominations_have_one_pending_candidate(flow):
    state=flow;cookie=state['reviewer'].cookies.get(COOKIE)
    def submit(email):
        client=TestClient(app);client.cookies.set(COOKIE,cookie)
        return client.post('/api/v1/representative/nominations',headers=state['rh'],json={
            'candidate_membership_id':state['ids'][email+':membership'],'expected_revision':0,'justification':REASON}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses=list(pool.map(submit,['representative@example.com','alternate@example.com']))
    assert sorted(statuses)==[201,409]


def test_established_contact_bootstrap_cannot_replace_existing_contact(isolated):
    from app.trusted_contact_admin import provision,revoke
    engine,_,_=isolated
    with Session(engine) as db:
        org=Organization(name='Independently established owner',kind='exporter');db.add(org);db.commit();organization_id=org.id
        provision(db,organization_id,'Established representative contact',REASON)
        contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==organization_id))
        contact_id=contact.id
        with pytest.raises(ValueError): provision(db,organization_id,'A replacement',REASON)
        db.rollback();revoke(db,organization_id,REASON)
        contact=db.get(TrustedContact,contact_id)
        assert not contact.active and contact.auth_revision==2
        with pytest.raises(ValueError): provision(db,organization_id,'A replacement after revocation',REASON)
        assert db.get(RepresentativeState,organization_id) is None


@pytest.mark.parametrize('isolated',['0011_organization_governance'],indirect=True)
def test_migration_preserves_contacts_and_denies_runtime_provenance_edits(isolated):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    engine,_,_=isolated
    with engine.begin() as connection:
        before=connection.execute(text('SELECT id,organization_id,label,channel FROM twinpay.trusted_contacts ORDER BY id')).all()
        assert not connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime'"))
        connection.execute(text('CREATE ROLE twinpay_runtime NOLOGIN'))
    try:
        command.upgrade(Config(str(Path(__file__).resolve().parents[1]/'alembic.ini')),'head')
        with engine.begin() as connection:
            assert connection.execute(text('SELECT id,organization_id,label,channel FROM twinpay.trusted_contacts ORDER BY id')).all()==before
            assert connection.scalar(text('SELECT bool_and(active AND auth_revision=1) FROM twinpay.trusted_contacts'))
            for table,column in [('buyer_reports','initiator_id'),('buyer_reports','encrypted_payload'),('representative_requests','candidate_id')]:
                assert not connection.scalar(text("SELECT has_column_privilege('twinpay_runtime',:table,:column,'UPDATE')"),{'table':'twinpay.'+table,'column':column})
            for permission in ('UPDATE','DELETE'):
                assert not connection.scalar(text("SELECT has_table_privilege('twinpay_runtime','twinpay.workflow_origins',:permission)"),{'permission':permission})
            assert connection.scalar(text("SELECT has_column_privilege('twinpay_runtime','twinpay.buyer_reports','adopted_by','UPDATE')"))
            assert not connection.scalar(text("SELECT has_column_privilege('twinpay_runtime','twinpay.trusted_contacts','label','UPDATE')"))
    finally:
        with engine.begin() as connection:
            connection.execute(text('DROP OWNED BY twinpay_runtime'))
            connection.execute(text('DROP ROLE twinpay_runtime'))


def test_new_workflow_rejection_never_queues_a_legacy_confirmation_recipient(designated):
    state=designated;row=report(state).json();adopted=adopt(state,row['id'])
    assert adopted.status_code==201
    proposal=adopted.json()['proposal']
    with Session(state['engine']) as db: before=db.scalar(select(func.count()).select_from(NotificationOutbox))
    result=state['a'].post('/api/v1/changes/'+proposal['change_request_id']+'/decision',headers=state['ah'],json={
        'fingerprint':proposal['fingerprint'],'decision':'REJECT','reason':'Suspicious details independently rejected'})
    assert result.status_code==201
    with Session(state['engine']) as db:
        assert db.scalar(select(func.count()).select_from(NotificationOutbox))==before
        assert db.get(InstructionVersion,proposal['id']).status=='REJECTED'
