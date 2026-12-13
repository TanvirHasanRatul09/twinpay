"""Organization-scoped notification history and immutable dispatch snapshots."""
import hashlib
import hmac
import json
from uuid import uuid4
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import Session
from app.auth import Actor, actor, mutation, database, require_role, require_step_up, lock_actor, audit
from app.config import get_settings
from app.security import cipher
from app.models import (NotificationOutbox, NotificationRecipient, SmsAttempt, NotificationDeliveryEvent,
    ChangeRequest, InstructionSuspension, Transaction, TransactionRevision, Attestation, Organization, PaymentInstruction, TrustedContact, InstructionAccessGrant, Relationship, AuditEvent, InboundSms, now)

router=APIRouter(prefix='/api/v1')
SMS_EVENTS={'COMPANY_CONFIRMATION_REQUESTED','INSTRUCTION_PROPOSED','INSTRUCTION_REJECTED','INSTRUCTION_ACTIVATED','INSTRUCTION_SUSPENDED','TRANSACTION_REVALIDATION_REQUIRED','SMS_INTEGRATION_TEST'}

def address_hash(address):
    key=get_settings().encryption_key
    if not key:raise RuntimeError('Private encryption key required')
    return hmac.new(key.get_secret_value().encode(),('sms:'+address).encode(),hashlib.sha256).hexdigest()

def recipient_address(recipient):
    value=json.loads(cipher().decrypt(recipient.encrypted_address.encode()))
    if value['organization_id']!=recipient.organization_id or value['contact_id']!=recipient.contact_id:
        raise ValueError('Recipient binding mismatch')
    from app.sms_adapter import normalize_address
    address=normalize_address(value['address'])
    if not hmac.compare_digest(address_hash(address),recipient.address_hash):raise ValueError('Recipient digest mismatch')
    return address

def template(event,reference):
    if event not in SMS_EVENTS:raise ValueError('Portal-only event')
    if event=='COMPANY_CONFIRMATION_REQUESTED':
        return f'TWINPAY: Company confirmation requested. Ref {reference}. Sign in to Confirm or Deny. SMS/replies: not verification.'
    labels={'INSTRUCTION_PROPOSED':'Payment instruction change requested','INSTRUCTION_REJECTED':'Payment instruction change rejected',
        'INSTRUCTION_ACTIVATED':'Payment instruction activated','INSTRUCTION_SUSPENDED':'Payment instruction suspended',
        'TRANSACTION_REVALIDATION_REQUIRED':'Transaction needs revalidation','SMS_INTEGRATION_TEST':'Integration test'}
    return f'TWINPAY: {labels[event]}. Ref {reference}. Sign in to review. SMS is an alert, not verification.'

