from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, or_, and_, exists
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.auth import Actor, actor, mutation, database, require_role, require_step_up, lock_actor, audit, rate_limit
from app.models import PaymentInstruction, InstructionVersion, ChangeRequest, InstructionAccessGrant, Relationship, Organization, WorkflowOrigin, uid
from app.instruction_payload import BankDetails, encrypt_details, decrypt_details, field_diff, SCHEMA

router=APIRouter(prefix='/api/v1')

class InitialProposal(BaseModel):
    model_config=ConfigDict(extra='forbid')
    label: str = Field(min_length=2,max_length=120)
    details: BankDetails

    @field_validator('label')
    @classmethod
    def clean_label(cls,value):
        value=' '.join(value.split())
        if len(value)<2: raise ValueError('Label too short')
        return value

class NewProposal(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_current_version_id: str | None = Field(default=None,min_length=36,max_length=36)
    expected_latest_version_number: int = Field(ge=1)
    details: BankDetails

def visibility(organization_id):
    # Counterparties see only the active version, with an explicit grant AND live relationship.
    shared=exists(select(InstructionAccessGrant.id).join(Relationship,Relationship.id==InstructionAccessGrant.relationship_id).where(
        InstructionAccessGrant.instruction_id==PaymentInstruction.id,
        InstructionAccessGrant.grantee_id==organization_id,
        InstructionAccessGrant.active.is_(True),Relationship.active.is_(True),
        or_(and_(Relationship.exporter_id==PaymentInstruction.owner_id,Relationship.buyer_id==organization_id),
            and_(Relationship.buyer_id==PaymentInstruction.owner_id,Relationship.exporter_id==organization_id)),
    ))
    usable=exists(select(InstructionVersion.id).where(InstructionVersion.id==PaymentInstruction.current_version_id,InstructionVersion.instruction_id==PaymentInstruction.id,InstructionVersion.status=='ACTIVE'))
    return or_(PaymentInstruction.owner_id==organization_id,and_(shared,usable))

def accessible(db,current,instruction_id,owner_only=False,lock=False):
    query=select(PaymentInstruction).join(Organization,Organization.id==PaymentInstruction.owner_id).where(PaymentInstruction.id==instruction_id,Organization.eligible.is_(True))
    query=query.where(PaymentInstruction.owner_id==current.organization.id) if owner_only else query.where(visibility(current.organization.id))
    if lock: query=query.with_for_update(of=PaymentInstruction).execution_options(populate_existing=True)
    instruction=db.scalar(query)
    if instruction is None: raise HTTPException(404,'Instruction not found')
    return instruction

def payload(version):
    try: return decrypt_details(version)
    except (ValueError,RuntimeError): raise HTTPException(503,'Instruction details unavailable; integrity or key configuration check required')

def version_result(db,version,include_details=False,include_review=False):
    proposal=db.scalar(select(ChangeRequest).where(ChangeRequest.version_id==version.id))
    result={'id':version.id,'number':version.number,'status':version.status,'fingerprint':version.fingerprint,'base_version_id':version.base_version_id,'created_at':version.created_at,
            'change_request_id':proposal.id if proposal else None,'proposal_status':proposal.status if proposal else None,
            'workflow':version.workflow,'activation_blocked_until_upgrade':None}
    if include_details: result['details']=payload(version).model_dump()
    if include_review and proposal:
        from app.reviews import review_summary
        instruction=db.get(PaymentInstruction,version.instruction_id)
        result['review']=review_summary(db,proposal,version,instruction.owner_id)
    return result

def summary(db,instruction,owner):
    active=db.get(InstructionVersion,instruction.current_version_id) if instruction.current_version_id else None
    current=version_result(db,active) if active else None
    return {'id':instruction.id,'label':instruction.label,'currency':instruction.currency,'owner_id':instruction.owner_id,'owned':owner,
            'current_version':current,'latest_version_number':instruction.latest_version_number if owner else (active.number if active else None),
            'status':active.status if active else 'AWAITING_INITIAL_APPROVAL','created_at':instruction.created_at,'bank_ownership_verified':False}

def append_version(db,current,instruction,details,number,base_id,*,workflow_context=None):
    if workflow_context is None and not current.user.demo_compat:
        from app.representatives import owner_workflow
        workflow_context=owner_workflow(db,current)
    version_id=uid()
    version=InstructionVersion(id=version_id,instruction_id=instruction.id,number=number,base_version_id=base_id,
        workflow='REVIEWED_REPRESENTATIVE' if workflow_context else 'LEGACY_DEMO',
        encrypted_payload=encrypt_details(details,instruction.id,version_id),fingerprint=details.fingerprint(),canonical_schema=SCHEMA,status='PROPOSED',
        proposed_by=current.user.id,membership_revision=current.membership.auth_revision,user_revision=current.user.auth_revision)
    db.add(version);db.flush()
    from app.reviews import contact_snapshot,queue_event
    proposal=ChangeRequest(instruction_id=instruction.id,version_id=version.id,status='PROPOSED',trusted_contact_snapshot=workflow_context['snapshot'] if workflow_context else contact_snapshot(db,instruction.owner_id))
    db.add(proposal);db.flush()
    if workflow_context:
        db.add(WorkflowOrigin(version_id=version.id,organization_id=instruction.owner_id,origin=workflow_context['origin'],
            initiator_id=workflow_context['initiator_id'],owner_authorized_by=current.user.id,designation_id=workflow_context['designation_id'],
            representative_revision=workflow_context['representative_revision'],report_id=workflow_context['report_id']))
        db.flush()
    if workflow_context:
        from app.confirmations import create_request
        create_request(db,instruction,version,proposal)
    audit(db,current,'INSTRUCTION_PROPOSED',version.id)
    if not workflow_context: queue_event(db,'INSTRUCTION_PROPOSED',instruction.owner_id,proposal.id)
    return version

@router.get('/instructions')
def list_instructions(current: Actor=Depends(actor),db: Session=Depends(database),offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=100)):
    rows=db.scalars(select(PaymentInstruction).join(Organization,Organization.id==PaymentInstruction.owner_id).where(Organization.eligible.is_(True),visibility(current.organization.id)).order_by(PaymentInstruction.created_at,PaymentInstruction.id).offset(offset).limit(limit)).all()
    return [summary(db,i,i.owner_id==current.organization.id) for i in rows]

