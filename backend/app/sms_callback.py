"""Optional delivery receipts. Enable only after provider peer networks are confirmed."""
import hashlib
import hmac
from ipaddress import ip_address, ip_network
from fastapi import APIRouter, Request, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.auth import database
from app.config import get_settings
from app.models import SmsAttempt, NotificationOutbox, NotificationDeliveryEvent, AuditEvent
from app.notifications import address_hash
from app.sms_adapter import normalize_address

router=APIRouter(prefix='/api/v1')

class Receipt(BaseModel):
    model_config=ConfigDict(extra='forbid')
    destinationAddress: str=Field(max_length=30)
    timeStamp: str=Field(pattern=r'^[0-9T:Z+. -]{1,20}$')
    requestId: str=Field(pattern=r'^[A-Za-z0-9_.:-]{1,120}$')
    deliveryStatus: Literal['DELIVERED','EXPIRED','DELETED','UNDELIVERABLE','ACCEPTED','UNKNOWN','REJECTED']

def trusted_peer(peer,settings,token):
    if not settings.applink_callback_enabled:return False
    try:
        networks=[ip_network(v.strip()) for v in settings.applink_callback_cidrs.split(',') if v.strip()]
        if not networks or not any(ip_address(peer) in network for network in networks):return False
    except ValueError:return False
    secret=settings.applink_callback_token
    return not secret or hmac.compare_digest(secret.get_secret_value(),token or '')

def delivery_state(current,incoming):
    if current=='DELIVERED' or incoming=='DELIVERED':return 'DELIVERED'
    if current in {'EXPIRED','DELETED','UNDELIVERABLE','REJECTED'}:return current
    if incoming in {'EXPIRED','DELETED','UNDELIVERABLE','REJECTED'}:return incoming
    return current # ACCEPTED and UNKNOWN never prove delivery or regress API acceptance.

@router.post('/applink/delivery')
def delivery(receipt: Receipt,request: Request,db: Session=Depends(database)):
    settings=get_settings()
    if not trusted_peer(request.client.host if request.client else '',settings,request.headers.get('X-Applink-Callback-Token')):
        raise HTTPException(403,'Delivery callback not enabled or trusted')
    try:destination=address_hash(normalize_address(receipt.destinationAddress))
    except ValueError:raise HTTPException(422,'Invalid destination')
    column=SmsAttempt.provider_message_id if settings.applink_delivery_correlation=='message_id' else SmsAttempt.provider_request_id
    matches=db.scalars(select(SmsAttempt).where(column==receipt.requestId,SmsAttempt.destination_hash==destination,
        SmsAttempt.mode=='live',SmsAttempt.status=='API_ACCEPTED').limit(2)).all()
    if len(matches)!=1:raise HTTPException(503,'Receipt cannot yet be correlated')
    attempt=matches[0]
    row=db.scalar(select(NotificationOutbox).where(NotificationOutbox.id==attempt.notification_id).with_for_update())
    key=hashlib.sha256((attempt.id+'|'+receipt.timeStamp+'|'+receipt.deliveryStatus).encode()).hexdigest()
    if not db.scalar(select(NotificationDeliveryEvent.id).where(NotificationDeliveryEvent.event_key==key)):
        db.add(NotificationDeliveryEvent(notification_id=row.id,attempt_id=attempt.id,event_key=key,status=receipt.deliveryStatus,provider_timestamp=receipt.timeStamp))
        old_status=row.status
        row.status=delivery_state(row.status,receipt.deliveryStatus)
        if row.status!=old_status:
            event='SMS_DELIVERED' if row.status=='DELIVERED' else 'SMS_DELIVERY_FAILED' if row.status in {'EXPIRED','DELETED','UNDELIVERABLE','REJECTED'} else None
            if event:db.add(AuditEvent(organization_id=row.organization_id,actor_id=None,event=event,object_ref=row.id))
    db.commit();return {'status':'recorded'}
