"""Upgrade 3: isolated PostgreSQL authorization, immutable history and races."""
import base64
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,text,func
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError
from app.main import app
from app.auth import COOKIE
from app.models import (User,Membership,Organization,SessionRecord,PlatformAuthority,OrganizationApplication as Application,
                        OrganizationInvitation as Invitation,GovernanceEvent,now)
from app.security import password_hash,cipher,digest,totp
from app.platform_admin import change_authority

ORIGIN={'Origin':'http://localhost:5173'}
PASSWORD='temporary governance password'
REASON='Independent application evidence checked'

@pytest.fixture
def governance(isolated):
    engine,_,(exporter,buyer)=isolated
    secret=base64.b32encode(secrets.token_bytes(20)).decode()
    hashed=password_hash(PASSWORD)
    ids={}
    with Session(engine) as db:
        for label,org,role in [('applicant',None,None),('reviewer',exporter,'reviewer'),('buyer-reviewer',buyer,'reviewer'),
                               ('platform',None,None),('platform-two',None,None),('member',exporter,'verifier'),('other',None,None)]:
            user=User(email=label+'@example.com',password_hash=hashed,totp_encrypted=cipher().encrypt(secret.encode()).decode(),email_verified_at=now())
            db.add(user);db.flush();ids[label]=user.id
            if org: db.add(Membership(user_id=user.id,organization_id=org,role=role,access_approved=True))
        db.commit()
        for label in ('platform','platform-two'): change_authority(db,ids[label],True,'Controlled test authority provisioning')
    return engine,ids,exporter,buyer,secret


def login(state,label='applicant',fresh=True):
    engine,ids,*_=state
    client=TestClient(app)
    response=client.post('/api/v1/auth/login',headers=ORIGIN,json={'email':label+'@example.com','password':PASSWORD})
    assert response.status_code==200
    headers={**ORIGIN,'X-CSRF-Token':response.json()['csrf_token']}
    if fresh:
        with Session(engine) as db:
            db.get(SessionRecord,digest(client.cookies.get(COOKIE))).step_up_at=now();db.commit()
    return client,headers


def create(client,headers,name='New applicant organization'):
    return client.post('/api/v1/account/applications/create-organization',headers=headers,json={'name':name,'kind':'exporter','justification':REASON})


def invite(client,headers,email='applicant@example.com'):
    response=client.post('/api/v1/governance/invitations',headers=headers,json={'email':email})
    assert response.status_code==201
    return response.json()


def join(client,headers,token,role='operator'):
    return client.post('/api/v1/account/applications/join',headers=headers,json={'invitation':token,'requested_role':role,'justification':REASON})


def decide(client,headers,application_id,*,platform=False,decision='APPROVE',role='operator'):
    body={'decision':decision,'reason':REASON}
    if not platform and decision=='APPROVE': body['assigned_role']=role
    return client.post('/api/v1/'+('platform' if platform else 'governance')+'/applications/'+application_id+'/decide',headers=headers,json=body)


def member(state,label='member'):
    with Session(state[0]) as db:
        row=db.scalar(select(Membership).where(Membership.user_id==state[1][label]))
        return row.id,row.auth_revision


def assign(client,headers,member_id,revision,role='verifier',active=True):
    return client.post('/api/v1/governance/memberships/'+member_id+'/assign',headers=headers,
                       json={'expected_revision':revision,'role':role,'active':active,'reason':REASON})


