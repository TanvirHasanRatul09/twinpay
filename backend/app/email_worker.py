"""Explicit email worker. No email is sent merely by starting the API."""
import argparse
import smtplib
import ssl
from datetime import timedelta
from email.message import EmailMessage
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.db import get_engine
from app.models import EmailVerification, User, now
from app.security import cipher

def deliver(recipient, url):
    settings=get_settings()
    if settings.email_mode=='development': return 'development_suppressed'
    if settings.email_mode!='smtp': raise RuntimeError('Email disabled')
    message=EmailMessage()
    message['From']=settings.email_from; message['To']=recipient
    message['Subject']='Verify your TWINPAY email'
    message.set_content('Confirm your email by opening this link, then pressing Verify email: '+url)
    with smtplib.SMTP(settings.email_smtp_host,settings.email_smtp_port,timeout=15) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        if settings.email_smtp_username:
            smtp.login(settings.email_smtp_username,settings.email_smtp_password.get_secret_value() if settings.email_smtp_password else '')
        refused=smtp.send_message(message)
        if refused: raise RuntimeError('Recipient rejected')
    return 'provider_accepted'

def process_one(engine):
    # Locks bound concurrency and serialize resend/redeem with delivery. SMTP may
    # accept before a crash/commit: retry can duplicate mail, never verification.
    with Session(engine) as db:
        user=db.scalar(select(User).join(EmailVerification,EmailVerification.user_id==User.id)
            .where(EmailVerification.delivery_status=='queued', EmailVerification.next_attempt_at<=now())
            .order_by(EmailVerification.next_attempt_at).with_for_update(of=User,skip_locked=True).limit(1))
        if not user: return False
        row=db.get(EmailVerification,user.id,populate_existing=True)
        if row.expires_at<=now() or user.email_verified_at or not user.active:
            row.encrypted_message=None; row.delivery_status='expired'; db.commit(); return True
        row.attempts+=1
        try:
            url=cipher().decrypt(row.encrypted_message.encode()).decode()
            row.delivery_status=deliver(user.email,url)
            row.encrypted_message=None
        except Exception:
            # Never persist/log provider exceptions, URLs, message bodies or credentials.
            row.delivery_status='failed' if row.attempts>=3 else 'queued'
            row.next_attempt_at=now()+timedelta(minutes=5)
            if row.delivery_status=='failed': row.encrypted_message=None
        db.commit()
        return True

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once',action='store_true',required=True)
    parser.add_argument('--allow-live-email',action='store_true')
    args=parser.parse_args()
    try:
        settings=get_settings()
        if settings.email_mode=='disabled': parser.exit(1,'Email mode is disabled. No email sent.\n')
        if settings.email_mode=='smtp' and not args.allow_live_email: parser.exit(1,'SMTP requires explicit --allow-live-email.\n')
        if settings.email_mode=='development': print('DEVELOPMENT: delivery suppressed; no mailbox verification implied.')
        process_one(get_engine())
    except KeyboardInterrupt:return
    except Exception:
        parser.exit(1,'Email worker unavailable. Check migrations and private configuration. No sensitive details displayed.\n')

if __name__=='__main__': main()
