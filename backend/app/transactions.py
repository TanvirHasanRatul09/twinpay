"""Module 4: exact-revision dual-party confirmations, not payment validation."""
import hmac
from fastapi import APIRouter,Depends,HTTPException,Query
from sqlalchemy import select,or_,and_,exists
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.auth import Actor,actor,mutation,database,lock_actor,lock_organizations,require_role,require_step_up,audit
from app.models import Transaction,TransactionRevision,Attestation,PaymentInstruction,InstructionVersion,InstructionAccessGrant,Relationship,Organization,uid
from app.reviews import live_evidence,queue_event
from app.instructions import payload
from app.transaction_payload import CreateTransaction,ReviseTransaction,ConfirmRevision,CancelTransaction,revision_fingerprint,require_exact_revision,confirmation_state

router=APIRouter(prefix='/api/v1')


def access_context(db,exporter_id,buyer_id,relationship_id,instruction_id):
    exporter=db.get(Organization,exporter_id,populate_existing=True)
    buyer=db.get(Organization,buyer_id,populate_existing=True)
    relationship=db.get(Relationship,relationship_id,populate_existing=True)
    instruction=db.get(PaymentInstruction,instruction_id,populate_existing=True)
    grant=db.scalar(select(InstructionAccessGrant).where(InstructionAccessGrant.instruction_id==instruction_id,InstructionAccessGrant.grantee_id==buyer_id,
        InstructionAccessGrant.relationship_id==relationship_id,InstructionAccessGrant.active.is_(True)))
    if not exporter or not buyer or not exporter.eligible or not buyer.eligible or exporter.kind!='exporter' or buyer.kind!='buyer':
        raise HTTPException(404,'Transaction context not available')
    if not relationship or not relationship.active or relationship.exporter_id!=exporter_id or relationship.buyer_id!=buyer_id or not grant:
        raise HTTPException(404,'Transaction context not available')
    if not instruction or instruction.owner_id!=exporter_id:raise HTTPException(404,'Transaction context not available')
    return exporter,buyer,relationship,instruction


def scoped_transaction(db,current,transaction_id,lock=False):
    query=select(Transaction).where(Transaction.id==transaction_id,or_(Transaction.exporter_id==current.organization.id,Transaction.buyer_id==current.organization.id))
    if lock:query=query.with_for_update().execution_options(populate_existing=True)
    transaction=db.scalar(query)
    if not transaction:raise HTTPException(404,'Transaction not found')
    access_context(db,transaction.exporter_id,transaction.buyer_id,transaction.relationship_id,transaction.instruction_id)
    return transaction


def locked_transaction(db,current,transaction_id):
    require_role(current,{'operator'})
    existing=scoped_transaction(db,current,transaction_id)
    # Both party scopes precede identity and registry locks, in stable order.
    lock_organizations(db,[existing.exporter_id,existing.buyer_id])
    current=lock_actor(db,current)
    require_role(current,{'operator'});require_step_up(current)
    instruction=db.scalar(select(PaymentInstruction).where(PaymentInstruction.id==existing.instruction_id).with_for_update().execution_options(populate_existing=True))
    transaction=scoped_transaction(db,current,transaction_id,lock=True)
    return current,transaction,instruction


def active_binding(db,instruction,expected_version_id,currency):
    if instruction.current_version_id!=str(expected_version_id):raise HTTPException(409,'Instruction changed; refresh and review the current approved bank details')
    version=db.get(InstructionVersion,instruction.current_version_id,populate_existing=True)
    if not version or version.status!='ACTIVE' or version.instruction_id!=instruction.id:raise HTTPException(409,'Instruction is not active')
    details=payload(version)
    if currency!=instruction.currency or details.currency!=currency:raise HTTPException(422,'Transaction currency must match the payment instruction')
    return version


def verified_revision(db,transaction,revision):
    if not revision or revision.transaction_id!=transaction.id or revision.instruction_id!=transaction.instruction_id:
        raise HTTPException(503,'Transaction revision integrity check failed')
    version=db.get(InstructionVersion,revision.instruction_version_id)
    if not version or version.instruction_id!=revision.instruction_id or version.fingerprint!=revision.instruction_fingerprint:
        raise HTTPException(503,'Instruction binding integrity check failed')
    details=payload(version)
    if details.currency!=revision.currency or not hmac.compare_digest(revision_fingerprint(transaction,revision),revision.fingerprint):
        raise HTTPException(503,'Transaction revision integrity check failed')
    return version,details


