import json
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field,field_validator
from sqlalchemy import select,or_,and_
from sqlalchemy.orm import Session
from app.auth import Actor,actor,mutation,database,lock_actor,require_role,require_step_up,audit
from app.models import ChangeRequest,InstructionVersion,PaymentInstruction,VerificationRecord,Approval,User,Membership,NotificationOutbox,TrustedContact,InstructionAccessGrant,Relationship
from app.instructions import accessible,payload
from app.review_policy import evidence_authorized,distinct_reviewers,exact_fingerprint,current_base

router=APIRouter(prefix='/api/v1')

class BoundReview(BaseModel):
    model_config=ConfigDict(extra='forbid')
    fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')

class VerificationInput(BoundReview):
    method: Literal['SIMULATED_INDEPENDENT_REVIEW','ESTABLISHED_CONTACT_CALLBACK']
    outcome: Literal['PASS','FAIL']
    evidence_reference: str = Field(min_length=5,max_length=160)

    @field_validator('evidence_reference')
    @classmethod
    def reference(cls,value):
        value=value.strip()
        if len(value)<5:raise ValueError('Evidence reference required')
        return value

class DecisionInput(BoundReview):
    decision: Literal['APPROVE','REJECT']
    verification_id: str | None = Field(default=None,min_length=36,max_length=36)
    reason: str = Field(min_length=5,max_length=200)

    @field_validator('reason')
    @classmethod
    def meaningful_reason(cls,value):
        value=value.strip()
        if len(value)<5:raise ValueError('Meaningful reason required')
        return value

class ActivationInput(BoundReview):
    approval_id: str = Field(min_length=36,max_length=36)


def queue_event(db,event,organization_id,object_ref,event_key=None):
    from app.notifications import enqueue
    return enqueue(db,event,organization_id,object_ref,event_key)


def contact_snapshot(db,owner_id,source='PROPOSAL_CAPTURE'):
    contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==owner_id))
    if contact is None:raise HTTPException(409,'Established trusted contact is required before proposing instructions')
    return json.dumps({'id':contact.id,'label':contact.label,'channel':contact.channel,'source':source},sort_keys=True)


def live_evidence(db,user_id,owner_id,role,user_revision,membership_revision):
    user=db.get(User,user_id,populate_existing=True)
    member=db.scalar(select(Membership).where(Membership.user_id==user_id).execution_options(populate_existing=True))
    return evidence_authorized(user,member,owner_id,role,user_revision,membership_revision)


def valid_requester(db,instruction,version):
    if not live_evidence(db,version.proposed_by,instruction.owner_id,'requester',version.user_revision,version.membership_revision):
        raise HTTPException(409,'Requester authorization changed; this proposal cannot be used')


def valid_verification(db,instruction,change,version):
    record=db.get(VerificationRecord,change.verification_id) if change.verification_id else None
    if not record or record.change_request_id!=change.id or record.outcome!='PASS':raise HTTPException(409,'A passing independent verification is required')
    exact_fingerprint(record.fingerprint,version.fingerprint)
    distinct_reviewers(version.proposed_by,record.verifier_id)
    if not live_evidence(db,record.verifier_id,instruction.owner_id,'verifier',record.user_revision,record.membership_revision):
        raise HTTPException(409,'Verification evidence was invalidated; a fresh independent review is required')
    return record


def locked_review(db,current,change_id,role):
    require_role(current,{role})
    current=lock_actor(db,current)
    require_role(current,{role});require_step_up(current)
    # Read only to resolve the registry, then reload proposal under the parent-first locks.
    change=db.get(ChangeRequest,change_id)
    if change is None:raise HTTPException(404,'Change request not found')
    instruction=accessible(db,current,change.instruction_id,owner_only=True,lock=True)
    change=db.scalar(select(ChangeRequest).where(ChangeRequest.id==change_id).with_for_update().execution_options(populate_existing=True))
    version=db.scalar(select(InstructionVersion).where(InstructionVersion.id==change.version_id,InstructionVersion.instruction_id==instruction.id).with_for_update().execution_options(populate_existing=True))
    if not version:raise HTTPException(409,'Proposal version missing')
    payload(version) # Authenticate ciphertext and recompute the exact content fingerprint.
    return current,instruction,change,version


