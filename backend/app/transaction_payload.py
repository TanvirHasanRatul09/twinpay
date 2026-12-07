"""Exact transaction content binding. Payment-validation engine is a later module."""
from decimal import Decimal
import hashlib
import hmac
import json
import re
import unicodedata
from typing import Literal
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field,field_validator

SCHEMA='twinpay.transaction-revision.v1'

class TransactionDetails(BaseModel):
    model_config=ConfigDict(extra='forbid')
    invoice: str=Field(min_length=1,max_length=80)
    amount: Decimal=Field(gt=0,max_digits=18,decimal_places=2)
    currency: Literal['USD','EUR','GBP','BDT']
    instruction_version_id: UUID

    @field_validator('invoice',mode='before')
    @classmethod
    def invoice_text(cls,value):
        if not isinstance(value,str) or any(unicodedata.category(c).startswith('C') for c in value):raise ValueError('Invoice must be printable text')
        return ' '.join(unicodedata.normalize('NFC',value).split())

    @field_validator('amount',mode='before')
    @classmethod
    def exact_amount(cls,value):
        if not isinstance(value,str) or not re.fullmatch(r'(0|[1-9][0-9]{0,15})(\.[0-9]{1,2})?',value):
            raise ValueError('Amount must be an exact decimal string, with up to two decimal places')
        return value

class CreateTransaction(TransactionDetails):
    buyer_id: UUID
    instruction_id: UUID
    client_request_id: UUID

class ReviseTransaction(TransactionDetails):
    expected_revision_id: UUID

class ConfirmRevision(BaseModel):
    model_config=ConfigDict(extra='forbid')
    revision_id: UUID
    fingerprint: str=Field(pattern=r'^[0-9a-f]{64}$')

class CancelTransaction(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_revision_id: UUID


def canonical_revision(transaction_id,number,exporter_id,buyer_id,invoice,amount,currency,instruction_id,instruction_version_id,instruction_fingerprint):
    return json.dumps({'schema':SCHEMA,'transaction_id':transaction_id,'revision':number,'exporter_id':exporter_id,'buyer_id':buyer_id,
        'invoice':invoice,'amount':format(Decimal(amount),'.2f'),'currency':currency,'instruction_id':instruction_id,
        'instruction_version_id':instruction_version_id,'instruction_fingerprint':instruction_fingerprint},sort_keys=True,separators=(',',':'),ensure_ascii=False)


def revision_fingerprint(transaction,revision):
    return hashlib.sha256(canonical_revision(transaction.id,revision.number,transaction.exporter_id,transaction.buyer_id,revision.invoice,revision.amount,revision.currency,
        revision.instruction_id,revision.instruction_version_id,revision.instruction_fingerprint).encode('utf-8')).hexdigest()


def require_exact_revision(transaction,revision,submitted_revision_id,submitted_fingerprint):
    if transaction.current_revision_id!=str(submitted_revision_id) or revision.id!=str(submitted_revision_id):
        raise HTTPException(409,'Transaction revision changed; refresh and review the exact current revision')
    if not hmac.compare_digest(revision.fingerprint,submitted_fingerprint):
        raise HTTPException(409,'Confirmation fingerprint does not match the reviewed transaction')


def confirmation_state(status,is_current,current_instruction_id,bound_instruction_id,version_status,confirmed,exporter_id,buyer_id):
    if not is_current:return 'HISTORICAL_REVISION'
    if status!='OPEN':return 'NOT_OPEN'
    if current_instruction_id!=bound_instruction_id:return 'INSTRUCTION_CHANGED'
    if version_status!='ACTIVE':return 'INSTRUCTION_UNAVAILABLE'
    if set(confirmed)=={exporter_id,buyer_id}:return 'DUAL_CONFIRMED'
    return 'PENDING_CONFIRMATION'