@router.post('/instructions',status_code=201)
def create_instruction(body: InitialProposal,current: Actor=Depends(mutation),db: Session=Depends(database)):
    require_role(current,{'requester'})
    if not current.user.demo_compat: rate_limit(db,'reviewed-workflow:'+current.user.id,20)
    current=lock_actor(db,current)
    require_role(current,{'requester'});require_step_up(current)
    if db.scalar(select(PaymentInstruction.id).where(PaymentInstruction.owner_id==current.organization.id,PaymentInstruction.currency==body.details.currency)):
        raise HTTPException(409,'An instruction registry already exists for this organization and currency')
    instruction=PaymentInstruction(owner_id=current.organization.id,label=body.label,currency=body.details.currency,latest_version_number=1)
    try:
        db.add(instruction);db.flush()
        version=append_version(db,current,instruction,body.details,1,None)
        result={**summary(db,instruction,True),'proposal':version_result(db,version,True,True)}
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,'Instruction proposal conflicts with another request; refresh before retrying')

@router.get('/instructions/{instruction_id}')
def get_instruction(instruction_id: str,current: Actor=Depends(actor),db: Session=Depends(database)):
    instruction=accessible(db,current,instruction_id)
    owner=instruction.owner_id==current.organization.id
    query=select(InstructionVersion).where(InstructionVersion.instruction_id==instruction.id)
    if not owner: query=query.where(InstructionVersion.id==instruction.current_version_id,InstructionVersion.status=='ACTIVE')
    versions=db.scalars(query.order_by(InstructionVersion.number)).all()
    return {**summary(db,instruction,owner),'versions':[version_result(db,v,True,owner) for v in versions],
            'notice':'Proposals do not become active until independent verification and separate approval in Module 3.'}