@router.post('/changes/{change_id}/verify',status_code=201)
def verify_change(change_id: str,body: VerificationInput,current: Actor=Depends(mutation),db: Session=Depends(database)):
    current,instruction,change,version=locked_review(db,current,change_id,'verifier')
    if change.status not in ('PROPOSED','VERIFIED','APPROVED') or version.status!='PROPOSED':raise HTTPException(409,'Proposal is no longer reviewable')
    exact_fingerprint(body.fingerprint,version.fingerprint);current_base(instruction,version);valid_requester(db,instruction,version)
    distinct_reviewers(version.proposed_by,current.user.id)
    if change.verification_id:
        # Repeat review is permitted only after prior verification authorization became invalid.
        previous=db.get(VerificationRecord,change.verification_id)
        if previous and live_evidence(db,previous.verifier_id,instruction.owner_id,'verifier',previous.user_revision,previous.membership_revision):
            raise HTTPException(409,'Verification already recorded; use its evidence or reject the proposal')
    if not change.trusted_contact_snapshot:raise HTTPException(409,'Trusted contact snapshot is missing')
    snapshot=json.loads(change.trusted_contact_snapshot)
    if body.method=='ESTABLISHED_CONTACT_CALLBACK' and snapshot.get('channel','').startswith('SIMULATED'):
        raise HTTPException(422,'Demo trusted contacts require explicitly simulated verification')
    record=VerificationRecord(change_request_id=change.id,verifier_id=current.user.id,membership_revision=current.membership.auth_revision,user_revision=current.user.auth_revision,
        fingerprint=version.fingerprint,method=body.method,outcome=body.outcome,evidence_reference=body.evidence_reference)
    db.add(record);db.flush()
    change.verification_id=record.id;change.approval_id=None
    change.status='VERIFIED' if body.outcome=='PASS' else 'PROPOSED'
    audit(db,current,'VERIFICATION_COMPLETED',record.id)
    db.commit()
    return {'id':record.id,'status':change.status,'outcome':record.outcome,'simulated':record.method=='SIMULATED_INDEPENDENT_REVIEW'}


@router.post('/changes/{change_id}/decision',status_code=201)
def decide_change(change_id: str,body: DecisionInput,current: Actor=Depends(mutation),db: Session=Depends(database)):
    current,instruction,change,version=locked_review(db,current,change_id,'approver')
    if change.status not in ('PROPOSED','VERIFIED','APPROVED') or version.status!='PROPOSED':raise HTTPException(409,'Proposal has a final decision or activation')
    exact_fingerprint(body.fingerprint,version.fingerprint)
    if current.user.id==version.proposed_by:raise HTTPException(403,'Requester cannot approve or reject their own proposal')
    verification=db.get(VerificationRecord,change.verification_id) if change.verification_id else None
    if verification:distinct_reviewers(version.proposed_by,verification.verifier_id,current.user.id)
    if body.decision=='APPROVE':
        if change.status not in ('VERIFIED','APPROVED'):raise HTTPException(409,'Passing verification is required before approval')
        current_base(instruction,version);valid_requester(db,instruction,version)
        verification=valid_verification(db,instruction,change,version)
        if body.verification_id!=verification.id:raise HTTPException(409,'Approval must bind the exact verification record')
        if change.approval_id:
            existing=db.get(Approval,change.approval_id)
            if existing and live_evidence(db,existing.approver_id,instruction.owner_id,'approver',existing.user_revision,existing.membership_revision):
                raise HTTPException(409,'Approval already recorded')
    record=Approval(change_request_id=change.id,verification_id=verification.id if verification else None,approver_id=current.user.id,membership_revision=current.membership.auth_revision,
        user_revision=current.user.auth_revision,fingerprint=version.fingerprint,decision=body.decision,reason=body.reason.strip())
    db.add(record);db.flush()
    change.approval_id=record.id
    change.status='APPROVED' if body.decision=='APPROVE' else 'REJECTED'
    if body.decision=='REJECT':
        version.status='REJECTED'
        queue_event(db,'INSTRUCTION_REJECTED',instruction.owner_id,change.id)
    audit(db,current,'CHANGE_APPROVED' if body.decision=='APPROVE' else 'CHANGE_REJECTED',record.id)
    db.commit()
    return {'id':record.id,'status':change.status}


