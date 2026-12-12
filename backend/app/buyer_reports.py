"""Buyer observations are encrypted signals; only the owner can adopt an immutable proposal."""
import json
from types import SimpleNamespace
from fastapi import APIRouter,Depends,HTTPException,Request,Query
from pydantic import Field
from sqlalchemy import select,or_
from sqlalchemy.orm import Session
from cryptography.fernet import InvalidToken
from app.auth import Actor,actor,mutation,database,lock_actor,lock_organizations,require_role,require_step_up,audit,rate_limit
from app.governance import Input
from app.models import (BuyerReport,WorkflowOrigin,PaymentInstruction,InstructionVersion,InstructionAccessGrant,
                        Relationship,Organization,User,Membership,PlatformAuthority,now,uid)
from app.instruction_payload import BankDetails,encrypt_details,decrypt_details,SCHEMA
from app.security import cipher
from app.representatives import current_representative,owner_workflow,WORKFLOW
from app.access_policy import company_identity_allowed

router=APIRouter(prefix='/api/v1')


class ReportInput(Input):
    observed_version_id:str=Field(min_length=36,max_length=36)
    details:BankDetails
    note:str=Field(min_length=3,max_length=500)


class AdoptInput(Input):
    expected_current_version_id:str=Field(min_length=36,max_length=36)
    expected_latest_version_number:int=Field(ge=1)


def shared(db,instruction,buyer_id,*,grant_id=None,relationship_id=None):
    owner=db.get(Organization,instruction.owner_id,populate_existing=True)
    buyer=db.get(Organization,buyer_id,populate_existing=True)
    if not owner or not owner.eligible or owner.kind!='exporter' or not buyer or not buyer.eligible or buyer.kind!='buyer' or owner.id==buyer.id:
        raise HTTPException(404,'Shared instruction unavailable')
    query=select(InstructionAccessGrant,Relationship).join(Relationship,Relationship.id==InstructionAccessGrant.relationship_id).where(
        InstructionAccessGrant.instruction_id==instruction.id,InstructionAccessGrant.grantee_id==buyer_id,InstructionAccessGrant.active.is_(True),
        Relationship.exporter_id==instruction.owner_id,Relationship.buyer_id==buyer_id,Relationship.active.is_(True))
    if grant_id: query=query.where(InstructionAccessGrant.id==grant_id)
    if relationship_id: query=query.where(Relationship.id==relationship_id)
    found=db.execute(query.execution_options(populate_existing=True)).first()
    if not found: raise HTTPException(404,'Shared instruction unavailable')
    return found[0],found[1]


def report_details(row):
    try:
        return decrypt_details(SimpleNamespace(id='buyer-report:'+row.id,instruction_id=row.instruction_id,
            encrypted_payload=row.encrypted_payload,fingerprint=row.fingerprint,canonical_schema=row.canonical_schema))
    except (ValueError,RuntimeError): raise HTTPException(503,'Report integrity or encryption configuration unavailable')


def report_note(row):
    try:
        content=json.loads(cipher().decrypt(row.encrypted_note.encode()))
        if content['report_id']!=row.id or content['instruction_id']!=row.instruction_id: raise ValueError('Binding mismatch')
        return content['note']
    except (InvalidToken,ValueError,RuntimeError,KeyError,TypeError): raise HTTPException(503,'Report integrity or encryption configuration unavailable')


def report_view(db,row,*,details=False):
    user=db.get(User,row.initiator_id)
    result={'id':row.id,'instruction_id':row.instruction_id,'owner_id':row.owner_id,'buyer_id':row.buyer_id,
            'initiating_user_id':row.initiator_id,'initiating_email':user.email,'initiator_demo_compatibility':user.demo_compat,
            'observed_version_id':row.observed_version_id,'fingerprint':row.fingerprint,'status':row.status,
            'adopted_by':row.adopted_by,'adopted_version_id':row.adopted_version_id,'created_at':row.created_at,
            'representative_revision':row.representative_revision,'activation_blocked_until_upgrade':None}
    if details: result.update(details=report_details(row).model_dump(),note=report_note(row))
    return result


def report_access(db,current,row):
    if row.owner_id==current.organization.id: return
    if row.buyer_id!=current.organization.id or current.membership.role not in {'operator','reviewer'}: raise HTTPException(404,'Report unavailable')
    instruction=db.get(PaymentInstruction,row.instruction_id)
    shared(db,instruction,current.organization.id,grant_id=row.grant_id,relationship_id=row.relationship_id)


