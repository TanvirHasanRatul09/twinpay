import base64
from types import SimpleNamespace
from datetime import timedelta
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from app.mfa import EnrollmentStart,EnrollmentConfirm
from app.auth import StepUp,require_step_up
from app.config import Settings
from app.models import now
from app.security import totp,verify_totp


def test_inputs_are_bounded_and_cannot_assign_security_fields():
    for body in ({'password':''},{'password':'x'*257},{'password':'password','secret':'injected'}):
        with pytest.raises(ValidationError): EnrollmentStart(**body)
    for model in (EnrollmentConfirm,StepUp):
        for code in ('12345','1234567','abcdef',''.join(chr(0xff11+i) for i in range(6)),'123456\n'):
            with pytest.raises(ValidationError): model(code=code)
        with pytest.raises(ValidationError): model(code='123456',user_id='other')


def test_clock_tolerance_stays_within_one_thirty_second_step():
    secret=base64.b32encode(b'12345678901234567890').decode()
    step=60000000
    for candidate in (step-1,step,step+1):
        assert verify_totp(secret,totp(secret,candidate),-1,timestamp=step*30)==candidate
    for candidate in (step-2,step+2):
        assert verify_totp(secret,totp(secret,candidate),-1,timestamp=step*30) is None
    assert verify_totp(secret,totp(secret,step),step,timestamp=step*30) is None


def test_server_step_up_expiry_and_future_timestamp(monkeypatch):
    monkeypatch.setattr('app.auth.get_settings',lambda:Settings(_env_file=None))
    current=SimpleNamespace(session=SimpleNamespace(step_up_at=now()-timedelta(seconds=301)))
    with pytest.raises(HTTPException): require_step_up(current)
    current.session.step_up_at=now()+timedelta(seconds=30)
    with pytest.raises(HTTPException): require_step_up(current)
    current.session.step_up_at=now()
    require_step_up(current)


def test_enrollment_expiry_setting_is_bounded():
    for value in (0,4,16,1000):
        with pytest.raises(ValidationError): Settings(_env_file=None,mfa_enrollment_minutes=value)
