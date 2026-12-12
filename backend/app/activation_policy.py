"""Upgrade 6: explicit eligible approval and append-only activation authorization."""
from fastapi import APIRouter,Depends,HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import (CompanyConfirmationRequest as ConfirmationRequest,CompanyConfirmationEvidence as Evidence,
    CallbackGrant,PlatformAuthority,User,VerificationRecord,WorkflowOrigin,InstructionVersion,ChangeRequest,PaymentInstruction)
from app.auth import account_mutation,database,require_step_up,audit
from app.governance import context,write_limit,event
from app.confirmations import live,db_now

router=APIRouter(prefix='/api/v1')

def request_for(db,version):
    row=db.scalar(select(ConfirmationRequest).where(ConfirmationRequest.version_id==version.id))
    if not row:raise HTTPException(409,'Exact company confirmation request required')
    return row

def distinct(origin,representative,approver):
    if approver in {origin.initiator_id,origin.owner_authorized_by,representative}:
        raise HTTPException(403,'Original initiator, requester, representative and approver must be independent')

def grant_authority(db,grant,*,lock=False):
    # Owner provisioning/revocation locks this same user before updating platform authority.
    user_query=select(User).where(User.id==grant.authorized_by).execution_options(populate_existing=True)
    authority_query=select(PlatformAuthority).where(PlatformAuthority.user_id==grant.authorized_by).execution_options(populate_existing=True)
    if lock:user_query=user_query.with_for_update();authority_query=authority_query.with_for_update()
    return db.scalar(user_query),db.scalar(authority_query)


def eligible(db,version,approver,confirmation_id=None,fallback_grant_id=None,verification_id=None,*,lock=False):
    row=request_for(db,version);instruction,_,_=live(db,row)
    if instruction.current_version_id and db.get(InstructionVersion,instruction.current_version_id).status!='ACTIVE':raise HTTPException(409,'Suspended instruction replacement is blocked')
    origin=db.get(WorkflowOrigin,version.id);distinct(origin,row.representative_id,approver)
    decision=db.scalar(select(Evidence).where(Evidence.request_id==row.id))
    if decision and decision.decision=='DENY':raise HTTPException(409,'Explicit company denial is terminal')
    if confirmation_id:
        if fallback_grant_id or verification_id:raise HTTPException(409,'Direct approval must reference only exact company evidence')
        if not decision or decision.id!=confirmation_id or decision.decision!='CONFIRM' or decision.version_id!=version.id or decision.fingerprint!=version.fingerprint:
            raise HTTPException(409,'Exact eligible direct confirmation required')
        return decision
    if not fallback_grant_id or not verification_id:raise HTTPException(409,'Eligible company confirmation required')
    if decision:raise HTTPException(409,'Direct company decision cannot be replaced by callback fallback')
    grant=db.get(CallbackGrant,fallback_grant_id)
    if not grant or grant.request_id!=row.id:raise HTTPException(409,'Exact callback grant required')
    author,authority=grant_authority(db,grant,lock=lock)
    if (not grant or grant.request_id!=row.id or grant.expires_at<=db_now(db) or not author or not author.active
        or author.auth_revision!=grant.user_revision or not author.email_verified_at or not author.totp_encrypted
        or not authority or not authority.active or authority.auth_revision!=grant.platform_revision):
        raise HTTPException(409,'Controlled callback authorization is missing, expired or revoked')
    verification=db.get(VerificationRecord,verification_id)
    if (not verification or verification.fallback_grant_id!=grant.id or verification.change_request_id!=row.change_id
        or verification.fingerprint!=row.fingerprint or verification.method!='ESTABLISHED_CONTACT_CALLBACK' or verification.outcome!='PASS'
        or verification.created_at<grant.created_at or verification.verifier_id in {origin.initiator_id,origin.owner_authorized_by,row.representative_id,approver,grant.authorized_by}
        or approver==grant.authorized_by):raise HTTPException(409,'Fresh independent exact-detail callback evidence required')
    from app.reviews import live_evidence
    user=db.get(User,verification.verifier_id,populate_existing=True)
    if not user or user.demo_compat or not user.email_verified_at or not user.totp_encrypted or not live_evidence(db,user.id,row.organization_id,'verifier',verification.user_revision,verification.membership_revision):
        raise HTTPException(409,'Callback verifier authority changed')
    return verification

def grant_current(db,version,identifier,verifier):
    row=request_for(db,version);live(db,row)
    if db.scalar(select(Evidence.id).where(Evidence.request_id==row.id)):raise HTTPException(409,'Company decision already recorded')
    grant=db.get(CallbackGrant,identifier)
    if not grant or grant.request_id!=row.id or grant.expires_at<=db_now(db):raise HTTPException(409,'Controlled callback grant required')
    author,authority=grant_authority(db,grant,lock=True)
    if not authority or not authority.active or authority.auth_revision!=grant.platform_revision or not author.active or author.auth_revision!=grant.user_revision:
        raise HTTPException(409,'Callback authorization revoked')
    origin=db.get(WorkflowOrigin,version.id)
    if verifier in {origin.initiator_id,origin.owner_authorized_by,row.representative_id,grant.authorized_by}:raise HTTPException(403,'Independent callback verifier required')
    return grant

class GrantInput(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    request_id:str=Field(min_length=36,max_length=36)
    reason:str=Field(min_length=10,max_length=200)

@router.post('/platform/callback-authorizations',status_code=201)
def authorize_callback(body:GrantInput,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    initial_authority=db.get(PlatformAuthority,credentials[0].id)
    if not initial_authority or not initial_authority.active:raise HTTPException(403,'Independent platform authority required')
    row=db.get(ConfirmationRequest,body.request_id)
    if not row:raise HTTPException(404,'Confirmation request not found')
    origin=db.get(WorkflowOrigin,row.version_id)
    from app.models import BuyerReport
    report=db.get(BuyerReport,origin.report_id) if origin.report_id else None
    current,_,_=context(db,credentials,org_ids=[row.organization_id]+([report.buyer_id] if report else []),mode='platform',fresh=True)
    live(db,row)
    if current.user.id in {origin.initiator_id,origin.owner_authorized_by,row.representative_id}:raise HTTPException(403,'Independent platform exception review required')
    if db.scalar(select(Evidence.id).where(Evidence.request_id==row.id)):raise HTTPException(409,'Company decision already recorded')
    if db.scalar(select(CallbackGrant.id).where(CallbackGrant.request_id==row.id)):raise HTTPException(409,'Callback grant already exists')
    authority=db.get(PlatformAuthority,current.user.id)
    grant=CallbackGrant(request_id=row.id,authorized_by=current.user.id,user_revision=current.user.auth_revision,
        platform_revision=authority.auth_revision,reason=body.reason.strip(),expires_at=row.expires_at)
    db.add(grant);db.flush()
    event(db,current,'CALLBACK_EXCEPTION_AUTHORIZED',grant.id,body.reason,org=row.organization_id)
    db.commit();return {'id':grant.id,'request_id':row.id,'expires_at':grant.expires_at,'status':'AUTHORIZED_CALLBACK_ONLY'}
