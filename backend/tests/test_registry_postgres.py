"""API and trigger acceptance tests using real migrated PostgreSQL."""
import base64
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError
from app.main import app
from app.models import PaymentInstruction,InstructionVersion,InstructionAccessGrant,Relationship,User,Membership,Organization,AuditEvent
from app.security import cipher,password_hash,totp
from app.auth import lock_actor
from app.instructions import append_version
from app.instruction_payload import BankDetails

DETAILS={'beneficiary_name':'Demo Exporter','bank_name':'Demo Bank','account_number':'DEMO-4821','swift_bic':'DEMOBDDHXXX','country':'BD','currency':'USD'}
ORIGIN={'Origin':'http://localhost:5173'}

def signed_client(secret,email='requester@demo',verify=True):
    client=TestClient(app)
    response=client.post('/api/v1/auth/login',headers=ORIGIN,json={'email':email,'password':'test password'})
    assert response.status_code==200
    headers={**ORIGIN,'X-CSRF-Token':response.json()['csrf_token']}
    if verify:
        result=client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(secret,int(time.time()//30))})
        assert result.status_code==200
    return client,headers

def create(client,headers):
    response=client.post('/api/v1/instructions',headers=headers,json={'label':'USD receipts','details':DETAILS})
    assert response.status_code==201,response.text
    return response.json()

def activate_for_test(engine,instruction_id,version_id):
    # Test-only owner SQL. Module 2 exposes NO activation action or runtime UPDATE grant.
    with engine.begin() as c:
        c.execute(text("UPDATE twinpay.instruction_versions SET status='ACTIVE' WHERE id=:id"),{'id':version_id})
        c.execute(text('UPDATE twinpay.payment_instructions SET current_version_id=:version WHERE id=:id'),{'version':version_id,'id':instruction_id})

def test_initial_proposal_requires_mfa_and_cannot_activate(isolated):
    engine,secret,(owner,other)=isolated
    client,headers=signed_client(secret,verify=False)
    assert client.post('/api/v1/instructions',headers=headers,json={'label':'USD','details':DETAILS}).status_code==403
    assert client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(secret,int(time.time()//30))}).status_code==200
    data=create(client,headers)
    assert data['current_version'] is None
    assert data['proposal']['status']=='PROPOSED'
    assert data['proposal']['number']==1
    assert client.get('/api/v1/instructions/'+data['id']).json()['versions'][0]['details']==DETAILS
    assert client.post('/api/v1/instructions',headers=headers,json={'label':'Duplicate','details':DETAILS}).status_code==409
    assert client.post('/api/v1/instructions',headers=headers,json={'label':'Override','details':DETAILS,'owner_id':other,'status':'ACTIVE'}).status_code==422
    assert client.post('/api/v1/changes/'+data['proposal']['change_request_id']+'/activate',headers=headers,json={'fingerprint':data['proposal']['fingerprint'],'approval_id':'00000000-0000-0000-0000-000000000000'}).status_code==403
    assert client.patch('/api/v1/instructions/'+data['id'],json={'label':'mutated'}).status_code==405
    with Session(engine) as db:
        stored=db.get(InstructionVersion,data['proposal']['id'])
        assert DETAILS['account_number'] not in stored.encrypted_payload
        assert db.scalar(select(AuditEvent.id).where(AuditEvent.event=='INSTRUCTION_PROPOSED'))
    reviewer,rheaders=signed_client(secret,email='reviewer@demo',verify=False)
    assert reviewer.post('/api/v1/instructions',headers=rheaders,json={'label':'GBP','details':{**DETAILS,'currency':'GBP'}}).status_code==403

def test_registry_database_payloads_and_deletion_are_immutable(isolated):
    engine,secret,ids=isolated
    client,headers=signed_client(secret)
    data=create(client,headers)
    for statement in ["UPDATE twinpay.instruction_versions SET fingerprint=repeat('0',64)","UPDATE twinpay.instruction_versions SET encrypted_payload='replacement'","DELETE FROM twinpay.instruction_versions","UPDATE twinpay.change_requests SET version_id='other'","UPDATE twinpay.payment_instructions SET currency='GBP'"]:
        with pytest.raises(DBAPIError):
            with engine.begin() as c:c.execute(text(statement))

def test_scoped_sharing_never_exposes_proposals(isolated):
    engine,secret,(owner,buyer)=isolated
    client,headers=signed_client(secret)
    data=create(client,headers)
    with Session(engine) as db:
        user=User(demo_compat=True,email='buyer@demo',password_hash=password_hash('test password'),totp_encrypted=cipher().encrypt(secret.encode()).decode())
        db.add(user);db.flush();db.add(Membership(user_id=user.id,organization_id=buyer,role='operator'))
        relationship=Relationship(exporter_id=owner,buyer_id=buyer);db.add(relationship);db.flush()
        db.add(InstructionAccessGrant(instruction_id=data['id'],grantee_id=buyer,relationship_id=relationship.id));db.commit()
        relationship_id=relationship.id
    buyer_client,_=signed_client(secret,email='buyer@demo',verify=False)
    assert buyer_client.get('/api/v1/instructions').json()==[]
    assert buyer_client.get('/api/v1/instructions/'+data['id']).status_code==404
    activate_for_test(engine,data['id'],data['proposal']['id'])
    assert len(buyer_client.get('/api/v1/instructions').json())==1
    change=client.post('/api/v1/instructions/'+data['id']+'/changes',headers=headers,json={'expected_current_version_id':data['proposal']['id'],'expected_latest_version_number':1,'details':{**DETAILS,'account_number':'DEMO-9037'}})
    assert change.status_code==201
    assert [v['number'] for v in buyer_client.get('/api/v1/instructions/'+data['id']).json()['versions']]==[1]
    assert buyer_client.get('/api/v1/instructions/'+data['id']+'/versions/'+change.json()['id']).status_code==404
    assert buyer_client.get('/api/v1/instructions/'+data['id']+'/compare?to_version_id='+change.json()['id']).status_code==404
    assert buyer_client.get('/api/v1/changes/'+change.json()['change_request_id']).status_code==404
    with engine.begin() as c:c.execute(text('UPDATE twinpay.relationships SET active=false WHERE id=:id'),{'id':relationship_id})
    assert buyer_client.get('/api/v1/instructions/'+data['id']).status_code==404

def test_concurrent_proposals_have_one_winner_and_stale_request_is_rejected(isolated):
    engine,secret,ids=isolated
    client,headers=signed_client(secret)
    data=create(client,headers)
    activate_for_test(engine,data['id'],data['proposal']['id'])
    token=client.cookies.get('twinpay_session')
    barrier=Barrier(2)
    body={'expected_current_version_id':data['proposal']['id'],'expected_latest_version_number':1,'details':{**DETAILS,'account_number':'DEMO-9037'}}
    def send():
        other=TestClient(app);other.cookies.set('twinpay_session',token,path='/api/v1')
        barrier.wait(timeout=10)
        return other.post('/api/v1/instructions/'+data['id']+'/changes',headers=headers,json=body).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(send) for _ in range(2)]
        assert sorted(f.result(timeout=20) for f in futures)==[201,409]
    detail=client.get('/api/v1/instructions/'+data['id']).json()
    assert [v['number'] for v in detail['versions']]==[1,2]
    assert detail['current_version']['id']==data['proposal']['id']
    proposed=detail['versions'][1]
    changes=client.get('/api/v1/instructions/'+data['id']+'/compare?to_version_id='+proposed['id']).json()['changes']
    assert changes==[{'field':'account_number','before':'DEMO-4821','after':'DEMO-9037'}]
