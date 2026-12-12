"""Non-network operational guards. All credentials are synthetic test sentinels."""
import sys
from types import SimpleNamespace
import pytest
from cryptography.fernet import Fernet
from app.config import Settings
from app.preflight import configuration_checks

def test_public_preflight_is_not_satisfied_by_safe_local_demo():
    settings=Settings(_env_file=None,encryption_key=Fernet.generate_key().decode(),database_url='postgresql://synthetic@127.0.0.1/twinpay_test')
    checks=configuration_checks(settings,'public')
    assert checks['frontend_origin']==checks['demo_login_disabled']==checks['smtp_configured']=='blocked'
    assert configuration_checks(settings,'demo')['message_modes_safe']=='passed'

def test_public_preflight_checks_configuration_without_contacting_providers(monkeypatch):
    import httpx,smtplib
    def forbidden(*args,**kwargs):raise AssertionError('No network permitted')
    monkeypatch.setattr(httpx.Client,'post',forbidden);monkeypatch.setattr(smtplib,'SMTP',forbidden)
    settings=Settings(_env_file=None,encryption_key=Fernet.generate_key().decode(),database_url='postgresql://synthetic@127.0.0.1/twinpay_test',frontend_origin='https://portal.example.com',email_public_origin='https://portal.example.com',email_mode='smtp',email_smtp_host='smtp.example.com',email_from='noreply@example.com',demo_login_enabled=False,applink_mode='live',applink_application_id='APP_123456',applink_password='synthetic-private',applink_allowed_numbers='tel:+8801700000000')
    assert set(configuration_checks(settings,'public').values())=={'passed'}

def test_email_worker_cli_never_prints_database_or_provider_errors(monkeypatch,capsys):
    from app import email_worker
    monkeypatch.setattr(sys,'argv',['email-worker','--once'])
    monkeypatch.setattr(email_worker,'get_settings',lambda:SimpleNamespace(email_mode='development'))
    def fail():raise RuntimeError('synthetic-sensitive-token-and-password')
    monkeypatch.setattr(email_worker,'get_engine',fail)
    with pytest.raises(SystemExit) as failure:email_worker.main()
    output=capsys.readouterr();assert failure.value.code==1
    assert 'synthetic-sensitive' not in output.out+output.err and 'Traceback' not in output.err

def test_database_exception_parameter_rendering_is_disabled():
    from app.db import build_engine
    engine=build_engine('postgresql://synthetic@127.0.0.1/twinpay_test')
    try:assert engine.hide_parameters
    finally:engine.dispose()
