"""Canonical content binding, with record-bound authenticated encryption."""
import hashlib
import hmac
import json
import unicodedata
from typing import Literal
from cryptography.fernet import InvalidToken
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.security import cipher

SCHEMA='twinpay.bank-details.v1'

class BankDetails(BaseModel):
    model_config=ConfigDict(extra='forbid')
    beneficiary_name: str = Field(min_length=2,max_length=160)
    bank_name: str = Field(min_length=2,max_length=160)
    account_number: str = Field(min_length=3,max_length=64,pattern=r'^[A-Z0-9][A-Z0-9 ./-]+$')
    swift_bic: str = Field(pattern=r'^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$')
    country: str = Field(pattern=r'^[A-Z]{2}$')
    currency: Literal['USD','EUR','GBP','BDT']

    @field_validator('*',mode='before')
    @classmethod
    def normalize(cls,value,info):
        if not isinstance(value,str): raise ValueError('Text required')
        if any(unicodedata.category(c).startswith('C') for c in value):
            raise ValueError('Hidden/control characters are not allowed')
        value=' '.join(unicodedata.normalize('NFC',value).split())
        if info.field_name in ('account_number','swift_bic','country','currency'): value=value.upper()
        return value

    def canonical(self):
        return json.dumps({'schema':SCHEMA,'details':self.model_dump()},sort_keys=True,separators=(',',':'),ensure_ascii=False)

    def fingerprint(self):
        return hashlib.sha256(self.canonical().encode('utf-8')).hexdigest()

def encrypt_details(details: BankDetails,instruction_id: str,version_id: str):
    envelope={'instruction_id':instruction_id,'version_id':version_id,'canonical':details.canonical()}
    return cipher().encrypt(json.dumps(envelope,sort_keys=True).encode()).decode()

def decrypt_details(version):
    try:
        envelope=json.loads(cipher().decrypt(version.encrypted_payload.encode()).decode())
        if envelope['instruction_id'] != version.instruction_id or envelope['version_id'] != version.id: raise ValueError('Record mismatch')
        content=json.loads(envelope['canonical'])
        if content['schema'] != SCHEMA or version.canonical_schema != SCHEMA: raise ValueError('Schema mismatch')
        details=BankDetails.model_validate(content['details'])
        if not hmac.compare_digest(details.fingerprint(),version.fingerprint): raise ValueError('Fingerprint mismatch')
        return details
    except (InvalidToken,ValueError,KeyError,TypeError) as exc:
        raise ValueError('Instruction payload integrity check failed') from exc

def field_diff(before: BankDetails | None,after: BankDetails):
    previous=before.model_dump() if before else {}
    return [{'field':key,'before':previous.get(key),'after':value} for key,value in after.model_dump().items() if previous.get(key)!=value]
