"""Module 4 PostgreSQL acceptance: real migrations, role checks and races."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4
import time
import pytest
from sqlalchemy import select,text
from sqlalchemy.orm import Session
from sqlalchemy.exc import DBAPIError
from fastapi.testclient import TestClient
from app.main import app
from app.models import User,Membership,Relationship,InstructionAccessGrant,Attestation,Organization
from app.security import cipher,password_hash,totp
from test_registry_postgres import signed_client,DETAILS,ORIGIN
from test_reviews_postgres import reviewers,verify,approve,activation

@pytest.fixture
def context(isolated):
    engine,secret,data,r,rh,v,vh,a,ah=reviewers(isolated)
    verification=verify(v,vh,data);approval=approve(a,ah,data,verification['id'])
    result=a.post('/api/v1/changes/'+data['proposal']['change_request_id']+'/activate',headers=ah,json=activation(data,approval['id']))
    assert result.status_code==200,result.text
    owner,buyer=isolated[2]
    with Session(engine) as db:
        outsider=Organization(name='Unrelated buyer',kind='buyer');db.add(outsider);db.flush()
        for email,org in [('exporter-op@demo',owner),('buyer-op@demo',buyer),('outsider-op@demo',outsider.id)]:
            user=User(demo_compat=True,email=email,password_hash=password_hash('test password'),totp_encrypted=cipher().encrypt(secret.encode()).decode());db.add(user);db.flush()
            db.add(Membership(user_id=user.id,organization_id=org,role='operator'))
        relationship=Relationship(exporter_id=owner,buyer_id=buyer);db.add(relationship);db.flush()
        db.add(InstructionAccessGrant(instruction_id=data['id'],grantee_id=buyer,relationship_id=relationship.id));db.commit()
    e,eh=signed_client(secret,email='exporter-op@demo');b,bh=signed_client(secret,email='buyer-op@demo')
    return {'engine':engine,'secret':secret,'data':data,'owner':owner,'buyer':buyer,'r':r,'rh':rh,'v':v,'vh':vh,'a':a,'ah':ah,'e':e,'eh':eh,'b':b,'bh':bh}


def create_body(ctx,**values):
    return {'buyer_id':ctx['buyer'],'instruction_id':ctx['data']['id'],'instruction_version_id':ctx['data']['proposal']['id'],'client_request_id':str(uuid4()),'invoice':'INV-001','amount':'25000.00','currency':'USD',**values}

def create_transaction(ctx):
    response=ctx['e'].post('/api/v1/transactions',headers=ctx['eh'],json=create_body(ctx))
    assert response.status_code==201,response.text
    return response.json()

def confirmation(transaction):
    revision=transaction['current_revision']
    return {'revision_id':revision['id'],'fingerprint':revision['fingerprint']}

def revised_body(transaction,**values):
    revision=transaction['current_revision']
    return {'expected_revision_id':revision['id'],'invoice':revision['invoice'],'amount':'26000.00','currency':revision['currency'],'instruction_version_id':revision['instruction_version_id'],**values}


def test_both_parties_confirm_exact_revision_and_new_revision_requires_both_again(context):
    c=context;t=create_transaction(c);root='/api/v1/transactions/'+t['id']
    assert t['current_revision']['confirmation_status']=='PENDING_CONFIRMATION'
    assert t['payment_validation_available'] is True
    first=c['e'].post(root+'/attest',headers=c['eh'],json=confirmation(t));assert first.status_code==201,first.text
    assert first.json()['current_revision']['confirmation_status']=='PENDING_CONFIRMATION'
    second=c['b'].post(root+'/attest',headers=c['bh'],json=confirmation(t));assert second.status_code==201,second.text
    assert second.json()['current_revision']['confirmation_status']=='DUAL_CONFIRMED'
    assert c['e'].post(root+'/attest',headers=c['eh'],json=confirmation(t)).status_code==409
    revised=c['e'].post(root+'/revisions',headers=c['eh'],json=revised_body(t));assert revised.status_code==201,revised.text
    current=revised.json()['current_revision']
    assert current['number']==2 and current['amount']=='26000.00'
    assert current['fingerprint']!=t['current_revision']['fingerprint']
    assert not current['exporter_confirmed'] and not current['buyer_confirmed']
    assert len(revised.json()['revisions'][0]['attestations'])==2
    assert c['b'].post(root+'/attest',headers=c['bh'],json=confirmation(t)).status_code==409
    assert c['e'].post(root+'/validate',headers=c['eh'],json=confirmation(revised.json())).json()['outcome']=='PENDING_CONFIRMATION'


def test_role_scope_mfa_and_party_spoofing_are_rejected(context):
    c=context
    assert c['b'].post('/api/v1/transactions',headers=c['bh'],json=create_body(c)).status_code==403
    assert c['r'].post('/api/v1/transactions',headers=c['rh'],json=create_body(c)).status_code==403
    t=create_transaction(c);root='/api/v1/transactions/'+t['id']
    other,oh=signed_client(c['secret'],email='outsider-op@demo')
    assert other.get(root).status_code==404
    assert other.get('/api/v1/transactions').json()==[]
    assert other.post(root+'/attest',headers=oh,json=confirmation(t)).status_code==404
    assert c['b'].post(root+'/revisions',headers=c['bh'],json=revised_body(t)).status_code==403
    assert c['b'].post(root+'/cancel',headers=c['bh'],json={'expected_revision_id':t['current_revision_id']}).status_code==403
    assert c['b'].post(root+'/attest',headers=c['bh'],json={**confirmation(t),'organization_id':c['owner']}).status_code==422
    assert c['e'].post(root+'/attest',headers=ORIGIN,json=confirmation(t)).status_code==403
    with c['engine'].begin() as db:
        db.execute(text("UPDATE twinpay.sessions SET step_up_at=NULL WHERE user_id=(SELECT id FROM twinpay.users WHERE email='exporter-op@demo')"))
    assert c['e'].post(root+'/attest',headers=c['eh'],json=confirmation(t)).status_code==403


def test_revisions_attestations_and_closed_state_are_protected_in_database(context):
    c=context;t=create_transaction(c);root='/api/v1/transactions/'+t['id']
    assert c['e'].post(root+'/attest',headers=c['eh'],json=confirmation(t)).status_code==201
    for sql in ['UPDATE twinpay.transaction_revisions SET amount=amount+1','DELETE FROM twinpay.transaction_revisions',"UPDATE twinpay.attestations SET fingerprint=repeat('0',64)",'DELETE FROM twinpay.attestations',"UPDATE twinpay.transactions SET status='CLOSED'",'DELETE FROM twinpay.transactions']:
        with pytest.raises(DBAPIError):
            with c['engine'].begin() as db:db.execute(text(sql))
    assert c['e'].post(root+'/close',headers=c['eh'],json={}).status_code==409


def test_duplicate_create_stale_revision_and_wrong_fingerprint_fail(context):
    c=context;body=create_body(c)
    response=c['e'].post('/api/v1/transactions',headers=c['eh'],json=body);assert response.status_code==201,response.text
    t=response.json();root='/api/v1/transactions/'+t['id']
    assert c['e'].post('/api/v1/transactions',headers=c['eh'],json=body).status_code==409
    assert c['e'].post(root+'/attest',headers=c['eh'],json={**confirmation(t),'fingerprint':'0'*64}).status_code==409
    assert c['e'].post(root+'/revisions',headers=c['eh'],json=revised_body(t,expected_revision_id=str(uuid4()))).status_code==409
    assert c['e'].post(root+'/revisions',headers=c['eh'],json=revised_body(t,amount='25000.00')).status_code==409
    assert c['e'].post('/api/v1/transactions',headers=c['eh'],json=create_body(c,instruction_version_id=str(uuid4()))).status_code==409


def test_cancel_preserves_history_and_prevents_further_confirmation(context):
    c=context;t=create_transaction(c);root='/api/v1/transactions/'+t['id']
    c['e'].post(root+'/attest',headers=c['eh'],json=confirmation(t))
    cancelled=c['e'].post(root+'/cancel',headers=c['eh'],json={'expected_revision_id':t['current_revision_id']})
    assert cancelled.status_code==200,cancelled.text
    assert cancelled.json()['status']=='CANCELLED'
    assert cancelled.json()['current_revision']['confirmation_status']=='NOT_OPEN'
    assert len(cancelled.json()['current_revision']['attestations'])==1
    assert c['b'].post(root+'/attest',headers=c['bh'],json=confirmation(t)).status_code==409
    assert c['e'].post(root+'/revisions',headers=c['eh'],json=revised_body(t)).status_code==409


def test_revoked_then_restored_actor_requires_a_new_attestation(context):
    c=context;t=create_transaction(c);root='/api/v1/transactions/'+t['id']
    c['e'].post(root+'/attest',headers=c['eh'],json=confirmation(t));c['b'].post(root+'/attest',headers=c['bh'],json=confirmation(t))
    with c['engine'].begin() as db:
        uid=db.scalar(text("SELECT id FROM twinpay.users WHERE email='exporter-op@demo'"))
        db.execute(text('UPDATE twinpay.memberships SET active=false WHERE user_id=:id'),{'id':uid})
        db.execute(text('UPDATE twinpay.memberships SET active=true WHERE user_id=:id'),{'id':uid})
    detail=c['b'].get(root).json()
    assert detail['current_revision']['confirmation_status']=='PENDING_CONFIRMATION'
    assert detail['current_revision']['exporter_confirmed'] is False
    assert c['e'].get(root).status_code==401
    fresh,headers=signed_client(c['secret'],email='exporter-op@demo',verify=False)
    step=fresh.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(c['secret'],int(time.time()//30)+1)})
    assert step.status_code==200,step.text
    renewed=fresh.post(root+'/attest',headers=headers,json=confirmation(t))
    assert renewed.status_code==201,renewed.text
    assert renewed.json()['current_revision']['confirmation_status']=='DUAL_CONFIRMED'
    assert len(renewed.json()['current_revision']['attestations'])==3


def test_grant_and_relationship_revocation_remove_private_access(context):
    c=context;t=create_transaction(c);root='/api/v1/transactions/'+t['id']
    with c['engine'].begin() as db:db.execute(text('UPDATE twinpay.instruction_access_grants SET active=false'))
    assert c['b'].get(root).status_code==404
    assert c['e'].get('/api/v1/transactions').json()==[]
    with c['engine'].begin() as db:
        db.execute(text('UPDATE twinpay.instruction_access_grants SET active=true'))
        db.execute(text('UPDATE twinpay.relationships SET active=false'))
    assert c['e'].get(root).status_code==404


def test_instruction_change_requires_new_revision_before_fresh_confirmation(context):
    c=context;t=create_transaction(c);root='/api/v1/transactions/'+t['id']
    c['e'].post(root+'/attest',headers=c['eh'],json=confirmation(t));c['b'].post(root+'/attest',headers=c['bh'],json=confirmation(t))
    new=c['r'].post('/api/v1/instructions/'+c['data']['id']+'/changes',headers=c['rh'],json={'expected_current_version_id':c['data']['proposal']['id'],'expected_latest_version_number':1,'details':{**DETAILS,'account_number':'DEMO-9037'}})
    assert new.status_code==201,new.text
    proposal={'id':c['data']['id'],'proposal':new.json()}
    verification=verify(c['v'],c['vh'],proposal);approval=approve(c['a'],c['ah'],proposal,verification['id'])
    activated=c['a'].post('/api/v1/changes/'+proposal['proposal']['change_request_id']+'/activate',headers=c['ah'],json=activation(proposal,approval['id']))
    assert activated.status_code==200,activated.text
    assert c['b'].get(root).json()['current_revision']['confirmation_status']=='INSTRUCTION_CHANGED'
    assert c['b'].post(root+'/attest',headers=c['bh'],json=confirmation(t)).status_code==409
    revised=c['e'].post(root+'/revisions',headers=c['eh'],json=revised_body(t,amount='25000.00',instruction_version_id=new.json()['id']))
    assert revised.status_code==201,revised.text
    assert revised.json()['current_revision']['confirmation_status']=='PENDING_CONFIRMATION'
    assert revised.json()['current_revision']['instruction_version_id']==new.json()['id']


def test_revision_and_attestation_race_never_bind_evidence_to_wrong_revision(context):
    c=context;t=create_transaction(c);root='/api/v1/transactions/'+t['id'];token=c['e'].cookies.get('twinpay_session');barrier=Barrier(2)
    def send(kind):
        client=TestClient(app);client.cookies.set('twinpay_session',token,path='/api/v1');barrier.wait(timeout=10)
        return client.post(root+('/revisions' if kind=='revise' else '/attest'),headers=c['eh'],json=revised_body(t) if kind=='revise' else confirmation(t)).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        revise=pool.submit(send,'revise');attest=pool.submit(send,'attest')
        assert revise.result(timeout=20)==201
        assert attest.result(timeout=20) in (201,409)
    current=c['e'].get(root).json()['current_revision']
    assert current['number']==2 and current['exporter_confirmed'] is False
    with Session(c['engine']) as db:
        rows=db.scalars(select(Attestation)).all()
        assert all(row.revision_id==t['current_revision_id'] for row in rows)


def test_simultaneous_party_confirmations_both_succeed_without_double_counting(context):
    c=context;t=create_transaction(c);root='/api/v1/transactions/'+t['id'];barrier=Barrier(2)
    def send(key):
        client=TestClient(app);client.cookies.set('twinpay_session',c[key].cookies.get('twinpay_session'),path='/api/v1');barrier.wait(timeout=10)
        return client.post(root+'/attest',headers=c[key+'h'],json=confirmation(t)).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(send,key) for key in ('e','b')]
        assert [f.result(timeout=20) for f in futures]==[201,201]
    assert c['e'].get(root).json()['current_revision']['confirmation_status']=='DUAL_CONFIRMED'
