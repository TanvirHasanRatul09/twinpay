"""Explicit local setup and synthetic demo provisioning. Never prints credentials."""
import argparse
import base64
import json
import secrets
from pathlib import Path
from urllib.parse import quote
from cryptography.fernet import Fernet
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from psycopg import sql
from app.config import get_settings
from app.db import build_engine
from app.models import Organization, User, Membership, TrustedContact, Relationship, PaymentInstruction, InstructionAccessGrant
from app.security import password_hash, cipher

ROOT = Path(__file__).resolve().parents[1]
# Preserve manually saved connection settings; write generated settings separately.
ENV = ROOT / '.env.local'
CREDENTIALS = ROOT / '.demo-credentials.json'

def set_env(name, value):
    content = ENV.read_text(encoding='utf-8') if ENV.exists() else ''
    lines = content.splitlines()
    lines = [line for line in lines if not line.startswith(name+'=')]
    lines.append(name+'='+value)
    ENV.write_text('\n'.join(lines)+'\n',encoding='utf-8')

def init_local():
    if get_settings().encryption_key is None:
        set_env('ENCRYPTION_KEY',Fernet.generate_key().decode())
    # HTTP cookies are permitted only for the loopback development frontend.
    origin = get_settings().frontend_origin
    if origin in ('http://localhost:5173','http://127.0.0.1:5173'):
        set_env('COOKIE_SECURE','false')
    get_settings.cache_clear()
    print('Private encryption key and local cookie settings initialized; values not displayed.')

def seed():
    settings = get_settings()
    if not settings.migration_database_url or not settings.encryption_key:
        raise RuntimeError('Migration URL and encryption key are required')
    engine = build_engine(settings.migration_database_url.get_secret_value())
    with Session(engine) as db:
        # Serialize repeated provisioning on PostgreSQL, including concurrent runs.
        db.execute(text("SELECT pg_advisory_xact_lock(7810202601)"))
        if db.scalar(select(User.id).limit(1)):
            print('Users already exist; seed skipped without resetting identities or credentials.')
            return
        exporter=Organization(name='Bengal Export Ltd.',kind='exporter')
        buyer=Organization(name='Global Retail Ltd.',kind='buyer')
        db.add_all([exporter,buyer]);db.flush()
        db.add_all([TrustedContact(organization_id=exporter.id,label='Simulated established exporter contact'),TrustedContact(organization_id=buyer.id,label='Simulated established buyer contact'),Relationship(exporter_id=exporter.id,buyer_id=buyer.id)])
        credentials=[]
        for email,role,org in [
            ('requester@bengal.demo','requester',exporter),
            ('verifier@bengal.demo','verifier',exporter),
            ('approver@bengal.demo','approver',exporter),
            ('operator@bengal.demo','operator',exporter),
            ('operator@global.demo','operator',buyer),
            ('reviewer@bengal.demo','reviewer',exporter),
            ('reviewer@global.demo','reviewer',buyer),
        ]:
            password=secrets.token_urlsafe(18)
            secret=base64.b32encode(secrets.token_bytes(20)).decode()
            user=User(demo_compat=True,email=email,password_hash=password_hash(password),totp_encrypted=cipher().encrypt(secret.encode()).decode())
            db.add(user);db.flush()
            db.add(Membership(user_id=user.id,organization_id=org.id,role=role))
            credentials.append({'email':email,'password':password,'totp_secret':secret,'authenticator_uri':'otpauth://totp/'+quote('TWINPAY:'+email)+'?secret='+secret+'&issuer=TWINPAY','organization':org.name,'role':role})
        # Exclusive create avoids replacing previously provisioned private credentials.
        # File write precedes commit so failure leaves database unseeded; if commit fails,
        # remove the newly created file to allow a safe retry.
        with CREDENTIALS.open('x',encoding='utf-8') as file:
            json.dump(credentials,file,indent=2)
        try:
            db.commit()
        except Exception:
            CREDENTIALS.unlink()
            raise
    print('Seven distinct demo identities created. Open backend/.demo-credentials.json privately for passwords and authenticator setup. Do not share it.')