def test_new_organization_and_initial_reviewer_need_independent_platform_approval(governance):
    client,headers=login(governance)
    row=create(client,headers)
    assert row.status_code==201 and row.json()['status']=='PENDING'
    assert client.get('/api/v1/instructions').status_code==403
    platform,ph=login(governance,'platform')
    assert platform.get('/api/v1/auth/me').json()['platform_authority']
    assert platform.get('/api/v1/instructions').status_code==403
    result=decide(platform,ph,row.json()['id'],platform=True)
    assert result.status_code==200 and result.json()['assigned_role']=='reviewer'
    assert client.get('/api/v1/auth/me').status_code==401
    client,headers=login(governance,fresh=False)
    identity=client.get('/api/v1/auth/me').json()
    assert identity['role']=='reviewer' and identity['account_status']=='organization_access'
    assert not identity['step_up_valid']
    result=client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(governance[4],int(time.time()//30))})
    assert result.status_code==200 and result.json()['identity']['account_status']=='organization_access'
    assert client.get('/api/v1/instructions').status_code==200


@pytest.mark.parametrize('missing',['email','mfa','fresh','csrf'])
def test_application_prerequisites_are_backend_enforced(governance,missing):
    client,headers=login(governance,fresh=missing!='fresh')
    if missing in ('email','mfa'):
        with Session(governance[0]) as db:
            user=db.get(User,governance[1]['applicant'])
            if missing=='email': user.email_verified_at=None
            else: user.totp_encrypted=''
            db.commit()
    if missing=='csrf': headers=ORIGIN
    assert create(client,headers).status_code in (401,403)
    with Session(governance[0]) as db: assert db.scalar(select(func.count()).select_from(Application))==0


def test_invitation_is_email_bound_hashed_single_use_and_not_an_access_grant(governance):
    reviewer,rh=login(governance,'reviewer')
    issued=invite(reviewer,rh,' Applicant@Example.COM ')
    with Session(governance[0]) as db:
        stored=db.get(Invitation,issued['id']);assert stored.token_hash==digest(issued['invitation'])
        assert issued['invitation'] not in stored.token_hash
    ordinary=reviewer.get('/api/v1/governance/invitations')
    assert issued['invitation'] not in ordinary.text and 'token_hash' not in ordinary.text
    other,oh=login(governance,'other')
    assert join(other,oh,issued['invitation']).status_code==404
    applicant,ah=login(governance)
    result=join(applicant,ah,issued['invitation'],role='reviewer')
    assert result.status_code==201 and result.json()['status']=='PENDING'
    assert applicant.get('/api/v1/instructions').status_code==403
    assert join(applicant,ah,issued['invitation']).status_code==404
    approved=decide(reviewer,rh,result.json()['id'],role='operator')
    assert approved.status_code==200 and approved.json()['assigned_role']=='operator'
    assert applicant.get('/api/v1/auth/me').status_code==401
    applicant,_=login(governance)
    assert applicant.get('/api/v1/auth/me').json()['role']=='operator'
    assert applicant.get('/api/v1/governance/applications').status_code==403


@pytest.mark.parametrize('invalid',['expired','revoked','issuer_revision','suspended','random'])
def test_invalid_invitations_never_create_memberships(governance,invalid):
    reviewer,rh=login(governance,'reviewer');issued=invite(reviewer,rh)
    token=issued['invitation']
    with Session(governance[0]) as db:
        row=db.get(Invitation,issued['id'])
        if invalid=='expired': row.expires_at=now()-timedelta(seconds=1)
        if invalid=='revoked': row.revoked=True
        if invalid=='issuer_revision': db.get(User,governance[1]['reviewer']).auth_revision+=1
        if invalid=='suspended': db.get(Organization,governance[2]).eligible=False
        db.commit()
    if invalid=='random': token=secrets.token_urlsafe(32)
    applicant,ah=login(governance)
    assert join(applicant,ah,token).status_code==404
    with Session(governance[0]) as db: assert db.scalar(select(Membership).where(Membership.user_id==governance[1]['applicant'])) is None


def test_cross_organization_decisions_and_role_boundaries(governance):
    reviewer,rh=login(governance,'reviewer');buyer,bh=login(governance,'buyer-reviewer')
    applicant,ah=login(governance);issued=invite(reviewer,rh)
    row=join(applicant,ah,issued['invitation']).json()
    assert decide(buyer,bh,row['id']).status_code==404
    platform,ph=login(governance,'platform')
    assert decide(platform,ph,row['id'],platform=True).status_code==404
    assert decide(applicant,ah,row['id']).status_code==403
    own_id,own_revision=member(governance,'reviewer')
    assert assign(reviewer,rh,own_id,own_revision,role='approver').status_code==403
    target_id,revision=member(governance)
    assert assign(buyer,bh,target_id,revision,role='operator').status_code==404
    issued_buyer=invite(buyer,bh,'other@example.com');other,oh=login(governance,'other')
    assert join(other,oh,issued_buyer['invitation'],role='approver').status_code==422
    allowed=join(other,oh,issued_buyer['invitation'],role='operator')
    assert allowed.status_code==201
    assert decide(buyer,bh,allowed.json()['id'],role='approver').status_code==422


def test_no_public_directory_or_public_platform_role_assignment(governance):
    applicant,ah=login(governance)
    assert applicant.get('/api/v1/platform/organizations').status_code==403
    assert applicant.get('/api/v1/organizations').status_code==404
    assert applicant.get('/api/v1/organizations/'+governance[2]).status_code==403
    assert applicant.get('/api/v1/platform/applications').status_code==403
    assert applicant.post('/api/v1/platform/authorities',headers=ah,json={'role':'platform'}).status_code==404
    body={'name':'Injected org','kind':'exporter','justification':REASON}
    for key in ('role','eligible','review_status','platform_authority','user_id'):
        assert applicant.post('/api/v1/account/applications/create-organization',headers=ah,json={**body,key:'injected'}).status_code==422


def test_rejection_is_final_but_new_application_is_allowed(governance):
    applicant,ah=login(governance);row=create(applicant,ah).json()
    platform,ph=login(governance,'platform')
    rejected=decide(platform,ph,row['id'],platform=True,decision='REJECT')
    assert rejected.status_code==200 and rejected.json()['status']=='REJECTED'
    assert decide(platform,ph,row['id'],platform=True).status_code==409
    assert create(applicant,ah,name='Revised evidence organization').status_code==201
    with Session(governance[0]) as db:
        assert db.scalar(select(Membership).where(Membership.user_id==governance[1]['applicant'])) is None


def test_platform_cannot_approve_its_own_application_or_choose_payment_role(governance):
    with Session(governance[0]) as db:
        row=Application(user_id=governance[1]['platform'],kind='CREATE',name='Own organization',organization_kind='exporter',requested_role='reviewer',justification=REASON)
        db.add(row);db.commit();row_id=row.id
    platform,ph=login(governance,'platform')
    assert decide(platform,ph,row_id,platform=True).status_code==403
    assert create(platform,ph).status_code==403
    assert platform.post('/api/v1/platform/applications/'+row_id+'/decide',headers=ph,json={'decision':'APPROVE','reason':REASON,'assigned_role':'approver'}).status_code==422
    reviewer,rh=login(governance,'reviewer')
    assert decide(reviewer,rh,row_id,platform=True).status_code==403


def test_concurrent_applications_have_one_pending_record(governance):
    client,headers=login(governance);cookie=client.cookies.get(COOKIE)
    def submit(index):
        concurrent=TestClient(app);concurrent.cookies.set(COOKIE,cookie)
        return create(concurrent,headers,name='Organization '+str(index)).status_code
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(submit,range(2)))
    assert sorted(results)==[201,409]
    with Session(governance[0]) as db: assert db.scalar(select(func.count()).select_from(Application))==1


def test_concurrent_platform_decisions_are_atomic_and_single_use(governance):
    applicant,ah=login(governance);row=create(applicant,ah).json()
    first,fh=login(governance,'platform');second,sh=login(governance,'platform-two')
    def submit(args):
        client,headers,decision=args
        return decide(client,headers,row['id'],platform=True,decision=decision).status_code
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(submit,[(first,fh,'APPROVE'),(second,sh,'REJECT')]))
    assert sorted(results)==[200,409]
    with Session(governance[0]) as db:
        final=db.get(Application,row['id'])
        membership=db.scalar(select(Membership).where(Membership.user_id==governance[1]['applicant']))
        assert bool(membership)==(final.status=='APPROVED')
        assert len(db.scalars(select(GovernanceEvent).where(GovernanceEvent.object_ref==row['id'],GovernanceEvent.event.in_(['APPLICATION_APPROVED','APPLICATION_REJECTED']))).all())==1