def enqueue(db,event,organization_id,object_ref,event_key=None):
    settings=get_settings();instruction_id=None;transaction_id=None
    confirmation=None
    if event=='COMPANY_CONFIRMATION_REQUESTED':
        from app.models import CompanyConfirmationRequest
        confirmation=db.get(CompanyConfirmationRequest,object_ref)
        instruction_id=confirmation.instruction_id if confirmation else None
    if event.startswith('INSTRUCTION_'):
        model=InstructionSuspension if event=='INSTRUCTION_SUSPENDED' else ChangeRequest
        obj=db.get(model,object_ref)
        if obj:instruction_id=obj.instruction_id
    elif event.startswith('TRANSACTION_'):
        if event=='TRANSACTION_REVISED':
            obj=db.get(TransactionRevision,object_ref);transaction_id=obj.transaction_id if obj else None
        elif event=='TRANSACTION_ATTESTED':
            obj=db.get(Attestation,object_ref);transaction_id=obj.transaction_id if obj else None
        else:transaction_id=object_ref
        tx=db.get(Transaction,transaction_id) if transaction_id else None
        if tx:instruction_id=tx.instruction_id
    recipient=db.scalar(select(NotificationRecipient).where(NotificationRecipient.organization_id==organization_id,NotificationRecipient.active.is_(True)))
    if event=='COMPANY_CONFIRMATION_REQUESTED':
        recipient=db.scalar(select(NotificationRecipient).where(NotificationRecipient.organization_id==organization_id,NotificationRecipient.contact_id==confirmation.contact_id,NotificationRecipient.active.is_(True),NotificationRecipient.support_confirmed.is_(True))) if confirmation else None
    status='PENDING_INTEGRATION' if settings.applink_mode=='disabled' else 'QUEUED'
    if event not in SMS_EVENTS or (event=='COMPANY_CONFIRMATION_REQUESTED' and not recipient):status='PORTAL_ONLY'
    row=NotificationOutbox(event_key=event_key or event+':'+object_ref+':'+organization_id,event_type=event,organization_id=organization_id,
        object_ref=object_ref,status=status,transport_mode=settings.applink_mode,recipient_id=recipient.id if recipient else None,instruction_id=instruction_id,transaction_id=transaction_id)
    db.add(row)
    if status=='QUEUED' and event in SMS_EVENTS and settings.applink_mode in {'mock','live'}:
        db.flush()
        db.add(AuditEvent(organization_id=organization_id, actor_id=None, event='SMS_QUEUED', object_ref=row.id))
    return row

def dispatch_allowed(db,row):
    org=db.get(Organization,row.organization_id)
    if not org or not org.eligible:return False
    if row.event_type=='COMPANY_CONFIRMATION_REQUESTED':
        from app.confirmations import summary
        from app.models import CompanyConfirmationRequest
        request=db.get(CompanyConfirmationRequest,row.object_ref)
        recipient=db.get(NotificationRecipient,row.recipient_id) if row.recipient_id else None
        return bool(request and request.organization_id==row.organization_id and recipient and recipient.active and recipient.support_confirmed and recipient.organization_id==row.organization_id and recipient.contact_id==request.contact_id and summary(db,request)['status']=='PENDING')
    if row.event_type=='SMS_INTEGRATION_TEST':return True
    instruction=db.get(PaymentInstruction,row.instruction_id) if row.instruction_id else None
    if not instruction:return False
    owner=db.get(Organization,instruction.owner_id)
    if not owner or not owner.eligible:return False
    if row.organization_id==instruction.owner_id:return True
    tx=db.get(Transaction,row.transaction_id) if row.transaction_id else None
    if tx:
        if tx.buyer_id!=row.organization_id:return False
        from app.validation import notification_allowed
        return notification_allowed(db,tx,row.organization_id)
    return bool(db.scalar(select(InstructionAccessGrant.id).join(Relationship,Relationship.id==InstructionAccessGrant.relationship_id).where(
        InstructionAccessGrant.instruction_id==instruction.id,InstructionAccessGrant.grantee_id==row.organization_id,
        InstructionAccessGrant.active.is_(True),Relationship.active.is_(True),Relationship.exporter_id==instruction.owner_id,Relationship.buyer_id==row.organization_id)))

@router.get('/notifications')
def history(current: Actor=Depends(actor),db: Session=Depends(database)):
    rows=db.scalars(select(NotificationOutbox).where(NotificationOutbox.organization_id==current.organization.id).order_by(NotificationOutbox.created_at.desc()).limit(100)).all()
    return [{'id':r.id,'event':r.event_type,'object_ref':r.object_ref,'status':r.status,'mode':r.transport_mode,
        'attempts':r.attempts,'result_code':r.last_error_code,'created_at':r.created_at} for r in rows]