@router.post('/changes/{change_id}/activate')
def activate_change(change_id: str,body: ActivationInput,current: Actor=Depends(mutation),db: Session=Depends(database)):
    current,instruction,change,version=locked_review(db,current,change_id,'approver')
    if change.status!='APPROVED' or version.status!='PROPOSED':raise HTTPException(409,'An approved, unactivated proposal is required')
    exact_fingerprint(body.fingerprint,version.fingerprint);current_base(instruction,version);valid_requester(db,instruction,version)
    verified=valid_verification(db,instruction,change,version)
    approval=db.get(Approval,change.approval_id) if change.approval_id else None
    if not approval or approval.id!=body.approval_id or approval.change_request_id!=change.id or approval.verification_id!=verified.id or approval.decision!='APPROVE':
        raise HTTPException(409,'Exact current approval evidence is required')
    exact_fingerprint(approval.fingerprint,version.fingerprint)
    distinct_reviewers(version.proposed_by,verified.verifier_id,approval.approver_id)
    if not live_evidence(db,approval.approver_id,instruction.owner_id,'approver',approval.user_revision,approval.membership_revision):
        raise HTTPException(409,'Approval evidence was invalidated; fresh approval is required')
    if current.user.id!=approval.approver_id:raise HTTPException(403,'The recorded approver must activate this proposal')
    if instruction.current_version_id:
        previous=db.get(InstructionVersion,instruction.current_version_id)
        if not previous or previous.status!='ACTIVE':raise HTTPException(409,'Current instruction is suspended or unavailable; replacement is disabled')
        previous.status='SUPERSEDED';db.flush() # Release the one-active-version index before activating the replacement.
    version.status='ACTIVE';instruction.current_version_id=version.id;change.status='ACTIVATED'
    audit(db,current,'INSTRUCTION_ACTIVATED',version.id)
    queue_event(db,'INSTRUCTION_ACTIVATED',instruction.owner_id,change.id)
    # Counterparty notification eligibility does not control the owner's activation authority.
    grantees=db.scalars(select(InstructionAccessGrant.grantee_id).join(Relationship,Relationship.id==InstructionAccessGrant.relationship_id).where(
        InstructionAccessGrant.instruction_id==instruction.id,InstructionAccessGrant.active.is_(True),Relationship.active.is_(True),
        or_(and_(Relationship.exporter_id==instruction.owner_id,Relationship.buyer_id==InstructionAccessGrant.grantee_id),
            and_(Relationship.buyer_id==instruction.owner_id,Relationship.exporter_id==InstructionAccessGrant.grantee_id)))).all()
    for organization_id in sorted(set(grantees)-{instruction.owner_id}):
        queue_event(db,'INSTRUCTION_ACTIVATED',organization_id,change.id)
    # Revalidation markers and notification events commit with activation, never in the worker.
    db.flush()
    from app.validation import mark_revalidation
    affected=mark_revalidation(db,current,instruction,'INSTRUCTION_CHANGED',version.id)
    db.commit()
    return {'status':'ACTIVE','instruction_id':instruction.id,'version_id':version.id,'number':version.number,'notification_status':'SEE_NOTIFICATION_HISTORY','affected_open_transactions':affected}


def review_summary(db,change,version,owner_id):
    verification=db.get(VerificationRecord,change.verification_id) if change.verification_id else None
    approval=db.get(Approval,change.approval_id) if change.approval_id else None
    return {'status':change.status,'trusted_contact':json.loads(change.trusted_contact_snapshot) if change.trusted_contact_snapshot else None,
        'requester_authorized':live_evidence(db,version.proposed_by,owner_id,'requester',version.user_revision,version.membership_revision),
        'verification':{'id':verification.id,'method':verification.method,'outcome':verification.outcome,'evidence_reference':verification.evidence_reference,'created_at':verification.created_at,
             'authorized':live_evidence(db,verification.verifier_id,owner_id,'verifier',verification.user_revision,verification.membership_revision)} if verification else None,
        'approval':{'id':approval.id,'decision':approval.decision,'reason':approval.reason,'created_at':approval.created_at,
             'authorized':live_evidence(db,approval.approver_id,owner_id,'approver',approval.user_revision,approval.membership_revision)} if approval else None,
        'notification_status':'SEE_NOTIFICATION_HISTORY'}