def append_revision(db,current,transaction,body,version):
    revision=TransactionRevision(transaction_id=transaction.id,number=transaction.latest_revision_number,invoice=body.invoice,amount=body.amount,currency=body.currency,
        instruction_id=transaction.instruction_id,instruction_version_id=version.id,instruction_fingerprint=version.fingerprint,created_by=current.user.id)
    revision.fingerprint=revision_fingerprint(transaction,revision)
    db.add(revision);db.flush()
    transaction.current_revision_id=revision.id
    audit(db,current,'TRANSACTION_REVISION_CREATED',revision.id)
    return revision


def confirmation_evidence(db,transaction,revision):
    records=db.scalars(select(Attestation).where(Attestation.transaction_id==transaction.id,Attestation.revision_id==revision.id).order_by(Attestation.created_at,Attestation.id)).all()
    history=[]
    for record in records:
        authorized=record.organization_id in (transaction.exporter_id,transaction.buyer_id) and record.fingerprint==revision.fingerprint and live_evidence(db,record.actor_id,record.organization_id,'operator',record.user_revision,record.membership_revision)
        history.append({'id':record.id,'organization_id':record.organization_id,'created_at':record.created_at,'fingerprint':record.fingerprint,'currently_authorized':bool(authorized)})
    return history


def revision_result(db,transaction,revision):
    version,details=verified_revision(db,transaction,revision)
    evidence=confirmation_evidence(db,transaction,revision)
    confirmed={e['organization_id'] for e in evidence if e['currently_authorized']}
    instruction=db.get(PaymentInstruction,transaction.instruction_id,populate_existing=True)
    is_current=transaction.current_revision_id==revision.id
    state=confirmation_state(transaction.status,is_current,instruction.current_version_id,revision.instruction_version_id,version.status,confirmed,transaction.exporter_id,transaction.buyer_id)
    return {'id':revision.id,'number':revision.number,'invoice':revision.invoice,'amount':format(revision.amount,'.2f'),'currency':revision.currency,'fingerprint':revision.fingerprint,
        'instruction_id':revision.instruction_id,'instruction_version_id':revision.instruction_version_id,'instruction_version_number':version.number,'instruction_fingerprint':revision.instruction_fingerprint,
        'bank_details':details.model_dump(),'created_at':revision.created_at,'is_current':is_current,'confirmation_status':state,
        'exporter_confirmed':transaction.exporter_id in confirmed,'buyer_confirmed':transaction.buyer_id in confirmed,'attestations':evidence}


def transaction_result(db,transaction,history=False):
    exporter=db.get(Organization,transaction.exporter_id);buyer=db.get(Organization,transaction.buyer_id)
    current=db.get(TransactionRevision,transaction.current_revision_id) if transaction.current_revision_id else None
    result={'id':transaction.id,'exporter':{'id':exporter.id,'name':exporter.name},'buyer':{'id':buyer.id,'name':buyer.name},'status':transaction.status,
        'instruction_id':transaction.instruction_id,'current_revision_id':transaction.current_revision_id,'latest_revision_number':transaction.latest_revision_number,'created_at':transaction.created_at,
        'current_revision':revision_result(db,transaction,current) if current else None,'payment_validation_available':True,'revalidation_required':transaction.revalidation_required,'revalidation_reason':transaction.revalidation_reason,'revalidation_at':transaction.revalidation_at,'required_instruction_version_id':transaction.required_instruction_version_id,
        'notice':'Confirmation binds this exact transaction revision. It does not execute a payment or prove bank ownership.'}
    if history:
        rows=db.scalars(select(TransactionRevision).where(TransactionRevision.transaction_id==transaction.id).order_by(TransactionRevision.number)).all()
        result['revisions']=[revision_result(db,transaction,r) for r in rows]
    return result


def queue_parties(db,event,transaction,ref):
    for org_id in (transaction.exporter_id,transaction.buyer_id):queue_event(db,event,org_id,ref)


