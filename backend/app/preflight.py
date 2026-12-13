"""Read-only deployment preflight. Does not migrate, seed, dispatch or prove delivery."""
import argparse
import json
from urllib.parse import urlsplit
from cryptography.fernet import Fernet
from sqlalchemy import text
from app.config import get_settings
from app.db import get_engine

EXPECTED_HEAD='0016_inbound_history'

def configuration_checks(settings,profile):
    checks={}
    try:Fernet(settings.encryption_key.get_secret_value().encode());checks['encryption_key']='passed'
    except Exception:checks['encryption_key']='blocked'
    checks['runtime_url']='passed' if settings.database_url else 'blocked'
    origin=urlsplit(settings.frontend_origin)
    valid_origin=bool(origin.hostname and not origin.username and not origin.password and not origin.path and not origin.query and not origin.fragment)
    checks['frontend_origin']='passed' if valid_origin and (origin.scheme=='https' or (profile=='demo' and origin.scheme=='http' and origin.hostname in ('localhost','127.0.0.1'))) else 'blocked'
    checks['cookie_policy']='passed' if settings.cookie_secure or (profile=='demo' and origin.hostname in ('localhost','127.0.0.1')) else 'blocked'
    if profile=='public':
        checks['demo_login_disabled']='passed' if not settings.demo_login_enabled else 'blocked'
        checks['email_origin_matches']='passed' if settings.email_public_origin==settings.frontend_origin else 'blocked'
        checks['smtp_configured']='passed' if settings.email_mode=='smtp' and settings.email_smtp_host and settings.email_from else 'blocked'
        try:
            from app.sms_adapter import AppLinkSmsAdapter
            AppLinkSmsAdapter(settings)
            checks['live_sms_configured']='passed' if settings.applink_mode=='live' else 'blocked'
        except Exception:checks['live_sms_configured']='blocked'
    else:
        checks['message_modes_safe']='passed' if settings.email_mode in ('disabled','development') and settings.applink_mode in ('disabled','mock') else 'blocked'
    return checks

def database_checks(connection):
    checks={}
    role=connection.execute(text('SELECT rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user')).one()
    checks['runtime_not_administrator']='passed' if not any(role) else 'blocked'
    checks['runtime_cannot_create_schema_objects']='passed' if not connection.scalar(text("SELECT has_schema_privilege(current_user,'twinpay','CREATE')")) else 'blocked'
    checks['migration_head']='passed' if connection.scalar(text('SELECT version_num FROM twinpay.alembic_version'))==EXPECTED_HEAD else 'blocked'
    immutable=('audit_events','governance_events','company_confirmation_requests','company_confirmation_evidence','callback_grants','instruction_activations','alembic_version')
    dangerous=False
    for table in immutable:
        dangerous|=bool(connection.scalar(text("SELECT has_any_column_privilege(current_user,:table,'UPDATE') OR has_table_privilege(current_user,:table,'DELETE,TRUNCATE')"),{'table':'twinpay.'+table}))
    dangerous|=bool(connection.scalar(text("SELECT has_table_privilege(current_user,'twinpay.platform_authorities','INSERT,UPDATE,DELETE,TRUNCATE')")))
    checks['immutable_and_platform_permissions']='blocked' if dangerous else 'passed'
    return checks

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile',choices=('demo','public'),required=True)
    parser.add_argument('--database',action='store_true',help='Read runtime privileges/head; never writes or sends messages')
    args=parser.parse_args()
    try:
        checks=configuration_checks(get_settings(),args.profile)
        if args.database:
            try:
                with get_engine().connect() as connection:checks.update(database_checks(connection))
            except Exception:checks['database_readiness']='blocked'
        else:checks['database_readiness']='not_checked'
        passed=all(value=='passed' for value in checks.values())
        print(json.dumps({'profile':args.profile,'status':'passed' if passed else 'not_ready','checks':checks,
            'real_email_sms_delivery':'not_checked','hosted_browser_tls_restore_acceptance':'not_checked','messages_sent':False,'database_writes':False},indent=2))
        if not passed:parser.exit(1)
    except Exception:parser.exit(1,'Preflight unavailable; check private configuration. No sensitive details displayed.\n')

if __name__=='__main__':main()
