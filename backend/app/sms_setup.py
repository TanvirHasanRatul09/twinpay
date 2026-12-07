"""Provision one established recipient from private configuration, without displaying it."""
import argparse
import json
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.db import build_engine
from app.models import Organization, TrustedContact, NotificationRecipient
from app.notifications import address_hash
from app.security import cipher
from app.sms_adapter import normalize_address, allowed_addresses

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--organization',required=True)
    parser.add_argument('--confirmed-established-contact',action='store_true',required=True)
    parser.add_argument('--supported',action='store_true',required=True)
    args=parser.parse_args();s=get_settings()
    try:
        if not s.migration_database_url:raise ValueError()
        mapping=json.loads(s.applink_recipient_map.get_secret_value())
        address=normalize_address(mapping[args.organization])
        if address not in allowed_addresses(s):raise ValueError()
        with Session(build_engine(s.migration_database_url.get_secret_value())) as db:
            org=db.get(Organization,args.organization)
            contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==args.organization))
            if not org or not org.eligible or not contact:raise ValueError()
            if db.scalar(select(NotificationRecipient.id).where(NotificationRecipient.organization_id==org.id)):
                parser.exit(1,'Recipient already provisioned. Replacement requires independent contact review.\n')
            envelope=json.dumps({'organization_id':org.id,'contact_id':contact.id,'address':address})
            db.add(NotificationRecipient(organization_id=org.id,contact_id=contact.id,encrypted_address=cipher().encrypt(envelope.encode()).decode(),
                address_hash=address_hash(address),masked_address='***'+address[-4:],support_confirmed=True))
            db.commit()
        print('Established supported recipient provisioned privately. No SMS sent.')
    except Exception:parser.exit(1,'Provisioning failed. Check private recipient map, allowlist, organization, certificate and migrations.\n')

if __name__=='__main__':main()
