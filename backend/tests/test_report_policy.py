from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from app.buyer_reports import ReportInput,AdoptInput,review_independent
from app.representatives import Nominate
from app.instruction_payload import BankDetails

BANK={'beneficiary_name':'Example Company','bank_name':'Example Bank','account_number':'0000012345','swift_bic':'DEMOBDDHXXX','country':'BD','currency':'USD'}


def test_structured_bank_data_requires_strings_and_preserves_leading_zeros():
    assert BankDetails(**BANK).account_number=='0000012345'
    for field,value in [('account_number',12345),('swift_bic','https://bad.example'),('country','Bangladesh'),('currency','BTC')]:
        with pytest.raises(ValidationError): BankDetails(**{**BANK,field:value})


def test_no_url_html_attachment_or_recipient_override_inputs():
    for extra in ('url','email_html','attachment','recipient_id','owner_id','initiator_id'):
        with pytest.raises(ValidationError): ReportInput(observed_version_id='x'*36,details=BANK,note='Suspicious details',**{extra:'untrusted'})
    with pytest.raises(ValidationError): AdoptInput(expected_current_version_id='x'*36,expected_latest_version_number=1,details=BANK)
    with pytest.raises(ValidationError): Nominate(candidate_membership_id='x'*36,expected_revision=0,justification='Evidence',contact_id='chosen')


def test_original_reporter_and_owner_adopter_cannot_independently_review():
    origin=SimpleNamespace(initiator_id='buyer-initiator',owner_authorized_by='owner-adopter')
    for user in ('buyer-initiator','owner-adopter'):
        with pytest.raises(HTTPException): review_independent(origin,user)
    review_independent(origin,'independent-verifier')
