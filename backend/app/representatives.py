"""Independent designation over an established contact; never infer representation from a role."""
import json
from fastapi import APIRouter,Depends,HTTPException,Request,Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.auth import Actor,actor,mutation,database,lock_actor,require_role,require_step_up
from app.governance import Input,PlatformDecision,context,own_org,write_limit,event
from app.auth import account_session,account_mutation
from app.models import (RepresentativeRequest as Nomination,RepresentativeState,TrustedContact,
                        User,Membership,Organization,PlatformAuthority,now)
from app.access_policy import company_identity_allowed

router=APIRouter(prefix='/api/v1')
WORKFLOW='REVIEWED_REPRESENTATIVE'


class Nominate(Input):
    candidate_membership_id:str=Field(min_length=36,max_length=36)
    expected_revision:int=Field(ge=0)
    justification:str=Field(min_length=3,max_length=500)


class Revoke(Input):
    expected_revision:int=Field(ge=1)
    reason:str=Field(min_length=3,max_length=500)


def candidate_eligible(db,user,member,org_id):
    authority=db.get(PlatformAuthority,user.id) if user else None
    return bool(company_identity_allowed(user,member) and not user.demo_compat and user.email_verified_at and user.totp_encrypted
                and member.organization_id==org_id and member.role!='requester' and not (authority and authority.active))


def current_representative(db,organization_id):
    org=db.get(Organization,organization_id,populate_existing=True)
    state=db.get(RepresentativeState,organization_id,populate_existing=True)
    nomination=db.get(Nomination,state.designation_id,populate_existing=True) if state and state.designation_id else None
    if not org or not org.eligible or not state or not nomination or nomination.status!='APPROVED' or nomination.organization_id!=org.id:
        raise HTTPException(409,'Reviewed trusted representative is unavailable')
    user=db.get(User,nomination.candidate_id,populate_existing=True)
    member=db.get(Membership,nomination.membership_id,populate_existing=True)
    contact=db.get(TrustedContact,nomination.contact_id,populate_existing=True)
    if (not candidate_eligible(db,user,member,org.id) or member.user_id!=user.id or user.auth_revision!=nomination.user_revision
        or member.auth_revision!=nomination.membership_revision or org.auth_revision!=nomination.organization_revision
        or not contact or not contact.active or contact.organization_id!=org.id or contact.auth_revision!=nomination.contact_revision):
        raise HTTPException(409,'Reviewed trusted representative authority changed; new independent designation required')
    return state,nomination,user,member,contact


def owner_workflow(db,current,*,initiator_id=None,report_id=None):
    state,nomination,user,member,contact=current_representative(db,current.organization.id)
    initiator_id=initiator_id or current.user.id
    if user.id in {current.user.id,initiator_id}: raise HTTPException(403,'Initiator and owner requester cannot be their own trusted representative')
    snapshot={'designation_id':nomination.id,'representative_revision':state.revision,'organization_id':current.organization.id,
              'representative_id':user.id,'user_revision':user.auth_revision,'membership_id':member.id,
              'membership_revision':member.auth_revision,'organization_revision':current.organization.auth_revision,
              'contact_id':contact.id,'contact_revision':contact.auth_revision,'label':contact.label,'channel':contact.channel,
              'source':WORKFLOW}
    return {'designation_id':nomination.id,'representative_revision':state.revision,'initiator_id':initiator_id,
            'origin':'BUYER_REPORT' if report_id else 'OWNER','report_id':report_id,'snapshot':json.dumps(snapshot,sort_keys=True)}


def nomination_view(db,row):
    org=db.get(Organization,row.organization_id)
    candidate=db.get(User,row.candidate_id)
    contact=db.get(TrustedContact,row.contact_id)
    return {'id':row.id,'organization_id':row.organization_id,'organization_name':org.name,'candidate_email':candidate.email,
            'candidate_id':row.candidate_id,'requested_by':row.requested_by,'contact_id':row.contact_id,
            'contact_label':contact.label,'contact_channel':contact.channel,
            'expected_revision':row.expected_revision,'status':row.status,'justification':row.justification,
            'reason':row.reason,'decided_by':row.decided_by,'created_at':row.created_at}


@router.get('/representative')
def status(current:Actor=Depends(actor),db:Session=Depends(database)):
    state=db.get(RepresentativeState,current.organization.id)
    contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==current.organization.id,TrustedContact.active.is_(True)))
    result={'available':False,'revision':state.revision if state else 0,'established_contact_present':contact is not None,
            'activation_blocked_until_upgrade':None}
    try:
        state,nomination,user,member,contact=current_representative(db,current.organization.id)
        result.update(available=True,designation_id=nomination.id,representative_id=user.id,representative_email=user.email,
                      contact={'id':contact.id,'label':contact.label,'channel':contact.channel,'revision':contact.auth_revision})
    except HTTPException as error:
        if error.status_code!=409: raise
    return result


