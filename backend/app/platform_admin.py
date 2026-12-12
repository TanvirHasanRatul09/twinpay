"""Owner-only, explicit platform-authority provisioning. Never grants a company role."""
import argparse
from sqlalchemy import select,delete
from sqlalchemy.orm import Session
from app.config import get_settings
from app.db import build_engine
from app.models import User,Membership,SessionRecord,PlatformAuthority,GovernanceEvent
from app.email_identity import normalize_email


def change_authority(db,user_id,enabled,reason):
    if not 3<=len(reason.strip())<=500: raise ValueError('A bounded administrative reason is required')
    user=db.scalar(select(User).where(User.id==user_id).with_for_update().execution_options(populate_existing=True))
    if not user: raise ValueError('Existing account required')
    member=db.scalar(select(Membership).where(Membership.user_id==user_id).with_for_update())
    if enabled and (not user.active or user.demo_compat or not user.email_verified_at or not user.totp_encrypted or (member and member.active)):
        raise ValueError('A verified MFA-enabled real account without an active company membership is required')
    authority=db.get(PlatformAuthority,user_id,populate_existing=True)
    if authority and authority.active==enabled: raise ValueError('Authority is unchanged')
    if not authority:
        if not enabled: raise ValueError('No platform authority exists')
        authority=PlatformAuthority(user_id=user.id,active=True);db.add(authority)
    else:
        authority.active=enabled;authority.auth_revision+=1
    user.auth_revision+=1
    db.execute(delete(SessionRecord).where(SessionRecord.user_id==user.id))
    db.add(GovernanceEvent(actor_id=None,subject_id=user.id,event='PLATFORM_AUTHORITY_GRANTED' if enabled else 'PLATFORM_AUTHORITY_REVOKED',
                           object_ref=user.id,reason=reason.strip(),details={'enabled':enabled,'user_revision':user.auth_revision}))
    db.commit()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['grant','revoke'])
    parser.add_argument('--email',required=True)
    parser.add_argument('--reason',required=True)
    args=parser.parse_args()
    try:
        email=normalize_email(args.email)
        settings=get_settings()
        if not settings.migration_database_url: raise ValueError('Owner connection must be configured privately')
        with Session(build_engine(settings.migration_database_url.get_secret_value())) as db:
            user_id=db.scalar(select(User.id).where(User.email==email))
            change_authority(db,user_id,args.action=='grant',args.reason)
    except Exception:
        parser.exit(1,'Platform authority change failed. Check private owner configuration, eligibility and current state. No credentials displayed.\n')
    print('Platform authority changed; existing sessions revoked. No company membership or payment role was granted.')

if __name__=='__main__': main()
