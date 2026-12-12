"""PostgreSQL acceptance tests. Explicit isolated database required; no SQLite substitution."""
import base64
import secrets
import time
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.config import get_settings
from app.db import Base, build_engine, get_engine
from app.main import app
from app.models import Organization, User, Membership, AuditEvent
from sqlalchemy.exc import DBAPIError
from app.security import password_hash, cipher, totp
from app.auth import database


def test_identity_security_flow(isolated):
    engine,secret,(own,other)=isolated
    client=TestClient(app)
    origin={'Origin':'http://localhost:5173'}
    assert client.get('/api/v1/auth/me').status_code==401
    assert client.post('/api/v1/auth/login',json={'email':'requester@demo','password':'test password'}).status_code==403
    assert client.post('/api/v1/auth/login',headers=origin,json={'email':'requester@demo','password':'wrong'}).status_code==401
    login=client.post('/api/v1/auth/login',headers=origin,json={'email':'requester@demo','password':'test password'})
    assert login.status_code==200
    headers={**origin,'X-CSRF-Token':login.json()['csrf_token']}
    assert 'HttpOnly' in login.headers['set-cookie']
    assert client.get('/api/v1/organizations/'+other).status_code==404
    assert client.get('/api/v1/organizations/'+own).status_code==200
    assert client.post('/api/v1/auth/logout',headers=origin).status_code==403
    assert client.post('/api/v1/memberships/unknown/revoke',headers=headers).status_code==403
    assert client.post('/api/v1/auth/step-up',headers=headers,json={'code':'000000'}).status_code==401
    code=totp(secret,int(time.time()//30))
    assert client.post('/api/v1/auth/step-up',headers=headers,json={'code':code}).status_code==200
    assert client.post('/api/v1/auth/step-up',headers=headers,json={'code':code}).status_code==401
    assert client.post('/api/v1/auth/logout',headers=headers).status_code==204
    assert client.get('/api/v1/auth/me').status_code==401

def test_reviewer_step_up_revocation_and_restoration(isolated):
    engine,secret,(own,other)=isolated
    origin={'Origin':'http://localhost:5173'}
    target_client=TestClient(app)
    target_client.post('/api/v1/auth/login',headers=origin,json={'email':'requester@demo','password':'test password'})
    client=TestClient(app)
    login=client.post('/api/v1/auth/login',headers=origin,json={'email':'reviewer@demo','password':'test password'})
    headers={**origin,'X-CSRF-Token':login.json()['csrf_token']}
    members=client.get('/api/v1/organizations/'+own+'/members').json()
    target=next(m for m in members if m['role']=='requester')
    path='/api/v1/memberships/'+target['id']+'/revoke'
    assert client.post(path,headers=headers).status_code==403
    assert client.post('/api/v1/auth/step-up',headers=headers,json={'code':totp(secret,int(time.time()//30))}).status_code==200
    assert client.post(path,headers=headers).status_code==200
    assert target_client.get('/api/v1/auth/me').status_code==401
    with Session(engine) as db:
        member=db.get(Membership,target['id']);member.active=True;member.auth_revision+=1;db.commit()
    assert target_client.get('/api/v1/auth/me').status_code==401


def test_reviewer_audit_history_is_scoped_and_append_only(isolated):
    engine,secret,(own,other)=isolated
    origin={'Origin':'http://localhost:5173'}
    anonymous=TestClient(app)
    assert anonymous.get('/api/v1/audit').status_code==401
    requester=TestClient(app)
    assert requester.post('/api/v1/auth/login',headers=origin,json={'email':'requester@demo','password':'test password'}).status_code==200
    assert requester.get('/api/v1/audit').status_code==403
    reviewer=TestClient(app)
    assert reviewer.post('/api/v1/auth/login',headers=origin,json={'email':'reviewer@demo','password':'test password'}).status_code==200
    with Session(engine) as db:
        actor_id=db.scalar(select(User.id).where(User.email=='requester@demo'))
        db.add(AuditEvent(organization_id=other,actor_id=actor_id,event='OTHER_ORG_EVENT',object_ref='other-object'))
        db.commit()
    response=reviewer.get('/api/v1/audit')
    assert response.status_code==200
    assert response.json() and all(row['event']!='OTHER_ORG_EVENT' for row in response.json())
    assert all(set(row)=={'id','actor_email','event','object_ref','created_at'} for row in response.json())
    assert len(reviewer.get('/api/v1/audit?limit=1').json())==1
    for query in ['limit=101','limit=0','offset=-1','offset=10001']:
        assert reviewer.get('/api/v1/audit?'+query).status_code==422
    ordered=reviewer.get('/api/v1/audit?limit=2').json()
    assert reviewer.get('/api/v1/audit?limit=1&offset=1').json()==ordered[1:2]
    with Session(engine) as db:
        db.add(AuditEvent(organization_id=own,actor_id=None,event='SMS_SIMULATED',object_ref='mock-reference'));db.commit()
    system=reviewer.get('/api/v1/audit').json()[0]
    assert system['actor_email']=='SYSTEM' and system['event']=='SMS_SIMULATED'
    assert set(system)=={'id','actor_email','event','object_ref','created_at'}
    with Session(engine) as db:
        with pytest.raises(DBAPIError):
            db.execute(text("UPDATE twinpay.audit_events SET event='ALTERED' WHERE organization_id=:id"),{'id':own})
            db.commit()
        db.rollback()
        with pytest.raises(DBAPIError):
            db.execute(text('DELETE FROM twinpay.audit_events WHERE organization_id=:id'),{'id':own})
            db.commit()