def test_conflicting_role_assignments_require_current_revision(governance):
    reviewer,rh=login(governance,'reviewer');mid,revision=member(governance)
    target,th=login(governance,'member');cookie=reviewer.cookies.get(COOKIE)
    def submit(role):
        concurrent=TestClient(app);concurrent.cookies.set(COOKIE,cookie)
        return assign(concurrent,rh,mid,revision,role=role).status_code
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(submit,['approver','operator']))
    assert sorted(results)==[200,409]
    assert target.get('/api/v1/auth/me').status_code==401
    with Session(governance[0]) as db:
        assert db.get(Membership,mid).auth_revision>revision
        assert db.get(User,governance[1]['member']).auth_revision>1


def test_suspension_and_restore_revoke_sessions_and_old_evidence(governance):
    reviewer,rh=login(governance,'reviewer');issued=invite(reviewer,rh)
    platform,ph=login(governance,'platform')
    with Session(governance[0]) as db:
        org_revision=db.get(Organization,governance[2]).auth_revision
        old_member=db.scalar(select(Membership).where(Membership.user_id==governance[1]['member']))
        old_revision=old_member.auth_revision
    path='/api/v1/platform/organizations/'+governance[2]+'/status'
    suspend=platform.post(path,headers=ph,json={'expected_revision':org_revision,'eligible':False,'reason':REASON})
    assert suspend.status_code==200
    assert reviewer.get('/api/v1/auth/me').status_code==401
    reviewer,_=login(governance,'reviewer')
    assert reviewer.get('/api/v1/auth/me').json()['account_status']=='organization_suspended'
    assert reviewer.get('/api/v1/instructions').status_code==403
    restore=platform.post(path,headers=ph,json={'expected_revision':suspend.json()['auth_revision'],'eligible':True,'reason':REASON})
    assert restore.status_code==200
    assert reviewer.get('/api/v1/auth/me').status_code==401
    with Session(governance[0]) as db:
        assert db.scalar(select(Membership).where(Membership.user_id==governance[1]['member'])).auth_revision>=old_revision+2
        assert db.get(Organization,governance[2]).review_status=='SIMULATED_ORGANIZATION_REVIEW'
    applicant,ah=login(governance)
    assert join(applicant,ah,issued['invitation']).status_code==404


