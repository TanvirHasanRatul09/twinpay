"""Pure current-authorization and exact-evidence checks, shared by review transitions."""
import hmac
from fastapi import HTTPException

def evidence_authorized(user,membership,owner_id,role,user_revision,membership_revision):
    return bool(user and membership and user.active and membership.active and membership.user_id==user.id and membership.organization_id==owner_id and membership.role==role and user.auth_revision==user_revision and membership.auth_revision==membership_revision)

def distinct_reviewers(requester_id,verifier_id,approver_id=None):
    ids=[requester_id,verifier_id]+([approver_id] if approver_id else [])
    if len(ids)!=len(set(ids)):raise HTTPException(403,'Requester, verifier and approver must be different identities')

def exact_fingerprint(expected,actual):
    if not hmac.compare_digest(expected,actual):raise HTTPException(409,'Proposal fingerprint changed or does not match the reviewed content')

def current_base(instruction,version):
    if instruction.current_version_id!=version.base_version_id:
        raise HTTPException(409,'Stale proposal: the current instruction changed; submit a new proposal')
