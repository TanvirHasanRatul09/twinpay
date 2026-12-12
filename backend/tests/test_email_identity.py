import pytest

from pydantic import ValidationError

from app.email_identity import Signup, EmailInput, normalize_email

from app.config import Settings



@pytest.mark.parametrize('email',['a','a@localhost','a..b@example.com','a@-example.com','a@example..com','a@exam_ple.com','a\n@example.com','a@éxample.com'])

def test_reject_invalid_mailboxes(email):

    with pytest.raises(ValueError): normalize_email(email)



def test_normalization_and_bounded_public_fields():

    assert Signup(email=' Alice@Example.COM ',password='long password').email=='alice@example.com'

    for extra in ['role','organization_id','email_verified_at','demo_compat']:

        with pytest.raises(ValidationError): Signup(email='a@example.com',password='long password',**{extra:True})

    with pytest.raises(ValidationError): Signup(email='a@example.com',password='short')

    with pytest.raises(ValidationError): Signup(email='a@example.com',password='x'*257)



@pytest.mark.parametrize('origin',['https://good.example/path','https://user@good.example','https://good.example#x','http://public.example','//good.example'])

def test_trusted_email_origin(origin):

    with pytest.raises(ValueError): Settings(_env_file=None,email_public_origin=origin)



def test_development_delivery_never_opens_network(monkeypatch):
    from app import email_worker
    settings=Settings(_env_file=None,email_mode='development')
    monkeypatch.setattr(email_worker,'get_settings',lambda:settings)
    def forbidden(*args,**kwargs): raise AssertionError('Network forbidden')
    monkeypatch.setattr(email_worker.smtplib,'SMTP',forbidden)
    assert email_worker.deliver('a@example.com','private link')=='development_suppressed'


def test_smtp_requires_tls_and_acceptance_is_only_delivery(monkeypatch):
    from app import email_worker
    settings=Settings(_env_file=None,email_mode='smtp',email_smtp_host='smtp.example.com',email_from='noreply@example.com')
    monkeypatch.setattr(email_worker,'get_settings',lambda:settings)
    calls=[]
    class SMTP:
        def __init__(self,*args,**kwargs): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def starttls(self,context): calls.append('tls')
        def send_message(self,message):
            assert calls==['tls']
            calls.append('send')
            return {}
    monkeypatch.setattr(email_worker.smtplib,'SMTP',SMTP)
    assert email_worker.deliver('a@example.com','https://example.com/#verify-email=private')=='provider_accepted'
    assert calls==['tls','send']