def test_governance_audit_and_application_decisions_are_immutable_and_scoped(governance):
    reviewer,rh=login(governance,'reviewer');issued=invite(reviewer,rh)
    applicant,ah=login(governance);row=join(applicant,ah,issued['invitation']).json()
    assert decide(reviewer,rh,row['id']).status_code==200
    reviewer_history=reviewer.get('/api/v1/governance/audit').json()
    buyer,bh=login(governance,'buyer-reviewer')
    assert buyer.get('/api/v1/governance/audit').json()==[]
    assert all(item['organization_id']==governance[2] for item in reviewer_history)
    grant=next(item for item in reviewer_history if item['event']=='AUTHORITY_CHANGED')
    assert grant['details']['current']['role']=='operator'
    assert grant['details']['current']['membership_revision']>0
    assert all('secret' not in item['details'] and 'password_hash' not in item['details'] for item in reviewer_history)
    applicant,_=login(governance)
    assert any(item['event']=='APPLICATION_APPROVED' for item in applicant.get('/api/v1/account/governance-audit').json())
    other,_=login(governance,'other')
    assert other.get('/api/v1/account/governance-audit').json()==[]
    assert len(reviewer.get('/api/v1/governance/audit?limit=1').json())==1
    assert reviewer.get('/api/v1/governance/audit?offset=-1').status_code==422
    with Session(governance[0]) as db:
        for sql in ["UPDATE twinpay.governance_events SET reason='tampered'",'DELETE FROM twinpay.governance_events',
                    "UPDATE twinpay.organization_applications SET status='REJECTED' WHERE id=:id",'DELETE FROM twinpay.organization_applications WHERE id=:id']:
            with pytest.raises(DBAPIError): db.execute(text(sql),{'id':row['id']});db.commit()
            db.rollback()


