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
from app.models import Organization, User, Membership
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