def reporter_current(db,row):
    user=db.get(User,row.initiator_id,populate_existing=True)
    member=db.scalar(select(Membership).where(Membership.user_id==row.initiator_id).execution_options(populate_existing=True))
    buyer=db.get(Organization,row.buyer_id,populate_existing=True)
    authority=db.get(PlatformAuthority,row.initiator_id)
    return bool(company_identity_allowed(user,member) and not (authority and authority.active) and member.organization_id==row.buyer_id
                and member.role==row.initiator_role and member.role in {'operator','reviewer'} and user.auth_revision==row.initiator_user_revision
                and member.auth_revision==row.initiator_membership_revision and buyer and buyer.eligible and buyer.auth_revision==row.buyer_revision)


def review_independent(origin,user_id):
    if user_id in {origin.initiator_id,origin.owner_authorized_by}: raise HTTPException(403,'Original initiator and owner adopter cannot independently verify or approve their proposal')


def validate_workflow(db,version,*,reviewer_id=None):
    if version.workflow!=WORKFLOW: return None
    origin=db.get(WorkflowOrigin,version.id)
    if not origin or origin.owner_authorized_by!=version.proposed_by: raise HTTPException(409,'Immutable workflow provenance is unavailable')
    state,nomination,_,_,_=current_representative(db,origin.organization_id)
    if state.revision!=origin.representative_revision or nomination.id!=origin.designation_id:
        raise HTTPException(409,'Trusted representative was revoked or reassigned; a fresh proposal is required')
    if origin.origin=='BUYER_REPORT':
        report=db.get(BuyerReport,origin.report_id)
        instruction=db.get(PaymentInstruction,version.instruction_id)
        if (not report or report.initiator_id!=origin.initiator_id or report.adopted_by!=version.proposed_by
            or report.adopted_version_id!=version.id or report.status!='ADOPTED' or report.fingerprint!=version.fingerprint
            or not reporter_current(db,report)): raise HTTPException(409,'Original report authority or adoption provenance changed')
        shared(db,instruction,report.buyer_id,grant_id=report.grant_id,relationship_id=report.relationship_id)
    if reviewer_id: review_independent(origin,reviewer_id)
    return origin


@router.post('/instructions/{instruction_id}/buyer-reports',status_code=201)
def submit_report(instruction_id:str,body:ReportInput,current:Actor=Depends(mutation),db:Session=Depends(database)):
    require_role(current,{'operator','reviewer'})
    if current.organization.kind!='buyer': raise HTTPException(403,'Buyer organization required')
    rate_limit(db,'reviewed-workflow:'+current.user.id,20)
    initial=db.get(PaymentInstruction,instruction_id)
    if not initial: raise HTTPException(404,'Shared instruction unavailable')
    lock_organizations(db,[initial.owner_id,current.organization.id])
    current=lock_actor(db,current);require_role(current,{'operator','reviewer'});require_step_up(current)
    instruction=db.scalar(select(PaymentInstruction).where(PaymentInstruction.id==instruction_id).with_for_update().execution_options(populate_existing=True))
    grant,relationship=shared(db,instruction,current.organization.id)
    active=db.get(InstructionVersion,instruction.current_version_id) if instruction.current_version_id else None
    if not active or active.status!='ACTIVE' or active.id!=body.observed_version_id: raise HTTPException(409,'Observed instruction is not the current active version')
    if body.details.currency!=instruction.currency: raise HTTPException(422,'Report currency must match the shared registry')
    state,nomination,_,_,_=current_representative(db,instruction.owner_id)
    report_id=uid()
    row=BuyerReport(id=report_id,instruction_id=instruction.id,owner_id=instruction.owner_id,buyer_id=current.organization.id,
                    relationship_id=relationship.id,grant_id=grant.id,observed_version_id=active.id,initiator_id=current.user.id,
                    initiator_user_revision=current.user.auth_revision,initiator_membership_revision=current.membership.auth_revision,
                    initiator_role=current.membership.role,buyer_revision=current.organization.auth_revision,
                    designation_id=nomination.id,representative_revision=state.revision,
                    encrypted_payload=encrypt_details(body.details,instruction.id,'buyer-report:'+report_id),fingerprint=body.details.fingerprint(),
                    encrypted_note=cipher().encrypt(json.dumps({'report_id':report_id,'instruction_id':instruction.id,'note':body.note}).encode()).decode(),canonical_schema=SCHEMA)
    db.add(row);db.flush()
    audit(db,current,'BUYER_BANK_DETAILS_REPORTED',row.id)
    from app.models import AuditEvent
    db.add(AuditEvent(organization_id=instruction.owner_id,actor_id=current.user.id,event='BUYER_REPORT_RECEIVED',object_ref=row.id))
    db.commit();return report_view(db,row)