def test_platform_provisioning_revocation_and_company_separation(governance):
    other,oh=login(governance,'other')
    with Session(governance[0]) as db: change_authority(db,governance[1]['other'],True,'Controlled administrator review')
    assert other.get('/api/v1/auth/me').status_code==401
    other,oh=login(governance,'other')
    assert other.get('/api/v1/auth/me').json()['platform_authority']
    assert other.get('/api/v1/instructions').status_code==403
    with Session(governance[0]) as db:
        with pytest.raises(ValueError): change_authority(db,governance[1]['reviewer'],True,REASON)
        db.rollback()
        change_authority(db,governance[1]['other'],False,'Administrator authority revoked')
    assert other.get('/api/v1/auth/me').status_code==401
    other,_=login(governance,'other')
    assert other.get('/api/v1/platform/applications').status_code==403


def test_fresh_mfa_is_required_for_reviewer_and_platform_decisions(governance):
    reviewer,rh=login(governance,'reviewer',fresh=False)
    assert reviewer.post('/api/v1/governance/invitations',headers=rh,json={'email':'applicant@example.com'}).status_code==403
    applicant,ah=login(governance);row=create(applicant,ah).json()
    platform,ph=login(governance,'platform',fresh=False)
    assert decide(platform,ph,row['id'],platform=True).status_code==403
    reviewer,rh=login(governance,'reviewer')
    issued=invite(reviewer,rh)
    other,oh=login(governance,'other');joined=join(other,oh,issued['invitation'])
    assert joined.status_code==404  # Same domain is not the invited identity.


def test_role_restore_does_not_revive_persisted_review_evidence(isolated):
    from test_reviews_postgres import reviewers,verify,approve,activation
    from test_registry_postgres import signed_client
    engine,secret,data,r,rh,v,vh,a,ah=reviewers(isolated)
    verification=verify(v,vh,data);approval=approve(a,ah,data,verification['id'])
    reviewer,headers=signed_client(secret,email='reviewer@demo')
    with Session(engine) as db:
        verifier_id=db.scalar(select(User.id).where(User.email=='verifier@demo'))
        membership=db.scalar(select(Membership).where(Membership.user_id==verifier_id));mid=membership.id;revision=membership.auth_revision
    revoked=assign(reviewer,headers,mid,revision,role='verifier',active=False)
    assert revoked.status_code==200
    restored=assign(reviewer,headers,mid,revoked.json()['auth_revision'],role='verifier',active=True)
    assert restored.status_code==200
    root='/api/v1/changes/'+data['proposal']['change_request_id']
    assert a.post(root+'/activate',headers=ah,json=activation(data,approval['id'])).status_code==409
    assert v.get('/api/v1/auth/me').status_code==401
    assert r.get('/api/v1/instructions/'+data['id']).json()['versions'][0]['review']['verification']['authorized'] is False


def test_reviewer_revocation_race_rechecks_approval_authority(governance):
    reviewer,rh=login(governance,'reviewer');mid,revision=member(governance)
    promoted=assign(reviewer,rh,mid,revision,role='reviewer')
    assert promoted.status_code==200
    second,sh=login(governance,'member')
    issued=invite(reviewer,rh);applicant,ah=login(governance)
    row=join(applicant,ah,issued['invitation']).json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        revoked=pool.submit(assign,reviewer,rh,mid,promoted.json()['auth_revision'],'reviewer',False)
        approved=pool.submit(decide,second,sh,row['id'])
        assert revoked.result().status_code==200
        approval_status=approved.result().status_code
    assert approval_status in (200,401)
    assert decide(second,sh,row['id']).status_code==401
    with Session(governance[0]) as db:
        final=db.get(Application,row['id'])
        assert (final.status=='APPROVED')==(approval_status==200)