@router.get('/transaction-options')
def transaction_options(current: Actor=Depends(actor),db: Session=Depends(database)):
    if current.organization.kind!='exporter':return {'can_create':False,'options':[]}
    rows=db.execute(select(Relationship,Organization,PaymentInstruction,InstructionVersion).select_from(Relationship).join(Organization,Organization.id==Relationship.buyer_id)
        .join(InstructionAccessGrant,and_(InstructionAccessGrant.relationship_id==Relationship.id,InstructionAccessGrant.grantee_id==Relationship.buyer_id))
        .join(PaymentInstruction,PaymentInstruction.id==InstructionAccessGrant.instruction_id)
        .join(InstructionVersion,and_(InstructionVersion.id==PaymentInstruction.current_version_id,InstructionVersion.instruction_id==PaymentInstruction.id))
        .where(Relationship.exporter_id==current.organization.id,Relationship.active.is_(True),Organization.kind=='buyer',Organization.eligible.is_(True),InstructionAccessGrant.active.is_(True),
            PaymentInstruction.owner_id==current.organization.id,InstructionVersion.status=='ACTIVE').order_by(Organization.name,PaymentInstruction.currency).limit(100)).all()
    return {'can_create':current.membership.role=='operator','options':[{'buyer_id':buyer.id,'buyer_name':buyer.name,'instruction_id':instruction.id,'instruction_label':instruction.label,'currency':instruction.currency,
        'instruction_version_id':version.id,'instruction_version_number':version.number,'instruction_fingerprint':version.fingerprint} for relationship,buyer,instruction,version in rows]}


@router.post('/transactions',status_code=201)
def create_transaction(body: CreateTransaction,current: Actor=Depends(mutation),db: Session=Depends(database)):
    require_role(current,{'operator'})
    if current.organization.kind!='exporter':raise HTTPException(403,'Only the exporter operator can create a transaction')
    buyer_id=str(body.buyer_id)
    lock_organizations(db,[current.organization.id,buyer_id]);current=lock_actor(db,current)
    require_role(current,{'operator'});require_step_up(current)
    relationship=db.scalar(select(Relationship).where(Relationship.exporter_id==current.organization.id,Relationship.buyer_id==buyer_id,Relationship.active.is_(True)))
    if not relationship:raise HTTPException(404,'Transaction context not available')
    exporter,buyer,relationship,instruction=access_context(db,current.organization.id,buyer_id,relationship.id,str(body.instruction_id))
    instruction=db.scalar(select(PaymentInstruction).where(PaymentInstruction.id==instruction.id).with_for_update().execution_options(populate_existing=True))
    version=active_binding(db,instruction,body.instruction_version_id,body.currency)
    transaction=Transaction(exporter_id=exporter.id,buyer_id=buyer.id,relationship_id=relationship.id,instruction_id=instruction.id,client_request_id=str(body.client_request_id),created_by=current.user.id)
    try:
        db.add(transaction);db.flush()
        append_revision(db,current,transaction,body,version)
        audit(db,current,'TRANSACTION_CREATED',transaction.id)
        queue_parties(db,'TRANSACTION_CREATED',transaction,transaction.id)
        db.flush();result=transaction_result(db,transaction,True);db.commit()
        return result
    except IntegrityError:
        db.rollback();raise HTTPException(409,'Duplicate transaction request or conflicting state; refresh before retrying')


@router.get('/transactions')
def list_transactions(current: Actor=Depends(actor),db: Session=Depends(database),offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=100)):
    # Filter relationship/grant eligibility in SQL before applying pagination.
    grant=exists(select(InstructionAccessGrant.id).where(InstructionAccessGrant.instruction_id==Transaction.instruction_id,InstructionAccessGrant.grantee_id==Transaction.buyer_id,
        InstructionAccessGrant.relationship_id==Transaction.relationship_id,InstructionAccessGrant.active.is_(True)))
    owner_eligible=exists(select(Organization.id).where(Organization.id==Transaction.exporter_id,Organization.eligible.is_(True),Organization.kind=='exporter'))
    buyer_eligible=exists(select(Organization.id).where(Organization.id==Transaction.buyer_id,Organization.eligible.is_(True),Organization.kind=='buyer'))
    rows=db.scalars(select(Transaction).join(Relationship,Relationship.id==Transaction.relationship_id).join(PaymentInstruction,PaymentInstruction.id==Transaction.instruction_id)
        .where(or_(Transaction.exporter_id==current.organization.id,Transaction.buyer_id==current.organization.id),Relationship.active.is_(True),Relationship.exporter_id==Transaction.exporter_id,
            Relationship.buyer_id==Transaction.buyer_id,PaymentInstruction.owner_id==Transaction.exporter_id,grant,owner_eligible,buyer_eligible)
        .order_by(Transaction.created_at.desc(),Transaction.id).offset(offset).limit(limit)).all()
    return [transaction_result(db,t) for t in rows]