@router.get('/buyer-reports')
def list_reports(current:Actor=Depends(actor),db:Session=Depends(database),limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000)):
    rows=db.scalars(select(BuyerReport).where(or_(BuyerReport.owner_id==current.organization.id,BuyerReport.buyer_id==current.organization.id)).order_by(BuyerReport.created_at.desc(),BuyerReport.id).limit(limit).offset(offset))
    result=[]
    for row in rows:
        try: report_access(db,current,row)
        except HTTPException as error:
            if error.status_code==404: continue
            raise
        result.append(report_view(db,row))
    return result


@router.get('/buyer-reports/{report_id}')
def get_report(report_id:str,current:Actor=Depends(actor),db:Session=Depends(database)):
    row=db.get(BuyerReport,report_id)
    if not row: raise HTTPException(404,'Report unavailable')
    report_access(db,current,row)
    return report_view(db,row,details=True)


@router.post('/buyer-reports/{report_id}/adopt',status_code=201)
def adopt(report_id:str,body:AdoptInput,current:Actor=Depends(mutation),db:Session=Depends(database)):
    require_role(current,{'requester'})
    rate_limit(db,'reviewed-workflow:'+current.user.id,20)
    initial=db.get(BuyerReport,report_id)
    if not initial or initial.owner_id!=current.organization.id: raise HTTPException(404,'Report unavailable')
    lock_organizations(db,[initial.owner_id,initial.buyer_id])
    current=lock_actor(db,current);require_role(current,{'requester'});require_step_up(current)
    instruction=db.scalar(select(PaymentInstruction).where(PaymentInstruction.id==initial.instruction_id).with_for_update().execution_options(populate_existing=True))
    row=db.scalar(select(BuyerReport).where(BuyerReport.id==report_id).with_for_update().execution_options(populate_existing=True))
    if row.status!='REPORTED': raise HTTPException(409,'Report already adopted')
    if current.user.id==row.initiator_id: raise HTTPException(403,'Buyer initiation and owner adoption require different identities')
    shared(db,instruction,row.buyer_id,grant_id=row.grant_id,relationship_id=row.relationship_id)
    if not reporter_current(db,row): raise HTTPException(409,'Original reporting authority changed; a fresh report is required')
    if (instruction.current_version_id!=row.observed_version_id or instruction.current_version_id!=body.expected_current_version_id
        or instruction.latest_version_number!=body.expected_latest_version_number): raise HTTPException(409,'Registry changed since report; refresh or submit a fresh report')
    active=db.get(InstructionVersion,instruction.current_version_id)
    if not active or active.status!='ACTIVE': raise HTTPException(409,'Current instruction is unavailable')
    workflow=owner_workflow(db,current,initiator_id=row.initiator_id,report_id=row.id)
    if workflow['representative_revision']!=row.representative_revision or workflow['designation_id']!=row.designation_id:
        raise HTTPException(409,'Trusted representative changed since reporting; a fresh report is required')
    details=report_details(row)
    if details.fingerprint()==active.fingerprint: raise HTTPException(409,'Reported details match the active registry; adoption would not create a change')
    from app.instructions import append_version,version_result
    instruction.latest_version_number+=1
    version=append_version(db,current,instruction,details,instruction.latest_version_number,active.id,workflow_context=workflow)
    row.status='ADOPTED';row.adopted_by=current.user.id;row.adopted_version_id=version.id;row.adopted_at=now()
    db.flush();audit(db,current,'BUYER_REPORT_ADOPTED',row.id)
    result={'report':report_view(db,row),'proposal':version_result(db,version,True,True),'activation_blocked_until_upgrade':None}
    db.commit();return result
