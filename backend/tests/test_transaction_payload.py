from decimal import Decimal
from types import SimpleNamespace as Obj
from uuid import uuid4
import json
import pytest
from pydantic import ValidationError
from fastapi import HTTPException
from app.transaction_payload import TransactionDetails,CreateTransaction,ConfirmRevision,canonical_revision,revision_fingerprint,require_exact_revision,confirmation_state

VERSION='00000000-0000-0000-0000-000000000001'

def body(**values):return {'invoice':'INV-2026-001','amount':'25000.00','currency':'USD','instruction_version_id':VERSION,**values}

def test_amount_is_exact_decimal_and_invoice_is_normalized():
    data=TransactionDetails(**body(invoice='  INV-2026-001  ',amount='9007199254740993.01'))
    assert data.amount==Decimal('9007199254740993.01')
    assert data.invoice=='INV-2026-001'
    encoded=canonical_revision('t',1,'e','b',data.invoice,data.amount,data.currency,'i',VERSION,'a'*64)
    assert json.loads(encoded)['amount']=='9007199254740993.01'

@pytest.mark.parametrize('value',[1.5,10,'0','-1','1e3','1.001','NaN','Infinity','01.00','99999999999999999.99'])
def test_invalid_or_inexact_amounts_rejected(value):
    with pytest.raises(ValidationError):TransactionDetails(**body(amount=value))

@pytest.mark.parametrize('extra',[{'invoice':'   '},{'invoice':'INV\u200b001'},{'currency':'ZZZ'},{'instruction_version_id':'not-a-uuid'},{'status':'CLOSED'},{'actor_id':'spoofed'}])
def test_invalid_or_spoofed_transaction_input_rejected(extra):
    with pytest.raises(ValidationError):TransactionDetails(**body(**extra))

def test_fingerprint_binds_parties_revision_invoice_amount_and_instruction():
    transaction=Obj(id='t',exporter_id='exporter',buyer_id='buyer')
    values={'id':'r','transaction_id':'t','number':1,'invoice':'INV-1','amount':Decimal('25000.00'),'currency':'USD','instruction_id':'i','instruction_version_id':VERSION,'instruction_fingerprint':'a'*64}
    original=revision_fingerprint(transaction,Obj(**values))
    for name,value in [('number',2),('invoice','INV-2'),('amount',Decimal('25000.01')),('currency','GBP'),('instruction_id','other'),('instruction_version_id',str(uuid4())),('instruction_fingerprint','b'*64)]:
        assert revision_fingerprint(transaction,Obj(**{**values,name:value}))!=original
    assert revision_fingerprint(Obj(id='t',exporter_id='another',buyer_id='buyer'),Obj(**values))!=original
    assert revision_fingerprint(Obj(id='t',exporter_id='exporter',buyer_id='another'),Obj(**values))!=original

def test_one_party_never_counts_as_dual_confirmation():
    args=('OPEN',True,'v1','v1','ACTIVE')
    assert confirmation_state(*args,set(),'e','b')=='PENDING_CONFIRMATION'
    assert confirmation_state(*args,{'e'},'e','b')=='PENDING_CONFIRMATION'
    assert confirmation_state(*args,{'b'},'e','b')=='PENDING_CONFIRMATION'
    assert confirmation_state(*args,{'e','b'},'e','b')=='DUAL_CONFIRMED'
    assert confirmation_state('OPEN',True,'v2','v1','SUPERSEDED',{'e','b'},'e','b')=='INSTRUCTION_CHANGED'
    assert confirmation_state('OPEN',False,'v1','v1','ACTIVE',{'e','b'},'e','b')=='HISTORICAL_REVISION'
    assert confirmation_state('CANCELLED',True,'v1','v1','ACTIVE',{'e','b'},'e','b')=='NOT_OPEN'
    assert confirmation_state('OPEN',True,'v1','v1','SUSPENDED',{'e','b'},'e','b')=='INSTRUCTION_UNAVAILABLE'

def test_confirmation_rejects_stale_revision_and_wrong_fingerprint():
    transaction=Obj(current_revision_id='r2')
    revision=Obj(id='r2',fingerprint='a'*64)
    require_exact_revision(transaction,revision,'r2','a'*64)
    with pytest.raises(HTTPException):require_exact_revision(transaction,revision,'r1','a'*64)
    with pytest.raises(HTTPException):require_exact_revision(transaction,revision,'r2','b'*64)
