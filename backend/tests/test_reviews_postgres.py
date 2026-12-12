"""Review workflow acceptance tests. Requires isolated PostgreSQL, not demo data."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import time
import pytest
from sqlalchemy import text,select
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError
from fastapi.testclient import TestClient
from app.main import app
from app.models import User,Membership,InstructionVersion,PaymentInstruction,VerificationRecord,Approval,NotificationOutbox
from app.security import password_hash,cipher,totp
from test_registry_postgres import signed_client,create,DETAILS,ORIGIN


def reviewers(isolated):
    engine,secret,(owner,buyer)=isolated
    with Session(engine) as db:
        for email,role,org in [('verifier@demo','verifier',owner),('approver@demo','approver',owner),('buyer-approver@demo','approver',buyer)]:
            user=User(demo_compat=True,email=email,password_hash=password_hash('test password'),totp_encrypted=cipher().encrypt(secret.encode()).decode())
            db.add(user);db.flush();db.add(Membership(user_id=user.id,organization_id=org,role=role))
        db.commit()
    requester,rheaders=signed_client(secret)
    data=create(requester,rheaders)
    verifier,vheaders=signed_client(secret,email='verifier@demo')
    approver,aheaders=signed_client(secret,email='approver@demo')
    return engine,secret,data,requester,rheaders,verifier,vheaders,approver,aheaders


def verify(client,headers,data,outcome='PASS'):
    result=client.post('/api/v1/changes/'+data['proposal']['change_request_id']+'/verify',headers=headers,json={'fingerprint':data['proposal']['fingerprint'],'method':'SIMULATED_INDEPENDENT_REVIEW','outcome':outcome,'evidence_reference':'DEMO-CALL-001'})
    assert result.status_code==201,result.text
    return result.json()


def approve(client,headers,data,verification_id):
    result=client.post('/api/v1/changes/'+data['proposal']['change_request_id']+'/decision',headers=headers,json={'fingerprint':data['proposal']['fingerprint'],'decision':'APPROVE','verification_id':verification_id,'reason':'Independent review checked'})
    assert result.status_code==201,result.text
    return result.json()


def activation(data,approval_id):return {'fingerprint':data['proposal']['fingerprint'],'approval_id':approval_id}


def test_full_initial_workflow_and_immutable_evidence(isolated):
    engine,secret,data,r,rh,v,vh,a,ah=reviewers(isolated)
    root='/api/v1/changes/'+data['proposal']['change_request_id']
    assert r.post(root+'/verify',headers=rh,json={'fingerprint':data['proposal']['fingerprint'],'method':'SIMULATED_INDEPENDENT_REVIEW','outcome':'PASS','evidence_reference':'DEMO-001'}).status_code==403
    assert a.post(root+'/activate',headers=ah,json=activation(data,'00000000-0000-0000-0000-000000000000')).status_code==409
    verification=verify(v,vh,data)
    approval=approve(a,ah,data,verification['id'])
    result=a.post(root+'/activate',headers=ah,json=activation(data,approval['id']))
    assert result.status_code==200,result.text
    detail=r.get('/api/v1/instructions/'+data['id']).json()
    assert detail['current_version']['id']==data['proposal']['id']
    assert detail['versions'][0]['status']=='ACTIVE'
    assert a.post(root+'/activate',headers=ah,json=activation(data,approval['id'])).status_code==409
    with Session(engine) as db:
        events=db.scalars(select(NotificationOutbox).where(NotificationOutbox.object_ref==data['proposal']['change_request_id'])).all()
        assert {e.event_type for e in events}=={'INSTRUCTION_PROPOSED','INSTRUCTION_ACTIVATED'}
        assert all(e.status=='PENDING_INTEGRATION' for e in events)
    for table in ('verification_records','approvals'):
        with pytest.raises(DBAPIError):
            with engine.begin() as c:c.execute(text('DELETE FROM twinpay.'+table))


def test_fingerprint_scope_and_no_passing_verification_are_rejected(isolated):
    engine,secret,data,r,rh,v,vh,a,ah=reviewers(isolated)
    root='/api/v1/changes/'+data['proposal']['change_request_id']
    assert v.post(root+'/verify',headers=vh,json={'fingerprint':'0'*64,'method':'SIMULATED_INDEPENDENT_REVIEW','outcome':'PASS','evidence_reference':'DEMO-001'}).status_code==409
    other,oh=signed_client(secret,email='buyer-approver@demo')
    assert other.post(root+'/decision',headers=oh,json={'fingerprint':data['proposal']['fingerprint'],'decision':'REJECT','reason':'Cross organization attempt'}).status_code==404
    verify(v,vh,data,outcome='FAIL')
    assert a.post(root+'/decision',headers=ah,json={'fingerprint':data['proposal']['fingerprint'],'decision':'APPROVE','reason':'Should be denied'}).status_code==409
    rejection=a.post(root+'/decision',headers=ah,json={'fingerprint':data['proposal']['fingerprint'],'decision':'REJECT','reason':'Independent check failed'})
    assert rejection.status_code==201
    assert r.get('/api/v1/instructions/'+data['id']).json()['current_version'] is None
    replacement=r.post('/api/v1/instructions/'+data['id']+'/changes',headers=rh,json={'expected_current_version_id':None,'expected_latest_version_number':1,'details':{**DETAILS,'account_number':'DEMO-REPLACEMENT'}})
    assert replacement.status_code==201,replacement.text
    assert replacement.json()['number']==2


def test_revoked_verification_cannot_be_restored_or_activated(isolated):
    engine,secret,data,r,rh,v,vh,a,ah=reviewers(isolated)
    verification=verify(v,vh,data)
    approval=approve(a,ah,data,verification['id'])
    with engine.begin() as c:
        uid=c.scalar(text("SELECT id FROM twinpay.users WHERE email='verifier@demo'"))
        c.execute(text('UPDATE twinpay.memberships SET active=false WHERE user_id=:id'),{'id':uid})
        c.execute(text('UPDATE twinpay.memberships SET active=true WHERE user_id=:id'),{'id':uid})
    root='/api/v1/changes/'+data['proposal']['change_request_id']
    assert a.post(root+'/activate',headers=ah,json=activation(data,approval['id'])).status_code==409
    assert v.get('/api/v1/auth/me').status_code==401
    assert r.get('/api/v1/instructions/'+data['id']).json()['versions'][0]['review']['verification']['authorized'] is False


def test_revoked_approval_and_requester_fail_activation(isolated):
    engine,secret,data,r,rh,v,vh,a,ah=reviewers(isolated)
    verification=verify(v,vh,data)
    approval=approve(a,ah,data,verification['id'])
    with engine.begin() as c:
        c.execute(text("UPDATE twinpay.memberships SET active=false WHERE user_id=(SELECT id FROM twinpay.users WHERE email='requester@demo')"))
    root='/api/v1/changes/'+data['proposal']['change_request_id']
    assert a.post(root+'/activate',headers=ah,json=activation(data,approval['id'])).status_code==409
    with engine.begin() as c:
        c.execute(text("UPDATE twinpay.memberships SET active=false WHERE user_id=(SELECT id FROM twinpay.users WHERE email='approver@demo')"))
    assert a.post(root+'/activate',headers=ah,json=activation(data,approval['id'])).status_code==401


def test_owner_activation_does_not_depend_on_buyer_relationship(isolated):
    engine,secret,data,r,rh,v,vh,a,ah=reviewers(isolated)
    verification=verify(v,vh,data);approval=approve(a,ah,data,verification['id'])
    # No buyer relationship exists in this fixture. Owner authority remains independent.
    root='/api/v1/changes/'+data['proposal']['change_request_id']
    assert a.post(root+'/activate',headers=ah,json=activation(data,approval['id'])).status_code==200


def test_concurrent_activation_replays_produce_one_activation(isolated):
    engine,secret,data,r,rh,v,vh,a,ah=reviewers(isolated)
    verification=verify(v,vh,data);approval=approve(a,ah,data,verification['id'])
    token=a.cookies.get('twinpay_session');barrier=Barrier(2)
    def send():
        client=TestClient(app);client.cookies.set('twinpay_session',token,path='/api/v1');barrier.wait(timeout=10)
        return client.post('/api/v1/changes/'+data['proposal']['change_request_id']+'/activate',headers=ah,json=activation(data,approval['id'])).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(send) for _ in range(2)]
        assert sorted(f.result(timeout=20) for f in futures)==[200,409]
    with Session(engine) as db:assert len(db.scalars(select(InstructionVersion).where(InstructionVersion.status=='ACTIVE')).all())==1