@router.get('/instructions/{instruction_id}/versions/{version_id}')
def get_version(instruction_id: str,version_id: str,current: Actor=Depends(actor),db: Session=Depends(database)):
    instruction=accessible(db,current,instruction_id)
    version=db.scalar(select(InstructionVersion).where(InstructionVersion.id==version_id,InstructionVersion.instruction_id==instruction.id))
    if version is None or (instruction.owner_id!=current.organization.id and version.id!=instruction.current_version_id): raise HTTPException(404,'Version not found')
    return version_result(db,version,True,instruction.owner_id==current.organization.id)

@router.get('/instructions/{instruction_id}/compare')
def compare(instruction_id: str,to_version_id: str,from_version_id: str | None=None,current: Actor=Depends(actor),db: Session=Depends(database)):
    instruction=accessible(db,current,instruction_id,owner_only=True)
    def find(version_id):
        version=db.scalar(select(InstructionVersion).where(InstructionVersion.id==version_id,InstructionVersion.instruction_id==instruction.id))
        if version is None: raise HTTPException(404,'Version not found')
        return version
    after=find(to_version_id)
    base_id=from_version_id or after.base_version_id
    before=find(base_id) if base_id else None
    return {'from_version_id':before.id if before else None,'to_version_id':after.id,'changes':field_diff(payload(before) if before else None,payload(after))}

def propose_change_impl(instruction_id,body,current,db,*,reviewed=False):
    require_role(current,{'requester'})
    if reviewed or not current.user.demo_compat: rate_limit(db,'reviewed-workflow:'+current.user.id,20)
    current=lock_actor(db,current)
    require_role(current,{'requester'});require_step_up(current)
    instruction=accessible(db,current,instruction_id,owner_only=True,lock=True)
    active=db.get(InstructionVersion,instruction.current_version_id) if instruction.current_version_id else None
    if instruction.current_version_id is None:
        unresolved=db.scalar(select(InstructionVersion.id).where(InstructionVersion.instruction_id==instruction.id,InstructionVersion.status!='REJECTED'))
        if unresolved:raise HTTPException(409,'Initial instruction must be approved or rejected before proposing a replacement')
    elif active is None or active.status!='ACTIVE':raise HTTPException(409,'Current instruction is not active; suspended replacement is disabled')
    if instruction.current_version_id!=body.expected_current_version_id or instruction.latest_version_number!=body.expected_latest_version_number:
        raise HTTPException(409,'Stale instruction version; refresh before proposing changes')
    if body.details.currency!=instruction.currency: raise HTTPException(422,'Currency cannot change within an instruction registry')
    if active and body.details.fingerprint()==active.fingerprint: raise HTTPException(409,'Proposed details match the active instruction')
    instruction.latest_version_number+=1
    try:
        from app.representatives import owner_workflow
        workflow=owner_workflow(db,current) if reviewed else None
        version=append_version(db,current,instruction,body.details,instruction.latest_version_number,active.id if active else None,workflow_context=workflow)
        result=version_result(db,version,True)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,'Instruction proposal conflicts with another request; refresh before retrying')


@router.post('/instructions/{instruction_id}/changes',status_code=201)
def propose_change(instruction_id:str,body:NewProposal,current:Actor=Depends(mutation),db:Session=Depends(database)):
    return propose_change_impl(instruction_id,body,current,db)

@router.post('/instructions/{instruction_id}/reviewed-changes',status_code=201)
def propose_reviewed_change(instruction_id:str,body:NewProposal,current:Actor=Depends(mutation),db:Session=Depends(database)):
    return propose_change_impl(instruction_id,body,current,db,reviewed=True)

@router.get('/changes/{change_id}')
def get_change(change_id: str,current: Actor=Depends(actor),db: Session=Depends(database)):
    change=db.get(ChangeRequest,change_id)
    if change is None: raise HTTPException(404,'Change request not found')
    instruction=accessible(db,current,change.instruction_id,owner_only=True)
    version=db.get(InstructionVersion,change.version_id)
    return {'id':change.id,'instruction_id':instruction.id,'status':change.status,'proposal':version_result(db,version,True,True)}
