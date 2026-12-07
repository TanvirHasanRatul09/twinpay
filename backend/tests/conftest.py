"""Shared, disposable PostgreSQL fixture. Never modifies the hosted demo database."""
import base64
import secrets
from pathlib import Path
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from cryptography.fernet import Fernet
from app.config import get_settings, Settings
from app.db import build_engine
from app.main import app
from app.models import Organization, User, Membership, TrustedContact
from app.security import password_hash, cipher
from app.auth import database

@pytest.fixture
def isolated(monkeypatch):
    value=get_settings().test_database_url
    if value is None or not value.get_secret_value(): pytest.skip('TEST_DATABASE_URL not configured')
    url=make_url(value.get_secret_value())
    if not (url.database or '').endswith('_test') or url.host not in ('localhost','127.0.0.1'):
        pytest.fail('Tests require explicit loopback PostgreSQL database ending _test')
    engine=build_engine(value.get_secret_value())
    with engine.connect() as connection:
        if connection.scalar(text("SELECT 1 FROM pg_namespace WHERE nspname='twinpay'")):
            pytest.fail('Use a clean disposable test database without a twinpay schema')
    settings=Settings(_env_file=None,encryption_key=Fernet.generate_key().decode(),cookie_secure=False,migration_database_url=value,test_database_url=value)
    monkeypatch.setattr('app.config.get_settings',lambda:settings)
    monkeypatch.setattr('app.security.get_settings',lambda:settings)
    monkeypatch.setattr('app.auth.get_settings',lambda:settings)
    monkeypatch.setattr('app.notifications.get_settings',lambda:settings)
    monkeypatch.setattr('app.sms_callback.get_settings',lambda:settings)
    config=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'))
    def override():
        with Session(engine) as db: yield db
    secret=base64.b32encode(secrets.token_bytes(20)).decode()
    try:
        command.upgrade(config,'head')
        app.dependency_overrides[database]=override
        with Session(engine) as db:
            org=Organization(name='Demo exporter',kind='exporter');other=Organization(name='Demo buyer',kind='buyer')
            db.add_all([org,other]);db.flush()
            db.add_all([TrustedContact(organization_id=org.id,label='Simulated exporter contact'),TrustedContact(organization_id=other.id,label='Simulated buyer contact')])
            for email,role in [('requester@demo','requester'),('reviewer@demo','reviewer')]:
                user=User(email=email,password_hash=password_hash('test password'),totp_encrypted=cipher().encrypt(secret.encode()).decode())
                db.add(user);db.flush();db.add(Membership(user_id=user.id,organization_id=org.id,role=role))
            db.commit();ids=(org.id,other.id)
        yield engine,secret,ids
    finally:
        app.dependency_overrides.clear()
        # Destructive cleanup is restricted above to a previously empty, explicit local test schema.
        with engine.begin() as connection: connection.execute(text('DROP SCHEMA IF EXISTS twinpay CASCADE'))
        engine.dispose()
