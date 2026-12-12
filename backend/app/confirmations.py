"""Exact-detail portal decisions. Delivery is deliberately outside this trust boundary."""
from datetime import timedelta
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.auth import actor, mutation, database, lock_actor, lock_organizations, require_step_up, rate_limit, audit
from app.models import (CompanyConfirmationRequest as RequestRecord, CompanyConfirmationEvidence as Evidence,
    PaymentInstruction, InstructionVersion, ChangeRequest, WorkflowOrigin, BuyerReport, User, uid)
from app.config import get_settings
from app.instruction_payload import decrypt_details
from app.representatives import current_representative
from app.buyer_reports import validate_workflow

router=APIRouter(prefix='/api/v1')
def db_now(db): return db.scalar(text('SELECT clock_timestamp()'))

def create_request(db, instruction, version, change):
    state,designation,user,member,contact=current_representative(db,instruction.owner_id)
    stamp=db_now(db); identifier=uid()
    row=RequestRecord(id=identifier,reference='CC-'+identifier,change_id=change.id,version_id=version.id,
        instruction_id=instruction.id,organization_id=instruction.owner_id,fingerprint=version.fingerprint,
        base_version_id=version.base_version_id,designation_id=designation.id,representative_revision=state.revision,
        representative_id=user.id,user_revision=user.auth_revision,membership_id=member.id,membership_revision=member.auth_revision,
        organization_revision=designation.organization_revision,contact_id=contact.id,contact_revision=contact.auth_revision,
        created_at=stamp,expires_at=stamp+timedelta(minutes=get_settings().company_confirmation_minutes))
    db.add(row);db.flush()
    from app.notifications import enqueue
    enqueue(db,'COMPANY_CONFIRMATION_REQUESTED',instruction.owner_id,row.id)
    return row

def live(db,row):
    version=db.get(InstructionVersion,row.version_id,populate_existing=True)
    change=db.get(ChangeRequest,row.change_id,populate_existing=True)
    instruction=db.get(PaymentInstruction,row.instruction_id,populate_existing=True)
    if db_now(db)>=row.expires_at: raise HTTPException(409,'Confirmation expired; a fresh proposal is required')
    if not version or version.workflow!='REVIEWED_REPRESENTATIVE' or version.status!='PROPOSED' or change.status not in {'PROPOSED','VERIFIED','APPROVED'}:
        raise HTTPException(409,'Proposal is closed')
    if (version.fingerprint!=row.fingerprint or decrypt_details(version).fingerprint()!=row.fingerprint
        or version.base_version_id!=row.base_version_id or instruction.current_version_id!=row.base_version_id):
        raise HTTPException(409,'Proposal binding changed')
    validate_workflow(db,version)
    state,designation,user,member,contact=current_representative(db,row.organization_id)
    if (state.revision!=row.representative_revision or designation.id!=row.designation_id or user.id!=row.representative_id
        or user.auth_revision!=row.user_revision or member.id!=row.membership_id or member.auth_revision!=row.membership_revision
        or designation.organization_revision!=row.organization_revision or contact.id!=row.contact_id or contact.auth_revision!=row.contact_revision):
        raise HTTPException(409,'Representative authority changed')
    from app.reviews import valid_requester
    valid_requester(db,instruction,version)
    return instruction,change,version

def summary(db,row):
    if row is None:return {'status':'NOT_REQUESTED','valid':False}
    evidence=db.scalar(select(Evidence).where(Evidence.request_id==row.id))
    status='PENDING'
    if evidence and evidence.decision=='DENY':status='DENIED'
    elif db.get(ChangeRequest,row.change_id).status=='ACTIVATED':status='USED' if evidence and evidence.decision=='CONFIRM' else 'CLOSED'
    else:
        try:live(db,row);status='CONFIRMED' if evidence else 'PENDING'
        except HTTPException:status='EXPIRED' if db_now(db)>=row.expires_at else 'STALE'
    return {'id':row.id,'reference':row.reference,'status':status,'valid':status=='CONFIRMED','expires_at':row.expires_at,
        'decision':evidence.decision if evidence else None,'decided_at':evidence.decided_at if evidence else None}

def scoped(db,current,identifier):
    row=db.get(RequestRecord,identifier,populate_existing=True)
    if not row or row.organization_id!=current.organization.id or row.representative_id!=current.user.id:
        raise HTTPException(404,'Confirmation request not found')
    return row

@router.get('/company-confirmations')
def inbox(current=Depends(actor),db:Session=Depends(database)):
    rows=db.scalars(select(RequestRecord).where(RequestRecord.organization_id==current.organization.id,
        RequestRecord.representative_id==current.user.id).order_by(RequestRecord.created_at.desc()).limit(100)).all()
    return [summary(db,row) for row in rows]