@router.get('/transactions/{transaction_id}')
def get_transaction(transaction_id: str,current: Actor=Depends(actor),db: Session=Depends(database)):
    return transaction_result(db,scoped_transaction(db,current,transaction_id),True)


@router.post('/transactions/{transaction_id}/revisions',status_code=201)
def revise_transaction(transaction_id: str,body: ReviseTransaction,current: Actor=Depends(mutation),db: Session=Depends(database)):
    current,transaction,instruction=locked_transaction(db,current,transaction_id)
    if current.organization.id!=transaction.exporter_id:raise HTTPException(403,'Only the exporter operator can revise this transaction')
    if transaction.status!='OPEN':raise HTTPException(409,'Transaction is not open')
    if transaction.current_revision_id!=str(body.expected_revision_id):raise HTTPException(409,'Transaction revision changed; refresh before revising')
    old=db.get(TransactionRevision,transaction.current_revision_id);verified_revision(db,transaction,old)
    version=active_binding(db,instruction,body.instruction_version_id,body.currency)
    if (old.invoice,old.amount,old.currency,old.instruction_version_id)==(body.invoice,body.amount,body.currency,version.id):raise HTTPException(409,'No transaction details changed')
    try:
        transaction.latest_revision_number+=1;db.flush()
        revision=append_revision(db,current,transaction,body,version)
        transaction.revalidation_required=False;transaction.revalidation_reason=None;transaction.revalidation_at=None;transaction.required_instruction_version_id=None
        queue_parties(db,'TRANSACTION_REVISED',transaction,revision.id)
        db.flush();result=transaction_result(db,transaction,True);db.commit()
        return result
    except IntegrityError:
        db.rollback();raise HTTPException(409,'Conflicting transaction revision; refresh before retrying')


@router.post('/transactions/{transaction_id}/attest',status_code=201)
def attest_transaction(transaction_id: str,body: ConfirmRevision,current: Actor=Depends(mutation),db: Session=Depends(database)):
    current,transaction,instruction=locked_transaction(db,current,transaction_id)
    if transaction.status!='OPEN':raise HTTPException(409,'Transaction is not open')
    revision=db.get(TransactionRevision,transaction.current_revision_id)
    verified_revision(db,transaction,revision);require_exact_revision(transaction,revision,body.revision_id,body.fingerprint)
    active_binding(db,instruction,revision.instruction_version_id,revision.currency)
    evidence=confirmation_evidence(db,transaction,revision)
    if any(e['organization_id']==current.organization.id and e['currently_authorized'] for e in evidence):raise HTTPException(409,'Your organization already confirmed this exact revision')
    record=Attestation(transaction_id=transaction.id,revision_id=revision.id,organization_id=current.organization.id,actor_id=current.user.id,
        user_revision=current.user.auth_revision,membership_revision=current.membership.auth_revision,fingerprint=revision.fingerprint)
    try:
        db.add(record);db.flush();audit(db,current,'ATTESTATION_COMPLETED',record.id)
        queue_parties(db,'TRANSACTION_ATTESTED',transaction,record.id)
        result=transaction_result(db,transaction,True);db.commit();return result
    except IntegrityError:
        db.rollback();raise HTTPException(409,'Duplicate or conflicting confirmation; refresh before retrying')


@router.post('/transactions/{transaction_id}/cancel')
def cancel_transaction(transaction_id: str,body: CancelTransaction,current: Actor=Depends(mutation),db: Session=Depends(database)):
    current,transaction,instruction=locked_transaction(db,current,transaction_id)
    if current.organization.id!=transaction.exporter_id:raise HTTPException(403,'Only the exporter operator can cancel this transaction')
    if transaction.status!='OPEN':raise HTTPException(409,'Transaction is not open')
    if transaction.current_revision_id!=str(body.expected_revision_id):raise HTTPException(409,'Transaction revision changed; refresh before cancellation')
    transaction.status='CANCELLED';audit(db,current,'TRANSACTION_CANCELLED',transaction.id);queue_parties(db,'TRANSACTION_CANCELLED',transaction,transaction.id)
    db.flush();result=transaction_result(db,transaction,True);db.commit();return result


@router.post('/transactions/{transaction_id}/close')
def disabled_close(transaction_id: str,current: Actor=Depends(mutation),db: Session=Depends(database)):
    scoped_transaction(db,current,transaction_id)
    raise HTTPException(409,'Transaction closure is unavailable in this MVP; confirmation does not prove bank settlement')
