"""Fresh validation snapshots and synchronous revalidation markers. No AppLink sending."""
from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field,field_validator
from sqlalchemy import select,or_
from sqlalchemy.orm import Session
from app.auth import Actor,actor,mutation,database,lock_actor,lock_organizations,require_role,require_step_up,audit
from app.models import Transaction,TransactionRevision,PaymentInstruction,InstructionVersion,ValidationRecord,InstructionSuspension,InstructionAccessGrant,Relationship,Organization,NotificationOutbox,now
from app.transaction_payload import ConfirmRevision,require_exact_revision
from app.transactions import access_context,verified_revision,confirmation_evidence
from app.instructions import accessible
from app.reviews import queue_event
from app.validation_policy import validation_outcome

router=APIRouter(prefix='/api/v1')

class SuspendInstruction(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_version_id: UUID
    reason: str=Field(min_length=5,max_length=200)

    @field_validator('reason')
    @classmethod
    def meaningful_reason(cls,value):
        value=value.strip()
        if len(value)<5:raise ValueError('A meaningful suspension reason is required')
        return value


def validation_scope(db,current,transaction_id,lock=False):
    query=select(Transaction).where(Transaction.id==transaction_id,or_(Transaction.exporter_id==current.organization.id,Transaction.buyer_id==current.organization.id))
    if lock:query=query.with_for_update().execution_options(populate_existing=True)
    transaction=db.scalar(query)
    if transaction is None:raise HTTPException(403,'Validation access not permitted')
    try:
        access_context(db,transaction.exporter_id,transaction.buyer_id,transaction.relationship_id,transaction.instruction_id)
    except HTTPException:
        raise HTTPException(403,'Validation access not permitted')
    return transaction


def locked_validation(db,current,transaction_id):
    initial=validation_scope(db,current,transaction_id)
    lock_organizations(db,[initial.exporter_id,initial.buyer_id])
    current=lock_actor(db,current)
    instruction=db.scalar(select(PaymentInstruction).where(PaymentInstruction.id==initial.instruction_id).with_for_update().execution_options(populate_existing=True))
    transaction=validation_scope(db,current,transaction_id,lock=True)
    if not instruction or instruction.owner_id!=transaction.exporter_id:raise HTTPException(403,'Validation access not permitted')
    return current,transaction,instruction


def receipt(record,revision_number=None):
    return {'id':record.id,'transaction_id':record.transaction_id,'revision_id':record.revision_id,'revision_number':revision_number,'fingerprint':record.fingerprint,
        'bound_instruction_version_id':record.bound_instruction_version_id,'current_instruction_version_id':record.current_instruction_version_id,
        'outcome':record.outcome,'reason_codes':record.reason_codes,'exporter_confirmed':record.exporter_confirmed,'buyer_confirmed':record.buyer_confirmed,'checked_at':record.checked_at,
        'notice':'Point-in-time instruction and confirmation check only. Not bank ownership proof, payment execution or settlement. Check again before relying on a later state.'}


@router.post('/transactions/{transaction_id}/validate')
def validate_transaction(transaction_id: str,body: ConfirmRevision,current: Actor=Depends(mutation),db: Session=Depends(database)):
    current,transaction,instruction=locked_validation(db,current,transaction_id)
    revision=db.get(TransactionRevision,transaction.current_revision_id,populate_existing=True)
    verified_revision(db,transaction,revision)
    require_exact_revision(transaction,revision,body.revision_id,body.fingerprint)
    if revision.currency!=instruction.currency:raise HTTPException(503,'Transaction currency integrity check failed')
    current_version=db.get(InstructionVersion,instruction.current_version_id,populate_existing=True) if instruction.current_version_id else None
    if current_version and current_version.instruction_id!=instruction.id:raise HTTPException(503,'Instruction ownership integrity check failed')
    evidence=confirmation_evidence(db,transaction,revision)
    confirmed={e['organization_id'] for e in evidence if e['currently_authorized']}
    exporter_confirmed=transaction.exporter_id in confirmed;buyer_confirmed=transaction.buyer_id in confirmed
    outcome,reasons=validation_outcome(transaction.status,revision.instruction_version_id,instruction.current_version_id,current_version.status if current_version else None,exporter_confirmed,buyer_confirmed)
    record=ValidationRecord(transaction_id=transaction.id,revision_id=revision.id,actor_id=current.user.id,organization_id=current.organization.id,
        user_revision=current.user.auth_revision,membership_revision=current.membership.auth_revision,fingerprint=revision.fingerprint,bound_instruction_version_id=revision.instruction_version_id,
        current_instruction_version_id=instruction.current_version_id,outcome=outcome,reason_codes=reasons,exporter_confirmed=exporter_confirmed,buyer_confirmed=buyer_confirmed)
    db.add(record);db.flush();audit(db,current,'VALIDATION_PERFORMED',record.id)
    result=receipt(record,revision.number);db.commit();return result


@router.get('/transactions/{transaction_id}/validations')
def validation_history(transaction_id: str,current: Actor=Depends(actor),db: Session=Depends(database)):
    validation_scope(db,current,transaction_id)
    rows=db.scalars(select(ValidationRecord).where(ValidationRecord.transaction_id==transaction_id).order_by(ValidationRecord.checked_at.desc(),ValidationRecord.id).limit(50)).all()
    return {'historical_snapshots':True,'records':[receipt(row) for row in rows]}


def notification_allowed(db,transaction,buyer_id):
    buyer=db.get(Organization,buyer_id)
    relationship=db.get(Relationship,transaction.relationship_id)
    grant=db.scalar(select(InstructionAccessGrant.id).where(InstructionAccessGrant.instruction_id==transaction.instruction_id,InstructionAccessGrant.grantee_id==buyer_id,
        InstructionAccessGrant.relationship_id==transaction.relationship_id,InstructionAccessGrant.active.is_(True)))
    return bool(buyer and buyer.eligible and relationship and relationship.active and relationship.exporter_id==transaction.exporter_id and relationship.buyer_id==buyer_id and grant)


def mark_revalidation(db,current,instruction,reason,target_version_id):
    query=select(Transaction).join(TransactionRevision,TransactionRevision.id==Transaction.current_revision_id).where(Transaction.instruction_id==instruction.id,Transaction.status=='OPEN')
    if reason=='INSTRUCTION_CHANGED':query=query.where(TransactionRevision.instruction_version_id!=target_version_id)
    rows=db.scalars(query.order_by(Transaction.id).with_for_update(of=Transaction).execution_options(populate_existing=True)).all()
    for transaction in rows:
        transaction.revalidation_required=True;transaction.revalidation_reason=reason;transaction.revalidation_at=now();transaction.required_instruction_version_id=target_version_id
        audit(db,current,'TRANSACTION_REVALIDATION_REQUIRED',transaction.id)
        recipients=[transaction.exporter_id]
        if notification_allowed(db,transaction,transaction.buyer_id):recipients.append(transaction.buyer_id)
        for organization_id in recipients:
            queue_event(db,'TRANSACTION_REVALIDATION_REQUIRED',organization_id,transaction.id,event_key='REVALIDATION:'+transaction.id+':'+target_version_id+':'+reason+':'+organization_id)
    return len(rows)


@router.post('/instructions/{instruction_id}/suspend')
def suspend_instruction(instruction_id: str,body: SuspendInstruction,current: Actor=Depends(mutation),db: Session=Depends(database)):
    require_role(current,{'approver','reviewer'})
    current=lock_actor(db,current);require_role(current,{'approver','reviewer'});require_step_up(current)
    instruction=accessible(db,current,instruction_id,owner_only=True,lock=True)
    if instruction.current_version_id!=str(body.expected_version_id):raise HTTPException(409,'Current instruction changed; refresh before suspension')
    version=db.scalar(select(InstructionVersion).where(InstructionVersion.id==instruction.current_version_id).with_for_update().execution_options(populate_existing=True))
    if not version or version.status!='ACTIVE':raise HTTPException(409,'Only the current active instruction can be suspended')
    record=InstructionSuspension(instruction_id=instruction.id,version_id=version.id,actor_id=current.user.id,organization_id=current.organization.id,
        user_revision=current.user.auth_revision,membership_revision=current.membership.auth_revision,reason=body.reason)
    db.add(record);version.status='SUSPENDED';db.flush()
    affected=mark_revalidation(db,current,instruction,'INSTRUCTION_SUSPENDED',version.id)
    audit(db,current,'INSTRUCTION_SUSPENDED',record.id);queue_event(db,'INSTRUCTION_SUSPENDED',instruction.owner_id,record.id)
    db.commit()
    return {'status':'SUSPENDED','instruction_id':instruction.id,'version_id':version.id,'affected_open_transactions':affected,'replacement_available':False,'notification_status':'SEE_NOTIFICATION_HISTORY'}
