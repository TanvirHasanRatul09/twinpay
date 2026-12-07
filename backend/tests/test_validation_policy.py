import pytest
from pydantic import ValidationError
from app.validation_policy import validation_outcome
from app.validation import SuspendInstruction

@pytest.mark.parametrize('exporter,buyer,expected',[(False,False,'PENDING_CONFIRMATION'),(True,False,'PENDING_CONFIRMATION'),(False,True,'PENDING_CONFIRMATION'),(True,True,'VALID')])
def test_only_exact_current_dual_confirmation_can_be_valid(exporter,buyer,expected):
    outcome,reasons=validation_outcome('OPEN','v1','v1','ACTIVE',exporter,buyer)
    assert outcome==expected
    assert bool(reasons)

@pytest.mark.parametrize('exporter,buyer',[(False,False),(True,False),(False,True),(True,True)])
def test_old_instruction_never_passes_even_if_old_confirmations_exist(exporter,buyer):
    assert validation_outcome('OPEN','v1','v2','ACTIVE',exporter,buyer)[0]=='REVALIDATION_REQUIRED'

@pytest.mark.parametrize('state', ['SUSPENDED','SUPERSEDED','PROPOSED',None])
def test_unusable_current_instruction_fails_closed(state):
    assert validation_outcome('OPEN','v1','v1',state,True,True)[0]=='SUSPENDED'
    assert validation_outcome('OPEN','v1',None,state,True,True)[0]=='SUSPENDED'

@pytest.mark.parametrize('status',['CANCELLED','CLOSED'])
def test_non_open_transactions_cannot_validate(status):
    assert validation_outcome(status,'v1','v1','ACTIVE',True,True)[0]=='NOT_OPEN'

def test_suspension_input_requires_exact_version_and_reason():
    with pytest.raises(ValidationError):SuspendInstruction(expected_version_id='not-a-uuid',reason='Review needed')
    with pytest.raises(ValidationError):SuspendInstruction(expected_version_id='00000000-0000-0000-0000-000000000001',reason='     ')
    with pytest.raises(ValidationError):SuspendInstruction(expected_version_id='00000000-0000-0000-0000-000000000001',reason='Review needed',status='ACTIVE')
