from datetime import timedelta
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from starlette.requests import Request
from app.auth import require_role, require_step_up, require_origin, mutation
from app.models import now
from app.config import Settings
from app.security import csrf_token
from cryptography.fernet import Fernet

@pytest.fixture
def settings(monkeypatch):
    config=Settings(_env_file=None,encryption_key=Fernet.generate_key().decode())
    monkeypatch.setattr('app.auth.get_settings',lambda:config)
    monkeypatch.setattr('app.security.get_settings',lambda:config)
    return config

def request(headers):
    return Request({'type':'http','headers':[(k.lower().encode(),v.encode()) for k,v in headers.items()]})

def test_role_and_expired_step_up_are_denied(settings):
    current=SimpleNamespace(membership=SimpleNamespace(role='requester'),session=SimpleNamespace(step_up_at=None))
    with pytest.raises(HTTPException) as error: require_role(current,{'approver'})
    assert error.value.status_code==403
    with pytest.raises(HTTPException): require_step_up(current)
    current.session.step_up_at=now()-timedelta(seconds=301)
    with pytest.raises(HTTPException): require_step_up(current)
    current.session.step_up_at=now()
    require_step_up(current)

def test_origin_and_csrf_require_exact_match(settings):
    current=SimpleNamespace(raw_token='opaque-session')
    headers={'Origin':settings.frontend_origin,'X-CSRF-Token':csrf_token(current.raw_token)}
    assert mutation(request(headers),current)==current
    with pytest.raises(HTTPException): mutation(request({'Origin':settings.frontend_origin}),current)
    with pytest.raises(HTTPException): mutation(request({**headers,'Origin':'https://attacker.example'}),current)

def test_insecure_cookies_cannot_be_enabled_for_deployment():
    with pytest.raises(ValueError): Settings(_env_file=None,cookie_secure=False,frontend_origin='https://twinpay.example')


def test_loopback_alias_allowed_only_in_local_development(monkeypatch):
    config=Settings(_env_file=None,cookie_secure=False)
    monkeypatch.setattr('app.auth.get_settings',lambda:config)
    require_origin(request({'Origin':'http://127.0.0.1:5173'}))
    require_origin(request({'Origin':'http://localhost:5173'}))
    with pytest.raises(HTTPException): require_origin(request({'Origin':'http://localhost:5174'}))
    with pytest.raises(HTTPException): require_origin(request({}))
    deployed=Settings(_env_file=None,frontend_origin='https://twinpay.example')
    monkeypatch.setattr('app.auth.get_settings',lambda:deployed)
    with pytest.raises(HTTPException): require_origin(request({'Origin':'http://127.0.0.1:5173'}))
    require_origin(request({'Origin':'https://twinpay.example'}))