def grant_runtime(connection):
    """Apply reviewed runtime grants without credentials, seeding or file writes."""
    connection.exec_driver_sql('GRANT USAGE ON SCHEMA twinpay TO twinpay_runtime')
    connection.exec_driver_sql('GRANT SELECT ON ALL TABLES IN SCHEMA twinpay TO twinpay_runtime')
    connection.exec_driver_sql('GRANT INSERT, DELETE, UPDATE ON twinpay.sessions, twinpay.auth_rate_limits TO twinpay_runtime')
    connection.exec_driver_sql('GRANT INSERT ON twinpay.audit_events TO twinpay_runtime')
    connection.exec_driver_sql('GRANT UPDATE (last_totp_step) ON twinpay.users TO twinpay_runtime')
    connection.exec_driver_sql('GRANT UPDATE (active, auth_revision) ON twinpay.memberships TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.payment_instructions')")):
        connection.exec_driver_sql('GRANT INSERT ON twinpay.payment_instructions,twinpay.instruction_versions,twinpay.change_requests TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(latest_version_number) ON twinpay.payment_instructions TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.verification_records')")):
        connection.exec_driver_sql('GRANT SELECT,INSERT ON twinpay.verification_records,twinpay.approvals,twinpay.notification_outbox TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(status,verification_id,approval_id) ON twinpay.change_requests TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(status) ON twinpay.instruction_versions TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(current_version_id) ON twinpay.payment_instructions TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.transactions')")):
        connection.exec_driver_sql('GRANT SELECT,INSERT ON twinpay.transactions,twinpay.transaction_revisions,twinpay.attestations TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(status,current_revision_id,latest_revision_number) ON twinpay.transactions TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.validation_records')")):
        connection.exec_driver_sql('GRANT SELECT,INSERT ON twinpay.validation_records,twinpay.instruction_suspensions TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(revalidation_required,revalidation_reason,revalidation_at,required_instruction_version_id) ON twinpay.transactions TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.sms_attempts')")):
        connection.exec_driver_sql('GRANT SELECT ON twinpay.notification_recipients,twinpay.sms_attempts,twinpay.notification_delivery_events TO twinpay_runtime')
        connection.exec_driver_sql('GRANT INSERT ON twinpay.sms_attempts,twinpay.notification_delivery_events TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(status,attempts,next_attempt_at,lease_id,claimed_at,last_error_code) ON twinpay.notification_outbox TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(status,result_code,provider_request_id,provider_message_id,finished_at) ON twinpay.sms_attempts TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.email_verifications')")):
        connection.exec_driver_sql('GRANT SELECT,INSERT,UPDATE,DELETE ON twinpay.email_verifications TO twinpay_runtime')
        connection.exec_driver_sql('GRANT INSERT ON twinpay.users TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(email_verified_at) ON twinpay.users TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.mfa_enrollments')")):
        connection.exec_driver_sql('GRANT SELECT,INSERT,DELETE ON twinpay.mfa_enrollments TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(totp_encrypted,auth_revision) ON twinpay.users TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.platform_authorities')")):
        connection.exec_driver_sql('REVOKE INSERT,UPDATE,DELETE,TRUNCATE ON twinpay.platform_authorities FROM twinpay_runtime')
        connection.exec_driver_sql('GRANT SELECT,INSERT ON twinpay.organization_applications,twinpay.organization_invitations,twinpay.governance_events TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(status,organization_id,assigned_role,decided_by,decided_at,reason) ON twinpay.organization_applications TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(used_at,revoked) ON twinpay.organization_invitations TO twinpay_runtime')
        connection.exec_driver_sql('GRANT INSERT ON twinpay.organizations,twinpay.memberships TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(eligible,auth_revision) ON twinpay.organizations TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(role,active,auth_revision,access_approved) ON twinpay.memberships TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.instruction_activations')")):
        connection.exec_driver_sql('GRANT SELECT,INSERT ON twinpay.callback_grants,twinpay.instruction_activations TO twinpay_runtime')
        connection.exec_driver_sql('GRANT EXECUTE ON FUNCTION twinpay.company_request_eligible(varchar),twinpay.callback_grant_eligible(varchar),twinpay.reviewed_approval_eligible(varchar) TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.company_confirmation_requests')")):
        connection.exec_driver_sql('GRANT SELECT,INSERT ON twinpay.company_confirmation_requests,twinpay.company_confirmation_evidence TO twinpay_runtime')
    if connection.scalar(text("SELECT to_regclass('twinpay.representative_requests')")):
        connection.exec_driver_sql('GRANT SELECT,INSERT ON twinpay.representative_requests,twinpay.representative_states,twinpay.buyer_reports,twinpay.workflow_origins TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(status,decided_by,reason,decided_at) ON twinpay.representative_requests TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(revision,designation_id) ON twinpay.representative_states TO twinpay_runtime')
        connection.exec_driver_sql('GRANT UPDATE(status,adopted_by,adopted_at,adopted_version_id) ON twinpay.buyer_reports TO twinpay_runtime')

