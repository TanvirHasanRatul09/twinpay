import pytest
from pydantic import ValidationError
from app.governance import CreateApplication,JoinApplication,Decision,PlatformDecision,Assignment,Invite
from app.access_policy import ROLES


def test_public_application_cannot_assign_authority():
    for extra in ('role','access_approved','platform_authority','organization_id'):
        with pytest.raises(ValidationError): CreateApplication(name='Org',kind='exporter',justification='Evidence',**{extra:True})
    with pytest.raises(ValidationError): PlatformDecision(decision='APPROVE',reason='Evidence',assigned_role='approver')
    with pytest.raises(ValidationError): Assignment(expected_revision=0,role='reviewer',active=True,reason='Evidence')
    with pytest.raises(ValidationError): Decision(decision='APPROVE',assigned_role='platform',reason='Evidence')


def test_bounded_inputs_and_organization_role_policy():
    assert ROLES['buyer']=={'reviewer','operator'}
    for name in ('','a','x'*161):
        with pytest.raises(ValidationError): CreateApplication(name=name,kind='exporter',justification='Evidence')
    with pytest.raises(ValidationError): Invite(email='a@example.com',hours=73)
    with pytest.raises(ValidationError): JoinApplication(invitation='x'*44,requested_role='reviewer',justification='Evidence')