@router.get('/company-confirmations/{identifier}')
def detail(identifier:str,current=Depends(actor),db:Session=Depends(database)):
    row=scoped(db,current,identifier); version=db.get(InstructionVersion,row.version_id)
    instruction=db.get(PaymentInstruction,row.instruction_id);origin=db.get(WorkflowOrigin,row.version_id)
    active=db.get(InstructionVersion,instruction.current_version_id) if instruction.current_version_id else None
    result=summary(db,row)
    return {**result,'request_id':row.id,'change_id':row.change_id,'version_id':row.version_id,'fingerprint':row.fingerprint,
        'base_version_id':row.base_version_id,'representative_revision':row.representative_revision,
        'current':decrypt_details(active).model_dump() if active else None,'proposed':decrypt_details(version).model_dump(),
        'requesting_party':db.get(User,origin.initiator_id).email,'owner_authorized_by':db.get(User,origin.owner_authorized_by).email,
        'origin':origin.origin,'can_decide':result['status']=='PENDING','activation_blocked_until_upgrade':None}

class Decision(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:str=Field(min_length=36,max_length=36)
    change_id:str=Field(min_length=36,max_length=36)
    version_id:str=Field(min_length=36,max_length=36)
    fingerprint:str=Field(pattern=r'^[0-9a-f]{64}$')
    base_version_id:str|None=Field(max_length=36)
    representative_revision:int=Field(ge=1)
    decision:Literal['CONFIRM','DENY']

@router.post('/company-confirmations/{identifier}/decision',status_code=201)
def decide(identifier:str,body:Decision,current=Depends(mutation),db:Session=Depends(database)):
    rate_limit(db,'company-confirmation:'+current.user.id,30)
    row=scoped(db,current,identifier)
    origin=db.get(WorkflowOrigin,row.version_id)
    report=db.get(BuyerReport,origin.report_id) if origin and origin.report_id else None
    lock_organizations(db,[current.organization.id]+([report.buyer_id] if report else []))
    current=lock_actor(db,current);require_step_up(current)
    row=scoped(db,current,identifier)
    for model,key in ((PaymentInstruction,row.instruction_id),(ChangeRequest,row.change_id),(InstructionVersion,row.version_id)):
        db.scalar(select(model).where(model.id==key).with_for_update().execution_options(populate_existing=True))
    if any(getattr(body,key)!=getattr(row,'id' if key=='request_id' else key) for key in
        ('request_id','change_id','version_id','fingerprint','base_version_id','representative_revision')):
        raise HTTPException(409,'Confirmation does not match the displayed proposal')
    if db.scalar(select(Evidence.id).where(Evidence.request_id==row.id)):raise HTTPException(409,'Decision already recorded')
    live(db,row)
    values={key:getattr(row,key) for key in ('change_id','version_id','fingerprint','base_version_id','designation_id',
        'representative_revision','user_revision','membership_id','membership_revision','organization_id','organization_revision','contact_id','contact_revision','expires_at')}
    evidence=Evidence(request_id=row.id,actor_id=current.user.id,decision=body.decision,step_up_at=current.session.step_up_at,decided_at=db_now(db),**values)
    try:
        db.add(evidence);db.flush();audit(db,current,'COMPANY_'+body.decision,row.id);db.commit()
    except IntegrityError:
        db.rollback();raise HTTPException(409,'Decision expired, conflicted or authority changed')
    return {'status':'CONFIRMED' if body.decision=='CONFIRM' else 'DENIED','activation_blocked_until_upgrade':None}
class EmptyInput(BaseModel):
    model_config=ConfigDict(extra='forbid')

@router.post('/changes/{change_id}/company-confirmation-request',status_code=201)
def request_existing(change_id:str,body:EmptyInput,current=Depends(mutation),db:Session=Depends(database)):
    rate_limit(db,'company-confirmation-request:'+current.user.id,20)
    from app.reviews import locked_review,valid_requester
    current,instruction,change,version=locked_review(db,current,change_id,'requester')
    if version.proposed_by!=current.user.id:raise HTTPException(403,'Only the original owner requester may request confirmation')
    if db.scalar(select(RequestRecord.id).where(RequestRecord.version_id==version.id)):raise HTTPException(409,'Confirmation already requested; requests cannot be renewed')
    if version.workflow!='REVIEWED_REPRESENTATIVE' or version.status!='PROPOSED' or change.status not in {'PROPOSED','VERIFIED','APPROVED'}:
        raise HTTPException(409,'Reviewed open proposal required')
    validate_workflow(db,version);valid_requester(db,instruction,version)
    row=create_request(db,instruction,version,change);db.commit()
    return summary(db,row)
