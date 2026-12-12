"""Owner-only established contact bootstrap/revocation. No replacement or address editing."""
import argparse
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.db import build_engine
from app.auth import lock_organizations
from app.models import Organization,TrustedContact,GovernanceEvent


def provision(db,organization_id,label,reference):
    if not 2<=len(label.strip())<=120 or not 3<=len(reference.strip())<=500: raise ValueError('Bounded label/reference required')
    lock_organizations(db,[organization_id])
    if not db.get(Organization,organization_id): raise ValueError('Existing organization required')
    if db.scalar(select(TrustedContact.id).where(TrustedContact.organization_id==organization_id)): raise ValueError('Existing contact preserved; replacement unavailable')
    contact=TrustedContact(organization_id=organization_id,label=label.strip(),channel='ESTABLISHED_OFFLINE_CONTACT')
    db.add(contact);db.flush()
    db.add(GovernanceEvent(actor_id=None,organization_id=organization_id,event='ESTABLISHED_CONTACT_PROVISIONED',object_ref=contact.id,reason=reference.strip()))
    db.commit()


def revoke(db,organization_id,reference):
    if not 3<=len(reference.strip())<=500: raise ValueError('Bounded reference required')
    lock_organizations(db,[organization_id])
    contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==organization_id).with_for_update())
    if not contact or not contact.active: raise ValueError('Contact unavailable or already revoked')
    contact.active=False;contact.auth_revision+=1
    db.add(GovernanceEvent(actor_id=None,organization_id=organization_id,event='ESTABLISHED_CONTACT_REVOKED',object_ref=contact.id,reason=reference.strip()))
    db.commit()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['provision','revoke']);parser.add_argument('--organization',required=True)
    parser.add_argument('--label');parser.add_argument('--reference',required=True)
    args=parser.parse_args()
    try:
        settings=get_settings()
        if not settings.migration_database_url: raise ValueError('Owner configuration required')
        with Session(build_engine(settings.migration_database_url.get_secret_value())) as db:
            if args.action=='provision': provision(db,args.organization,args.label or '',args.reference)
            else: revoke(db,args.organization,args.reference)
    except Exception: parser.exit(1,'Contact administration failed. Verify owner access, existing state and independent establishment evidence; no credentials displayed.\n')
    print('Established contact administration recorded. No replacement, delivery or bank-ownership verification performed.')

if __name__=='__main__': main()