@router.post('/representative/nominations',status_code=201)
def nominate(body:Nominate,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    initial=db.get(Membership,body.candidate_membership_id)
    if not initial: raise HTTPException(404,'Candidate membership unavailable')
    current,users,members=context(db,credentials,org_ids=[own_org(db,credentials)],user_ids=[initial.user_id],mode='reviewer',fresh=True)
    if current.organization.kind!='exporter': raise HTTPException(403,'Account-owning exporter organization required')
    member=members.get(initial.user_id);user=users.get(initial.user_id)
    if not member or member.id!=body.candidate_membership_id or member.organization_id!=current.organization.id:
        raise HTTPException(404,'Candidate membership unavailable')
    if user.id==current.user.id: raise HTTPException(403,'Self-designation is forbidden')
    if not candidate_eligible(db,user,member,current.organization.id): raise HTTPException(409,'Candidate must be an independently eligible real member, not a requester')
    contact=db.scalar(select(TrustedContact).where(TrustedContact.organization_id==current.organization.id,TrustedContact.active.is_(True)))
    if not contact: raise HTTPException(409,'An established contact must be provisioned independently; replacement is unavailable')
    state=db.get(RepresentativeState,current.organization.id)
    if (state.revision if state else 0)!=body.expected_revision: raise HTTPException(409,'Representative authority changed; refresh')
    if db.scalar(select(Nomination.id).where(Nomination.organization_id==current.organization.id,Nomination.status=='PENDING')):
        raise HTTPException(409,'An independent designation review is already pending')
    if not state: db.add(RepresentativeState(organization_id=current.organization.id,revision=0));db.flush()
    row=Nomination(organization_id=current.organization.id,candidate_id=user.id,membership_id=member.id,contact_id=contact.id,
                   user_revision=user.auth_revision,membership_revision=member.auth_revision,organization_revision=current.organization.auth_revision,
                   contact_revision=contact.auth_revision,expected_revision=body.expected_revision,requested_by=current.user.id,
                   requester_user_revision=current.user.auth_revision,requester_membership_revision=current.membership.auth_revision,
                   justification=body.justification)
    db.add(row);db.flush()
    event(db,current,'REPRESENTATIVE_NOMINATED',row.id,body.justification,subject=user.id,org=current.organization.id)
    db.commit();return nomination_view(db,row)


@router.get('/representative/nominations')
def nominations(credentials=Depends(account_session),db:Session=Depends(database)):
    current,_,_=context(db,credentials,org_ids=[own_org(db,credentials)],mode='reviewer')
    return [nomination_view(db,r) for r in db.scalars(select(Nomination).where(Nomination.organization_id==current.organization.id).order_by(Nomination.created_at.desc()).limit(100))]


@router.get('/platform/representative-nominations')
def platform_nominations(credentials=Depends(account_session),db:Session=Depends(database),limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000)):
    context(db,credentials,mode='platform')
    return [nomination_view(db,r) for r in db.scalars(select(Nomination).order_by(Nomination.created_at.desc()).limit(limit).offset(offset))]


@router.post('/platform/representative-nominations/{nomination_id}/decide')
def decide(nomination_id:str,body:PlatformDecision,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    initial=db.get(Nomination,nomination_id)
    if not initial: raise HTTPException(404,'Designation request unavailable')
    current,users,members=context(db,credentials,org_ids=[initial.organization_id],user_ids=[initial.candidate_id,initial.requested_by],mode='platform',fresh=True)
    row=db.scalar(select(Nomination).where(Nomination.id==nomination_id).with_for_update().execution_options(populate_existing=True))
    if current.user.id in {row.candidate_id,row.requested_by}: raise HTTPException(403,'Independent platform reviewer required')
    if row.status!='PENDING': raise HTTPException(409,'Designation request already decided')
    if body.decision=='APPROVE':
        org=db.get(Organization,row.organization_id,populate_existing=True)
        state=db.get(RepresentativeState,row.organization_id,populate_existing=True)
        contact=db.get(TrustedContact,row.contact_id,populate_existing=True)
        user=users.get(row.candidate_id);member=members.get(row.candidate_id)
        nominator=users.get(row.requested_by);nominator_member=members.get(row.requested_by)
        if (not org or not org.eligible or not state or state.revision!=row.expected_revision or org.auth_revision!=row.organization_revision
            or not candidate_eligible(db,user,member,org.id) or member.id!=row.membership_id or user.auth_revision!=row.user_revision
            or member.auth_revision!=row.membership_revision or not contact or not contact.active or contact.organization_id!=org.id
            or contact.auth_revision!=row.contact_revision or not company_identity_allowed(nominator,nominator_member)
            or nominator_member.organization_id!=org.id or nominator_member.role!='reviewer'
            or nominator.auth_revision!=row.requester_user_revision or nominator_member.auth_revision!=row.requester_membership_revision):
            raise HTTPException(409,'Designation authority changed; reject and submit a fresh nomination')
        state.revision+=1;state.designation_id=row.id
    row.status='APPROVED' if body.decision=='APPROVE' else 'REJECTED';row.decided_by=current.user.id;row.reason=body.reason;row.decided_at=now()
    event(db,current,'REPRESENTATIVE_'+row.status,row.id,body.reason,subject=row.candidate_id,org=row.organization_id,
          details={'candidate_id':row.candidate_id,'contact_id':row.contact_id,'representative_revision':row.expected_revision+1 if body.decision=='APPROVE' else None})
    db.commit();return nomination_view(db,row)


@router.post('/representative/revoke')
def revoke(body:Revoke,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    current,_,_=context(db,credentials,org_ids=[own_org(db,credentials)],mode='reviewer',fresh=True)
    state=db.get(RepresentativeState,current.organization.id,populate_existing=True)
    if not state or not state.designation_id or state.revision!=body.expected_revision: raise HTTPException(409,'Representative authority changed or already revoked')
    state.revision+=1;state.designation_id=None
    event(db,current,'REPRESENTATIVE_REVOKED',current.organization.id,body.reason,org=current.organization.id,details={'representative_revision':state.revision})
    db.commit();return {'status':'revoked','revision':state.revision}