def refresh_runtime_grants():
    settings=get_settings()
    if not settings.migration_database_url:raise RuntimeError("Owner URL required")
    with build_engine(settings.migration_database_url.get_secret_value()).begin() as connection:
        if not connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime'")):raise RuntimeError("Provision the runtime role first")
        grant_runtime(connection)
    print("Runtime grants refreshed; credentials and private configuration were preserved.")


def provision_runtime():
    settings=get_settings()
    if settings.database_url and settings.database_url.get_secret_value():
        print('Runtime URL already configured; preserved. Verify existing grants separately.')
        return
    if not settings.migration_database_url: raise RuntimeError('Migration URL required')
    source=make_url(settings.migration_database_url.get_secret_value())
    role='twinpay_runtime'
    password=secrets.token_urlsafe(32)
    engine=build_engine(source.render_as_string(hide_password=False))
    with engine.begin() as connection:
        if connection.scalar(text('SELECT 1 FROM pg_roles WHERE rolname=:role'),{'role':role}):
            raise RuntimeError('Runtime role exists; configure its existing credentials privately instead of resetting it')
        raw=connection.connection.driver_connection
        command=sql.SQL('CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT').format(sql.Identifier(role),sql.Literal(password))
        connection.exec_driver_sql(command.as_string(raw))
        grant_runtime(connection)
        # Write credentials before committing the role; file-write failure rolls back provisioning.
        original=source.username or ''
        username=role+'.'+original.split('.',1)[1] if '.pooler.supabase.com' in (source.host or '') and '.' in original else role
        runtime=source.set(username=username,password=password,drivername='postgresql+psycopg')
        set_env('DATABASE_URL',runtime.render_as_string(hide_password=False))
    print('Restricted runtime role provisioned and private DATABASE_URL saved. No credentials displayed.')


def grant_demo_instructions():
    settings=get_settings()
    if not settings.migration_database_url: raise RuntimeError('Migration URL required')
    engine=build_engine(settings.migration_database_url.get_secret_value())
    with Session(engine) as db:
        db.execute(text('SELECT pg_advisory_xact_lock(7810202601)'))
        exporter=db.scalar(select(Organization).where(Organization.name=='Bengal Export Ltd.'))
        buyer=db.scalar(select(Organization).where(Organization.name=='Global Retail Ltd.'))
        if not exporter or not buyer: raise RuntimeError('Synthetic demo organizations are required')
        relationship=db.scalar(select(Relationship).where(Relationship.exporter_id==exporter.id,Relationship.buyer_id==buyer.id,Relationship.active.is_(True)))
        if not relationship: raise RuntimeError('Accepted demo relationship required')
        count=0
        for instruction in db.scalars(select(PaymentInstruction).where(PaymentInstruction.owner_id==exporter.id)):
            existing=db.scalar(select(InstructionAccessGrant).where(InstructionAccessGrant.instruction_id==instruction.id,InstructionAccessGrant.grantee_id==buyer.id))
            if existing is None:
                db.add(InstructionAccessGrant(instruction_id=instruction.id,grantee_id=buyer.id,relationship_id=relationship.id))
                count+=1
        db.commit()
    print(f'Created {count} explicit demo instruction grants. Buyer access requires an active instruction and relationship. Existing grants were preserved.')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['init-local','seed','runtime','runtime-grants','grant-demo-instructions'])
    action=parser.parse_args().action
    try:
        {'init-local':init_local,'seed':seed,'runtime':provision_runtime,'runtime-grants':refresh_runtime_grants,'grant-demo-instructions':grant_demo_instructions}[action]()
    except PermissionError:
        parser.exit(1,'Setup cannot write its private local files in this environment. Run this command in your own project terminal. No credentials were displayed.\n')
    except Exception:
        parser.exit(1,'Setup did not complete. Check database connectivity, migrations, CA certificate and private settings. Credentials were not displayed.\n')

if __name__=='__main__': main()
