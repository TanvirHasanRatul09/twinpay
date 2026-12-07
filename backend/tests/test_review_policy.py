from types import SimpleNamespace as Obj
import pytest
from fastapi import HTTPException
from app.review_policy import evidence_authorized,distinct_reviewers,exact_fingerprint,current_base
from app.reviews import DecisionInput,VerificationInput

def test_requester_verifier_approver_must_be_distinct():
    distinct_reviewers('r','v','a')
    for ids in [('r','r',None),('r','v','r'),('r','v','v')]:
        with pytest.raises(HTTPException) as exc:distinct_reviewers(*ids)
        assert exc.value.status_code==403

def test_revoked_or_restored_evidence_never_becomes_current_again():
    user=Obj(id='u',active=True,auth_revision=1)
    member=Obj(user_id='u',organization_id='owner',active=True,role='verifier',auth_revision=1)
    assert evidence_authorized(user,member,'owner','verifier',1,1)
    member.active=False;member.auth_revision=2
    assert not evidence_authorized(user,member,'owner','verifier',1,1)
    member.active=True;member.auth_revision=3
    assert not evidence_authorized(user,member,'owner','verifier',1,1)
    assert evidence_authorized(user,member,'owner','verifier',1,3)
    assert not evidence_authorized(user,member,'another','verifier',1,3)
    assert not evidence_authorized(user,member,'owner','approver',1,3)

def test_exact_fingerprint_and_stale_base_checks():
    exact_fingerprint('a'*64,'a'*64)
    with pytest.raises(HTTPException):exact_fingerprint('b'*64,'a'*64)
    current_base(Obj(current_version_id=None),Obj(base_version_id=None))
    with pytest.raises(HTTPException):current_base(Obj(current_version_id='v2'),Obj(base_version_id='v1'))

def test_review_input_rejects_hidden_authority_or_blank_reasons():
    from pydantic import ValidationError
    with pytest.raises(ValidationError):DecisionInput(fingerprint='a'*64,decision='APPROVE',reason='     ')
    with pytest.raises(ValidationError):VerificationInput(fingerprint='a'*64,method='SIMULATED_INDEPENDENT_REVIEW',outcome='PASS',evidence_reference='     ')
    with pytest.raises(ValidationError):DecisionInput(fingerprint='a'*64,decision='APPROVE',reason='Review approved',approver_id='spoofed')
