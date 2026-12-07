import base64
from types import SimpleNamespace
from copy import deepcopy
import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError
from app.config import Settings
from app.instruction_payload import BankDetails,encrypt_details,decrypt_details,field_diff,SCHEMA

SYNTHETIC={'beneficiary_name':'Bengal Export Ltd.','bank_name':'Demo Bank','account_number':'DEMO-0004821','swift_bic':'DEMOBDDHXXX','country':'BD','currency':'USD'}

@pytest.fixture
def encryption(monkeypatch):
    settings=Settings(_env_file=None,encryption_key=Fernet.generate_key().decode())
    monkeypatch.setattr('app.security.get_settings',lambda:settings)
    return settings

def test_canonical_content_hash_is_normalized_and_sensitive_to_changes():
    first=BankDetails(**SYNTHETIC)
    second=BankDetails(**{**dict(reversed(list(SYNTHETIC.items()))),'bank_name':'  Demo   Bank  ','swift_bic':'demobddhxxx','currency':'usd'})
    assert first.canonical()==second.canonical()
    assert first.fingerprint()==second.fingerprint()
    for key in SYNTHETIC:
        changed={**SYNTHETIC,key:{'beneficiary_name':'Other Exporter','bank_name':'Other Bank','account_number':'DEMO-0009037','swift_bic':'DEMXBDDHXXX','country':'GB','currency':'GBP'}[key]}
        assert BankDetails(**changed).fingerprint()!=first.fingerprint()

def test_record_bound_encryption_and_integrity(encryption):
    details=BankDetails(**SYNTHETIC)
    encrypted=encrypt_details(details,'instruction','version')
    assert encrypted!=encrypt_details(details,'instruction','version')
    assert SYNTHETIC['account_number'] not in encrypted
    version=SimpleNamespace(id='version',instruction_id='instruction',encrypted_payload=encrypted,fingerprint=details.fingerprint(),canonical_schema=SCHEMA)
    assert decrypt_details(version)==details
    for field,value in [('id','other'),('instruction_id','other'),('fingerprint','0'*64),('canonical_schema','unknown')]:
        altered=deepcopy(version);setattr(altered,field,value)
        with pytest.raises(ValueError):decrypt_details(altered)
    version.encrypted_payload=encrypted[:-5]+'xxxxx'
    with pytest.raises(ValueError):decrypt_details(version)

def test_diffs_identify_exact_changed_fields():
    before=BankDetails(**SYNTHETIC)
    after=BankDetails(**{**SYNTHETIC,'bank_name':'Another Demo Bank','account_number':'DEMO-0009037'})
    changes=field_diff(before,after)
    assert {c['field'] for c in changes}=={'bank_name','account_number'}
    assert len(field_diff(None,before))==6
    assert field_diff(before,before)==[]

@pytest.mark.parametrize('overrides',[{'country':'Bangladesh'},{'currency':'ZZZ'},{'swift_bic':'invalid'},{'account_number':1234},{'bank_name':'Demo\u200bBank'},{'bank_name':'\nDemo Bank'},{'status':'ACTIVE'}])
def test_invalid_or_hidden_values_are_rejected(overrides):
    with pytest.raises(ValidationError):BankDetails(**{**SYNTHETIC,**overrides})
