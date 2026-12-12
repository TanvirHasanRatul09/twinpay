"""Durable SMS outbox. --check never consumes or sends; --once processes at most one row."""
import argparse
import time
from datetime import timedelta
from uuid import uuid4
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from app.db import get_engine
from app.config import get_settings
from app.models import NotificationOutbox, NotificationRecipient, SmsAttempt, TrustedContact, AuditEvent, now
from app.notifications import dispatch_allowed, recipient_address, template, SMS_EVENTS
from app.sms_adapter import get_adapter, SmsResult, SmsConfigurationError

def process_once(engine,settings,adapter=None):
    # Validate before consuming anything. A mode change never promotes old rows to live.
    if settings.applink_mode=='disabled':raise SmsConfigurationError('SMS integration is disabled')
    adapter=adapter or get_adapter(settings)
    with Session(engine) as db:
        expired=db.scalars(select(NotificationOutbox).where(NotificationOutbox.status=='PROCESSING',
            NotificationOutbox.claimed_at<now()-timedelta(seconds=settings.applink_timeout_seconds+60)).with_for_update(skip_locked=True)).all()
        for old in expired:
            attempt=db.get(SmsAttempt,old.lease_id)
            old.status='UNKNOWN';old.last_error_code='WORKER_INTERRUPTED_OUTCOME_UNCERTAIN'
            if attempt and attempt.status=='STARTED':attempt.status='UNKNOWN';attempt.result_code=old.last_error_code;attempt.finished_at=now()
            db.add(AuditEvent(organization_id=old.organization_id,actor_id=None,event='SMS_OUTCOME_UNKNOWN',object_ref=old.id))
        db.commit()
        row=db.scalar(select(NotificationOutbox).where(NotificationOutbox.transport_mode==settings.applink_mode,
            NotificationOutbox.status.in_(['QUEUED','RETRY_WAIT']),NotificationOutbox.next_attempt_at<=now())
            .order_by(NotificationOutbox.created_at,NotificationOutbox.id).limit(1).with_for_update(skip_locked=True))
        if not row:return False
        recipient=db.get(NotificationRecipient,row.recipient_id) if row.recipient_id else None
        reason=None;address='mock'
        if row.event_type not in SMS_EVENTS or not dispatch_allowed(db,row):reason='ACCESS_OR_EVENT_NOT_ELIGIBLE'
        if settings.applink_mode=='live':
            contact=db.get(TrustedContact,recipient.contact_id) if recipient else None
            if not recipient or not recipient.active or not recipient.support_confirmed or recipient.organization_id!=row.organization_id or not contact or not contact.active or contact.organization_id!=row.organization_id:
                reason='ESTABLISHED_RECIPIENT_REQUIRED'
            elif not reason:
                try:address=recipient_address(recipient)
                except Exception:reason='RECIPIENT_INTEGRITY_FAILED'
        if reason:
            row.status='PORTAL_ONLY';row.last_error_code=reason
            db.add(AuditEvent(organization_id=row.organization_id,actor_id=None,event='SMS_PORTAL_ONLY',object_ref=row.id))
            db.commit();return True
        if row.attempts>=settings.applink_max_attempts:
            row.status='FAILED';row.last_error_code='ATTEMPT_LIMIT'
            db.add(AuditEvent(organization_id=row.organization_id,actor_id=None,event='SMS_FAILED',object_ref=row.id))
            db.commit();return True
        message=template(row.event_type,row.object_ref)
        lease=str(uuid4());row.attempts+=1;row.lease_id=lease;row.claimed_at=now();row.status='PROCESSING'
        attempt=SmsAttempt(id=lease,notification_id=row.id,number=row.attempts,mode=settings.applink_mode,
            destination_hash=recipient.address_hash if recipient and settings.applink_mode=='live' else None)
        db.add(attempt);row_id=row.id;db.commit()
    # Network I/O outside the database transaction; interrupted sends are never retried automatically.
    try:result=adapter.send(address,message)
    except Exception:result=SmsResult('UNKNOWN','ADAPTER_OUTCOME_UNCERTAIN')
    with Session(engine) as db:
        row=db.scalar(select(NotificationOutbox).where(NotificationOutbox.id==row_id).with_for_update())
        if row.status!='PROCESSING' or row.lease_id!=lease:return True
        attempt=db.get(SmsAttempt,lease)
        status=result.status
        if status=='RETRY_WAIT' and row.attempts>=settings.applink_max_attempts:status='FAILED'
        row.status=status;row.last_error_code=result.code
        if status=='RETRY_WAIT':row.next_attempt_at=now()+timedelta(seconds=min(300,15*2**(row.attempts-1)))
        attempt.status=status;attempt.result_code=result.code;attempt.provider_request_id=result.request_id;attempt.provider_message_id=result.message_id;attempt.finished_at=now()
        event={'MOCK_ACCEPTED':'SMS_SIMULATED','API_ACCEPTED':'SMS_API_ACCEPTED','FAILED':'SMS_FAILED','UNKNOWN':'SMS_OUTCOME_UNKNOWN',
            'RETRY_WAIT':'SMS_RETRY_SCHEDULED','PORTAL_ONLY':'SMS_PORTAL_ONLY'}.get(status)
        if event:db.add(AuditEvent(organization_id=row.organization_id,actor_id=None,event=event,object_ref=row.id))
        db.commit()
    return True

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group();group.add_argument('--check',action='store_true');group.add_argument('--once',action='store_true')
    args=parser.parse_args()
    try:
        engine=get_engine()
        if args.check:
            with engine.connect() as connection:connection.execute(text('SELECT 1'))
            print('Worker database connection OK. No notifications processed or sent.');return
        settings=get_settings();adapter=get_adapter(settings)
        while True:
            processed=process_once(engine,settings,adapter)
            if args.once:
                print('One notification processed.' if processed else 'No matching queued notifications.');return
            if not processed:time.sleep(2)
    except SmsConfigurationError as error:parser.exit(1,str(error)+'\n')
    except KeyboardInterrupt:return
    except Exception:parser.exit(1,'Worker unavailable. Check migrations and private configuration. No sensitive details displayed.\n')

if __name__=='__main__':main()
