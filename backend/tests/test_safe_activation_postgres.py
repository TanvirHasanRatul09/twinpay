"""Upgrade 6 real authorization, expiry, atomicity and transaction regression cases."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import time
import pytest
from sqlalchemy import select,text,func
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError
from fastapi.testclient import TestClient
from app.main import app
from app.models import User,Membership,Approval,InstructionActivation,InstructionVersion,PaymentInstruction,NotificationOutbox,CompanyConfirmationEvidence,CallbackGrant,AuditEvent,now
from app.security import password_hash,cipher,totp
from test_transactions_postgres import context,create_transaction
from test_representative_reports_postgres import flow,designated,report,adopt,REASON
from test_company_confirmation_postgres import confirmation
from test_registry_postgres import ORIGIN
from test_validation_postgres import both_confirm,validate


@pytest.fixture
def contact_channel(request):return getattr(request,'param','ESTABLISHED_OFFLINE_CONTACT')


def real_login(state,email,step=0):
    client=TestClient(app);response=client.post('/api/v1/auth/login',headers=ORIGIN,json={'email':email,'password':'test password'})
    assert response.status_code==200,response.text
    headers={**ORIGIN,'X-CSRF-Token':response.json()['csrf_token']}
    stepped=client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(state['secret'],int(time.time()//30)+step)})
    assert stepped.status_code==200,stepped.text
    return client,{**ORIGIN,'X-CSRF-Token':stepped.json()['identity']['csrf_token']}

@pytest.fixture
def ready(confirmation):
    s=confirmation
    with Session(s['engine']) as db:
        for email,role in [('safe-approver@example.com','approver'),('callback-verifier@example.com','verifier')]:
            user=User(email=email,password_hash=password_hash('test password'),email_verified_at=now(),totp_encrypted=cipher().encrypt(s['secret'].encode()).decode())
            db.add(user);db.flush();db.add(Membership(user_id=user.id,organization_id=s['owner'],role=role,access_approved=True))
        db.commit()
    s['sa'],s['sah']=real_login(s,'safe-approver@example.com');s['cv'],s['cvh']=real_login(s,'callback-verifier@example.com')
    s['root']='/api/v1/changes/'+s['body']['change_id']
    return s

def confirm(s):
    response=s['rep'].post(s['path']+'/decision',headers=s['headers'],json=s['body']);assert response.status_code==201,response.text
    with Session(s['engine']) as db:return db.scalar(select(CompanyConfirmationEvidence.id).where(CompanyConfirmationEvidence.request_id==s['body']['request_id']))

def approve(s,evidence=None,**extra):
    return s['sa'].post(s['root']+'/decision',headers=s['sah'],json={'fingerprint':s['body']['fingerprint'],'decision':'APPROVE','reason':REASON,'confirmation_id':evidence,**extra})

def activate(s,approval_id):
    return s['sa'].post(s['root']+'/activate',headers=s['sah'],json={'fingerprint':s['body']['fingerprint'],'approval_id':approval_id})

def unchanged(s):
    with Session(s['engine']) as db:
        assert db.get(PaymentInstruction,s['data']['id']).current_version_id==s['body']['base_version_id']
        assert db.scalar(select(func.count()).select_from(InstructionActivation))==0

def test_direct_approval_activation_and_transaction_revalidation(ready):
    s=ready;t=create_transaction(s);both_confirm(s,t);assert validate(s,t).json()['outcome']=='VALID'
    identifier=confirm(s);approval=approve(s,identifier);assert approval.status_code==201,approval.text
    with Session(s['engine']) as db:
        assert db.get(Approval,approval.json()['id']).confirmation_id==identifier
        assert db.get(InstructionVersion,s['body']['version_id']).status=='PROPOSED'
    result=activate(s,approval.json()['id']);assert result.status_code==200,result.text
    assert result.json()['affected_open_transactions']==1
    assert validate(s,t).json()['outcome']!='VALID'
    from test_transactions_postgres import revised_body
    revised=s['e'].post('/api/v1/transactions/'+t['id']+'/revisions',headers=s['eh'],json=revised_body(t,instruction_version_id=s['body']['version_id']))
    assert revised.status_code==201,revised.text
    assert validate(s,revised.json()).json()['outcome']=='PENDING_CONFIRMATION'
    both_confirm(s,revised.json())
    assert validate(s,revised.json()).json()['outcome']=='VALID' 
    with Session(s['engine']) as db:
        assert db.get(PaymentInstruction,s['data']['id']).current_version_id==s['body']['version_id']
        assert db.get(InstructionVersion,s['body']['base_version_id']).status=='SUPERSEDED'
        assert db.scalar(select(func.count()).select_from(InstructionActivation))==1
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.event=='INSTRUCTION_ACTIVATED',AuditEvent.object_ref==s['body']['version_id']))
    assert activate(s,approval.json()['id']).status_code==409
    with pytest.raises(DBAPIError),s['engine'].begin() as connection:connection.execute(text('DELETE FROM twinpay.instruction_activations'))

@pytest.mark.parametrize('state',['pending','denied','wrong_evidence','manual_old'])
def test_unconfirmed_or_wrong_evidence_cannot_approve(ready,state):
    s=ready;identifier=None
    if state=='denied':assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json={**s['body'],'decision':'DENY'}).status_code==201
    if state=='wrong_evidence':confirm(s);identifier='a'*36
    response=approve(s,identifier,**({'verification_id':'b'*36} if state=='manual_old' else {}))
    assert response.status_code in (403,409),response.text
    unchanged(s)

@pytest.mark.parametrize('phase',['approval','activation'])
@pytest.mark.parametrize('change',['representative','membership','organization','contact','suspended'])
def test_stale_authority_and_suspension_block(ready,phase,change):
    s=ready;identifier=confirm(s);approval=approve(s,identifier) if phase=='activation' else None
    if approval is not None:assert approval.status_code==201,approval.text
    with s['engine'].begin() as connection:
        if change=='representative':connection.execute(text('UPDATE twinpay.representative_states SET revision=revision+1,designation_id=NULL WHERE organization_id=:id'),{'id':s['owner']})
        elif change=='membership':connection.execute(text('UPDATE twinpay.memberships SET active=false WHERE user_id=:id'),{'id':s['ids']['representative@example.com']})
        elif change=='organization':connection.execute(text('UPDATE twinpay.organizations SET eligible=false WHERE id=:id'),{'id':s['owner']})
        elif change=='contact':connection.execute(text('UPDATE twinpay.trusted_contacts SET active=false WHERE organization_id=:id'),{'id':s['owner']})
        else:connection.execute(text("UPDATE twinpay.instruction_versions SET status='SUSPENDED' WHERE id=:id"),{'id':s['body']['base_version_id']})
    response=activate(s,approval.json()['id']) if approval is not None else approve(s,identifier)
    assert response.status_code in (401,403,409),response.text
    unchanged(s)

def test_concurrent_activation_commits_once(ready):
    s=ready;approved=approve(s,confirm(s));assert approved.status_code==201,approved.text
    with ThreadPoolExecutor(2) as pool:responses=list(pool.map(lambda _:activate(s,approved.json()['id']),range(2)))
    assert sorted(r.status_code for r in responses)==[200,409],[r.text for r in responses]
    with Session(s['engine']) as db:
        assert db.scalar(select(func.count()).select_from(InstructionVersion).where(InstructionVersion.instruction_id==s['data']['id'],InstructionVersion.status=='ACTIVE'))==1

def test_activation_failure_rolls_back_every_effect(ready,monkeypatch):
    s=ready;t=create_transaction(s);approved=approve(s,confirm(s));assert approved.status_code==201
    def fail(*args):raise __import__('sqlalchemy').exc.SQLAlchemyError('Synthetic failure')
    monkeypatch.setattr('app.validation.mark_revalidation',fail)
    with Session(s['engine']) as db:before=db.scalar(select(func.count()).select_from(NotificationOutbox))
    assert activate(s,approved.json()['id']).status_code==503
    unchanged(s)
    with Session(s['engine']) as db:
        assert db.get(InstructionVersion,s['body']['base_version_id']).status=='ACTIVE'
        assert db.get(InstructionVersion,s['body']['version_id']).status=='PROPOSED'
        assert db.scalar(select(func.count()).select_from(NotificationOutbox))==before


def grant(s):
    response=s['platform'].post('/api/v1/platform/callback-authorizations',headers=s['ph'],json={'request_id':s['body']['request_id'],'reason':REASON})
    assert response.status_code==201,response.text
    return response.json()['id']

def callback(s,identifier):
    return s['cv'].post(s['root']+'/verify',headers=s['cvh'],json={'fingerprint':s['body']['fingerprint'],'fallback_grant_id':identifier,'method':'ESTABLISHED_CONTACT_CALLBACK','outcome':'PASS','evidence_reference':'Independently established offline case reference'})

def test_requester_cannot_select_or_authorize_callback(ready):
    s=ready
    assert callback(s,'a'*36).status_code==409
    assert s['r'].post('/api/v1/platform/callback-authorizations',headers=s['rh_requester'],json={'request_id':s['body']['request_id'],'reason':REASON}).status_code==403
    unchanged(s)

@pytest.mark.parametrize('contact_channel',['SIMULATED_TRUSTED_CHANNEL'],indirect=True)
def test_controlled_callback_requires_real_established_contact(ready):
    s=ready;identifier=grant(s)
    assert callback(s,identifier).status_code==422
    unchanged(s)

def test_denial_blocks_grant_and_callback(ready):
    s=ready;identifier=grant(s)
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json={**s['body'],'decision':'DENY'}).status_code==201
    assert callback(s,identifier).status_code==409
    assert s['platform'].post('/api/v1/platform/callback-authorizations',headers=s['ph'],json={'request_id':s['body']['request_id'],'reason':REASON}).status_code==409
    unchanged(s)


def test_callback_success_uses_new_exact_controlled_evidence(ready):
    s=ready;identifier=grant(s);verification=callback(s,identifier);assert verification.status_code==201,verification.text
    approval=approve(s,fallback_grant_id=identifier,verification_id=verification.json()['id']);assert approval.status_code==201,approval.text
    with Session(s['engine']) as db:
        assert db.get(Approval,approval.json()['id']).confirmation_id is None
        assert db.scalar(select(func.count()).select_from(CompanyConfirmationEvidence))==0
    result=activate(s,approval.json()['id']);assert result.status_code==200,result.text
    with pytest.raises(DBAPIError),s['engine'].begin() as connection:connection.execute(text('DELETE FROM twinpay.callback_grants'))

def test_fallback_never_overrides_denial_after_approval(ready):
    s=ready;identifier=grant(s);verification=callback(s,identifier);assert verification.status_code==201,verification.text
    approved=approve(s,fallback_grant_id=identifier,verification_id=verification.json()['id']);assert approved.status_code==201,approved.text
    assert s['rep'].post(s['path']+'/decision',headers=s['headers'],json={**s['body'],'decision':'DENY'}).status_code==201
    assert activate(s,approved.json()['id']).status_code==409
    unchanged(s)

@pytest.mark.parametrize('confirmation',[0.1],indirect=True)
@pytest.mark.parametrize('phase',['approval','activation','callback'])
def test_expiry_blocks_all_authorization_paths(ready,phase):
    s=ready;identifier=confirm(s) if phase!='callback' else grant(s)
    approved=approve(s,identifier) if phase=='activation' else None
    if approved is not None:assert approved.status_code==201,approved.text
    time.sleep(6.1)
    response=activate(s,approved.json()['id']) if phase=='activation' else callback(s,identifier) if phase=='callback' else approve(s,identifier)
    assert response.status_code==409,response.text
    unchanged(s)

def test_wrong_approval_and_cross_org_activation_are_denied(ready):
    s=ready;approved=approve(s,confirm(s));assert approved.status_code==201
    assert activate(s,'a'*36).status_code==409
    assert s['b'].post(s['root']+'/activate',headers=s['bh'],json={'fingerprint':s['body']['fingerprint'],'approval_id':approved.json()['id']}).status_code in (403,404)
    unchanged(s)

def test_confirmation_actor_cannot_be_approver_after_role_change(ready):
    s=ready;identifier=confirm(s)
    with s['engine'].begin() as connection:connection.execute(text("UPDATE twinpay.memberships SET role='approver' WHERE user_id=:id"),{'id':s['ids']['representative@example.com']})
    client,headers=real_login(s,'representative@example.com',step=1)
    assert client.post(s['root']+'/decision',headers=headers,json={'fingerprint':s['body']['fingerprint'],'decision':'APPROVE','reason':REASON,'confirmation_id':identifier}).status_code in (403,409)
    unchanged(s)

@pytest.mark.parametrize('confirmation',[0.1],indirect=True)
def test_expiry_during_activation_rolls_back_all_effects(ready,monkeypatch):
    s=ready;approved=approve(s,confirm(s));assert approved.status_code==201,approved.text
    original=__import__('app.validation',fromlist=['mark_revalidation']).mark_revalidation
    def delay(*args):
        result=original(*args);time.sleep(6.1);return result
    monkeypatch.setattr('app.validation.mark_revalidation',delay)
    assert activate(s,approved.json()['id']).status_code==503
    unchanged(s)


@pytest.mark.parametrize('subject',['requester','original_initiator','approver','base'])
def test_activation_rechecks_all_authorities_and_base(ready,subject):
    s=ready;approved=approve(s,confirm(s));assert approved.status_code==201
    with s['engine'].begin() as connection:
        if subject=='base':connection.execute(text('UPDATE twinpay.payment_instructions SET current_version_id=NULL WHERE id=:id'),{'id':s['data']['id']})
        else:
            email={'requester':'requester@demo','original_initiator':'buyer-op@demo','approver':'safe-approver@example.com'}[subject]
            connection.execute(text('UPDATE twinpay.memberships SET active=false WHERE user_id=(SELECT id FROM twinpay.users WHERE email=:email)'),{'email':email})
    assert activate(s,approved.json()['id']).status_code in (401,403,409)
    with Session(s['engine']) as db:assert db.scalar(select(func.count()).select_from(InstructionActivation))==0

def test_revoked_platform_grant_blocks_callback_activation(ready):
    from app.platform_admin import change_authority
    s=ready;identifier=grant(s);verification=callback(s,identifier);assert verification.status_code==201
    approved=approve(s,fallback_grant_id=identifier,verification_id=verification.json()['id']);assert approved.status_code==201
    with Session(s['engine']) as db:change_authority(db,s['ids']['platform@example.com'],False,'Synthetic controlled revocation')
    assert activate(s,approved.json()['id']).status_code==409
    unchanged(s)

@pytest.mark.parametrize('isolated',['0013_company_confirmation'],indirect=True)
def test_migration_retains_manual_history_without_grandfathering(isolated):
    from alembic import command
    from alembic.config import Config
    from pathlib import Path
    from app.models import ChangeRequest,uid
    from app.instruction_payload import BankDetails,encrypt_details,SCHEMA
    from test_registry_postgres import DETAILS
    from app.reviews import contact_snapshot
    engine,secret,(owner,_)=isolated
    details=BankDetails.model_validate(DETAILS);iid,vid,cid,verification,approval=[uid() for _ in range(5)]
    with Session(engine) as db:
        requester=db.scalar(select(User).where(User.email=='requester@demo'))
        reviewer=db.scalar(select(User).where(User.email=='reviewer@demo'))
        instruction=PaymentInstruction(id=iid,owner_id=owner,label='Historical pending case',currency='USD',latest_version_number=1)
        db.add(instruction);db.flush()
        db.add(InstructionVersion(id=vid,instruction_id=iid,number=1,workflow='LEGACY_EXISTING',encrypted_payload=encrypt_details(details,iid,vid),fingerprint=details.fingerprint(),canonical_schema=SCHEMA,status='PROPOSED',proposed_by=requester.id,membership_revision=1,user_revision=1));db.flush()
        db.add(ChangeRequest(id=cid,instruction_id=iid,version_id=vid,status='PROPOSED',trusted_contact_snapshot=contact_snapshot(db,owner)));db.flush()
        db.execute(text("INSERT INTO twinpay.verification_records(id,change_request_id,verifier_id,membership_revision,user_revision,fingerprint,method,outcome,evidence_reference,created_at) VALUES(:id,:change,:actor,1,1,:fingerprint,'ESTABLISHED_CONTACT_CALLBACK','PASS','Historical manual record',now())"),{'id':verification,'change':cid,'actor':reviewer.id,'fingerprint':details.fingerprint()})
        db.execute(text("INSERT INTO twinpay.approvals(id,change_request_id,verification_id,approver_id,membership_revision,user_revision,fingerprint,decision,reason,created_at) VALUES(:id,:change,:verification,:actor,1,1,:fingerprint,'APPROVE','Historical evidence retained',now())"),{'id':approval,'change':cid,'verification':verification,'actor':reviewer.id,'fingerprint':details.fingerprint()})
        db.execute(text("UPDATE twinpay.change_requests SET status='APPROVED',verification_id=:verification,approval_id=:approval WHERE id=:id"),{'id':cid,'verification':verification,'approval':approval});db.commit()
    command.upgrade(Config(str(Path(__file__).resolve().parents[1]/'alembic.ini')),'head')
    with Session(engine) as db:
        old=db.get(Approval,approval);assert old.confirmation_id is None and old.fallback_grant_id is None
        assert db.get(InstructionVersion,vid).workflow=='LEGACY_EXISTING'
        assert db.scalar(select(func.count()).select_from(CompanyConfirmationEvidence))==0
        assert db.scalar(select(func.count()).select_from(InstructionActivation))==0
    with pytest.raises(DBAPIError),engine.begin() as connection:connection.execute(text("UPDATE twinpay.instruction_versions SET status='ACTIVE' WHERE id=:id"),{'id':vid})


@pytest.mark.parametrize('competing',['revocation','suspension'])
def test_activation_race_with_owner_safety_actions(ready,competing):
    s=ready;approved=approve(s,confirm(s));assert approved.status_code==201
    def safety():
        if competing=='revocation':return s['reviewer'].post('/api/v1/representative/revoke',headers=s['rh'],json={'expected_revision':1,'reason':REASON})
        return s['reviewer'].post('/api/v1/instructions/'+s['data']['id']+'/suspend',headers=s['rh'],json={'expected_version_id':s['body']['base_version_id'],'reason':REASON})
    with ThreadPoolExecutor(2) as pool:
        a=pool.submit(lambda:activate(s,approved.json()['id']));b=pool.submit(safety)
        activated,protected=a.result(),b.result()
    assert activated.status_code in (200,409),activated.text
    assert protected.status_code in (200,409),protected.text
    with Session(s['engine']) as db:
        current=db.get(PaymentInstruction,s['data']['id']).current_version_id
        assert current==(s['body']['version_id'] if activated.status_code==200 else s['body']['base_version_id'])
        if competing=='suspension' and protected.status_code==200:
            assert activated.status_code==409 and db.get(InstructionVersion,current).status=='SUSPENDED'


def test_callback_activation_serializes_platform_revocation(ready):
    from app.platform_admin import change_authority
    s=ready;identifier=grant(s);verification=callback(s,identifier);assert verification.status_code==201
    approved=approve(s,fallback_grant_id=identifier,verification_id=verification.json()['id']);assert approved.status_code==201
    def revoke():
        with Session(s['engine']) as db:change_authority(db,s['ids']['platform@example.com'],False,'Synthetic concurrent platform revocation')
    with ThreadPoolExecutor(2) as pool:
        a=pool.submit(lambda:activate(s,approved.json()['id']));b=pool.submit(revoke)
        response=a.result();b.result()
    assert response.status_code in (200,409),response.text
    with Session(s['engine']) as db:assert db.scalar(select(func.count()).select_from(InstructionActivation))==(1 if response.status_code==200 else 0)