def test_suspension_race_never_leaves_access_in_a_suspended_organization(governance):
    reviewer,rh=login(governance,'reviewer');issued=invite(reviewer,rh)
    applicant,ah=login(governance);row=join(applicant,ah,issued['invitation']).json()
    platform,ph=login(governance,'platform')
    with Session(governance[0]) as db: revision=db.get(Organization,governance[2]).auth_revision
    with ThreadPoolExecutor(max_workers=2) as pool:
        approval=pool.submit(decide,reviewer,rh,row['id'])
        suspension=pool.submit(platform.post,'/api/v1/platform/organizations/'+governance[2]+'/status',headers=ph,
                               json={'expected_revision':revision,'eligible':False,'reason':REASON})
        assert suspension.result().status_code==200
        assert approval.result().status_code in (200,401)
    applicant,_=login(governance)
    assert applicant.get('/api/v1/instructions').status_code==403
    assert applicant.get('/api/v1/auth/me').json()['account_status'] in ('organization_suspended','pending_account')


def test_one_membership_and_revoked_account_status_are_explicit(governance):
    reviewer,rh=login(governance,'reviewer');target,th=login(governance,'member')
    assert create(target,th).status_code==409
    issued=invite(reviewer,rh,'member@example.com')
    assert join(target,th,issued['invitation']).status_code==409
    mid,revision=member(governance)
    revoked=assign(reviewer,rh,mid,revision,active=False)
    assert revoked.status_code==200
    target,th=login(governance,'member')
    assert target.get('/api/v1/auth/me').json()['account_status']=='membership_revoked'
    assert target.get('/api/v1/instructions').status_code==403
    assert create(target,th).status_code==409
    restored=assign(reviewer,rh,mid,revoked.json()['auth_revision'],active=True)
    assert restored.status_code==200 and target.get('/api/v1/auth/me').status_code==401
    history=reviewer.get('/api/v1/governance/audit').json()
    changes=[item for item in history if item['event']=='AUTHORITY_CHANGED']
    assert changes[0]['details']['previous']['active'] is False
    assert changes[0]['details']['current']['active'] is True
    assert changes[0]['details']['current']['membership_revision']>changes[0]['details']['previous']['membership_revision']


@pytest.mark.parametrize('isolated',['0010_mfa_enrollment'],indirect=True)
def test_governance_migration_preserves_demo_evidence_and_restricts_platform_grants(isolated):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    engine,_,_=isolated
    with engine.begin() as connection:
        before=connection.execute(text('SELECT user_id,role,auth_revision FROM twinpay.memberships ORDER BY user_id')).all()
        assert not connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime'"))
        connection.execute(text('CREATE ROLE twinpay_runtime NOLOGIN'))
    try:
        command.upgrade(Config(str(Path(__file__).resolve().parents[1]/'alembic.ini')),'head')
        with engine.begin() as connection:
            assert connection.execute(text('SELECT user_id,role,auth_revision FROM twinpay.memberships ORDER BY user_id')).all()==before
            assert connection.scalar(text('SELECT bool_and(access_approved) FROM twinpay.memberships'))
            assert connection.scalar(text("SELECT has_table_privilege('twinpay_runtime','twinpay.platform_authorities','SELECT')"))
            for privilege in ('INSERT','UPDATE','DELETE','TRUNCATE'):
                assert not connection.scalar(text("SELECT has_table_privilege('twinpay_runtime','twinpay.platform_authorities',:privilege)"),{'privilege':privilege})
            for privilege in ('UPDATE','DELETE','TRUNCATE'):
                assert not connection.scalar(text("SELECT has_table_privilege('twinpay_runtime','twinpay.governance_events',:privilege)"),{'privilege':privilege})
            assert not connection.scalar(text("SELECT has_column_privilege('twinpay_runtime','twinpay.organization_applications','user_id','UPDATE')"))
            assert connection.scalar(text("SELECT has_column_privilege('twinpay_runtime','twinpay.organization_applications','status','UPDATE')"))
    finally:
        with engine.begin() as connection:
            connection.execute(text('DROP OWNED BY twinpay_runtime'))
            connection.execute(text('DROP ROLE twinpay_runtime'))