@router.get('/notifications/inbound')
def inbound_history(current: Actor=Depends(actor),db: Session=Depends(database)):
    require_role(current,{'reviewer'})
    # A sender is visible only while exactly one provisioned, active contact matches globally.
    matched=(select(NotificationRecipient.address_hash.label('address_hash'),
        func.count(NotificationRecipient.id).label('matches'))
        .join(TrustedContact,TrustedContact.id==NotificationRecipient.contact_id)
        .join(Organization,Organization.id==NotificationRecipient.organization_id)
        .where(NotificationRecipient.active.is_(True),NotificationRecipient.support_confirmed.is_(True),
            TrustedContact.active.is_(True),TrustedContact.organization_id==NotificationRecipient.organization_id,
            Organization.eligible.is_(True))
        .group_by(NotificationRecipient.address_hash).subquery())
    rows=db.execute(select(InboundSms,NotificationRecipient.masked_address)
        .join(matched,matched.c.address_hash==InboundSms.source_hash)
        .join(NotificationRecipient,NotificationRecipient.address_hash==InboundSms.source_hash)
        .join(TrustedContact,TrustedContact.id==NotificationRecipient.contact_id)
        .where(matched.c.matches==1,NotificationRecipient.organization_id==current.organization.id,
            NotificationRecipient.active.is_(True),NotificationRecipient.support_confirmed.is_(True),
            TrustedContact.active.is_(True),TrustedContact.organization_id==NotificationRecipient.organization_id)
        .order_by(InboundSms.received_at.desc(),InboundSms.id.desc()).limit(100)).all()
    return [{'id':row.id,'direction':'inbound','request_id':row.request_id,
        'source_masked':masked,'encoding':row.encoding,'received_at':row.received_at} for row,masked in rows]

@router.get('/notifications/integration')
def integration(current: Actor=Depends(actor)):
    s=get_settings();ready=False
    if s.applink_mode=='mock':ready=True
    elif s.applink_mode=='live':
        from app.sms_adapter import get_adapter, SmsConfigurationError
        try:get_adapter(s);ready=True
        except SmsConfigurationError:pass
    return {'mode':s.applink_mode,'configuration_ready':ready,'delivery_callback_enabled':s.applink_callback_enabled,
        'sms_is_verification':False}

@router.get('/notifications/{notification_id}/events')
def events(notification_id: str,current: Actor=Depends(actor),db: Session=Depends(database)):
    row=db.get(NotificationOutbox,notification_id)
    if not row or row.organization_id!=current.organization.id:raise HTTPException(404,'Notification not found')
    attempts=db.scalars(select(SmsAttempt).where(SmsAttempt.notification_id==row.id).order_by(SmsAttempt.number)).all()
    deliveries=db.scalars(select(NotificationDeliveryEvent).where(NotificationDeliveryEvent.notification_id==row.id).order_by(NotificationDeliveryEvent.created_at)).all()
    return {'attempts':[{'number':a.number,'mode':a.mode,'status':a.status,'result_code':a.result_code,'created_at':a.created_at,'finished_at':a.finished_at,'provider_request_id':a.provider_request_id,'provider_message_id':a.provider_message_id} for a in attempts],
        'delivery_events':[{'status':e.status,'provider_timestamp':e.provider_timestamp,'created_at':e.created_at} for e in deliveries]}

@router.post('/notifications/test')
def test_notification(current: Actor=Depends(mutation),db: Session=Depends(database)):
    current=lock_actor(db,current);require_role(current,{'reviewer'});require_step_up(current)
    s=get_settings()
    if s.applink_mode=='disabled':raise HTTPException(409,'SMS integration is disabled')
    previous=db.scalar(select(NotificationOutbox.id).where(NotificationOutbox.organization_id==current.organization.id,
        NotificationOutbox.event_type=='SMS_INTEGRATION_TEST',NotificationOutbox.created_at>now()-timedelta(minutes=5)))
    if previous:raise HTTPException(429,'Wait five minutes before another test')
    row=enqueue(db,'SMS_INTEGRATION_TEST',current.organization.id,str(uuid4()));db.flush()
    audit(db,current,'SMS_TEST_QUEUED',row.id);db.commit()
    return {'id':row.id,'status':row.status,'mode':row.transport_mode}
