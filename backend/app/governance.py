"""Independent platform and organization approvals. No public organization directory."""
import secrets
from datetime import timedelta
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException,Request,Query
from pydantic import BaseModel,ConfigDict,Field
from sqlalchemy import select,delete,or_
from sqlalchemy.orm import Session
from app.auth import (database,account_session,account_mutation,rate_limit,lock_organizations,
                      Actor,require_step_up)
from app.models import (User,Membership,Organization,SessionRecord,PlatformAuthority,
                        OrganizationApplication as Application,OrganizationInvitation as Invitation,
                        GovernanceEvent,AuditEvent,now)
from app.security import digest
from app.access_policy import company_identity_allowed,ROLES
from app.email_identity import EmailInput

router=APIRouter(prefix='/api/v1')
Role=Literal['requester','verifier','approver','operator','reviewer']


class Input(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)


class CreateApplication(Input):
    name:str=Field(min_length=2,max_length=160)
    kind:Literal['exporter','buyer']
    justification:str=Field(min_length=3,max_length=500)


class JoinApplication(Input):
    invitation:str=Field(min_length=43,max_length=43,pattern=r'^[A-Za-z0-9_-]{43}$')
    requested_role:Role
    justification:str=Field(min_length=3,max_length=500)


class Decision(Input):
    decision:Literal['APPROVE','REJECT']
    assigned_role:Role|None=None
    reason:str=Field(min_length=3,max_length=500)


class PlatformDecision(Input):
    decision:Literal['APPROVE','REJECT']
    reason:str=Field(min_length=3,max_length=500)


class Invite(EmailInput):
    hours:int=Field(default=24,ge=1,le=72)


class Assignment(Input):
    expected_revision:int=Field(ge=1)
    role:Role
    active:bool
    reason:str=Field(min_length=3,max_length=500)


class OrganizationStatus(Input):
    expected_revision:int=Field(ge=1)
    eligible:bool
    reason:str=Field(min_length=3,max_length=500)


def write_limit(db,request,credentials):
    rate_limit(db,'governance:ip:'+(request.client.host if request.client else 'unknown'),60)
    rate_limit(db,'governance:user:'+credentials[0].id,30)


def context(db,credentials,*,org_ids=(),user_ids=(),mode='account',fresh=False):
    """Same organization -> sorted users -> memberships -> session order as payments."""
    lock_organizations(db,[value for value in org_ids if value])
    caller_id=credentials[0].id
    ids=sorted(set([caller_id,*user_ids]))
    users={u.id:u for u in db.scalars(select(User).where(User.id.in_(ids)).order_by(User.id).with_for_update().execution_options(populate_existing=True))}
    members={m.user_id:m for m in db.scalars(select(Membership).where(Membership.user_id.in_(ids)).order_by(Membership.user_id).with_for_update().execution_options(populate_existing=True))}
    record=db.scalar(select(SessionRecord).where(SessionRecord.token_hash==digest(credentials[2])).with_for_update().execution_options(populate_existing=True))
    user=users.get(caller_id)
    if not user or not user.active or not record or record.user_id!=caller_id or record.expires_at<=now() or record.user_revision!=user.auth_revision:
        raise HTTPException(401,'Session revoked')
    member=members.get(caller_id)
    authority=db.get(PlatformAuthority,caller_id,populate_existing=True)
    platform=bool(authority and authority.active)
    organization=db.get(Organization,member.organization_id,populate_existing=True) if member else None
    if mode=='reviewer':
        if platform or not company_identity_allowed(user,member) or member.role!='reviewer':
            raise HTTPException(403,'Organization reviewer required')
        if not organization or not organization.eligible: raise HTTPException(403,'Organization suspended or unavailable')
        if member.organization_id not in org_ids: raise HTTPException(409,'Organization authority changed; refresh')
        if record.membership_revision!=member.auth_revision: raise HTTPException(401,'Session revoked')
    else:
        if user.demo_compat or not user.email_verified_at or not user.totp_encrypted:
            raise HTTPException(403,'Verified email and enrolled MFA required')
        if mode=='platform':
            if not platform or (member and member.active): raise HTTPException(403,'Independent platform authority required')
        elif platform:
            raise HTTPException(403,'Platform administrators cannot apply for company roles')
    current=Actor(user,member,organization,record,credentials[2])
    if fresh: require_step_up(current)
    return current,users,members


def own_org(db,credentials):
    member=db.scalar(select(Membership).where(Membership.user_id==credentials[0].id))
    return member.organization_id if member else None


def event(db,current,action,ref,reason,*,subject=None,org=None,details=None):
    db.add(GovernanceEvent(actor_id=current.user.id,subject_id=subject,organization_id=org,
                           event=action,object_ref=ref,reason=reason,details=details or {}))


def authority_snapshot(user,member):
    return {'role':member.role,'active':member.active,'user_revision':user.auth_revision,'membership_revision':member.auth_revision}


def invalidate(db,user,member,*,current,reason,previous=None):
    previous=previous or authority_snapshot(user,member)
    user.auth_revision+=1
    member.auth_revision+=1
    db.execute(delete(SessionRecord).where(SessionRecord.user_id==user.id))
    db.add(AuditEvent(organization_id=member.organization_id,actor_id=current.user.id,event='EVIDENCE_INVALIDATED',object_ref=member.id))
    event(db,current,'AUTHORITY_CHANGED',member.id,reason,subject=user.id,org=member.organization_id,
          details={'previous':previous,'current':authority_snapshot(user,member)})


def application_view(db,row):
    organization=db.get(Organization,row.organization_id) if row.organization_id else None
    return {'id':row.id,'applicant_email':db.get(User,row.user_id).email,'kind':row.kind,
            'name':row.name,'organization_kind':row.organization_kind,'requested_role':row.requested_role,
            'justification':row.justification,'status':row.status,'assigned_role':row.assigned_role,
            'reason':row.reason,'created_at':row.created_at,'decided_at':row.decided_at,
            'organization_id':row.organization_id,'organization_suspended':bool(organization and not organization.eligible)}


def pending_guard(db,user,member):
    if member and member.active: raise HTTPException(409,'An active company role already exists')
    if db.scalar(select(Application.id).where(Application.user_id==user.id,Application.status=='PENDING')):
        raise HTTPException(409,'An application is already pending')


@router.post('/account/applications/create-organization',status_code=201)
def apply_create(body:CreateApplication,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    current,_,members=context(db,credentials,fresh=True)
    member=members.get(current.user.id)
    pending_guard(db,current.user,member)
    if member: raise HTTPException(409,'Existing membership must be managed in its organization; organization transfers are unavailable')
    row=Application(user_id=current.user.id,kind='CREATE',name=body.name,organization_kind=body.kind,
                    requested_role='reviewer',justification=body.justification,
                    prior_organization_id=member.organization_id if member else None,
                    prior_membership_revision=member.auth_revision if member else 0)
    db.add(row);db.flush()
    event(db,current,'ORGANIZATION_APPLICATION_SUBMITTED',row.id,body.justification,subject=current.user.id)
    db.commit()
    return application_view(db,row)


@router.post('/account/applications/join',status_code=201)
def apply_join(body:JoinApplication,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    invitation=db.scalar(select(Invitation).where(Invitation.token_hash==digest(body.invitation)))
    if not invitation: raise HTTPException(404,'Invitation unavailable')
    current,users,members=context(db,credentials,org_ids=[invitation.organization_id],user_ids=[invitation.issuer_id],fresh=True)
    invitation=db.scalar(select(Invitation).where(Invitation.id==invitation.id).with_for_update().execution_options(populate_existing=True))
    org=db.get(Organization,invitation.organization_id,populate_existing=True)
    issuer=users.get(invitation.issuer_id);issuer_member=members.get(invitation.issuer_id)
    authority=db.get(PlatformAuthority,invitation.issuer_id)
    if (not org or not org.eligible or invitation.revoked or invitation.used_at or invitation.expires_at<=now()
        or invitation.email!=current.user.email.strip().lower() or not company_identity_allowed(issuer,issuer_member)
        or issuer_member.organization_id!=org.id or issuer_member.role!='reviewer'
        or (authority and authority.active) or issuer.auth_revision!=invitation.issuer_user_revision
        or issuer_member.auth_revision!=invitation.issuer_membership_revision):
        raise HTTPException(404,'Invitation unavailable')
    if body.requested_role not in ROLES[org.kind]: raise HTTPException(422,'Role is not allowed for this organization kind')
    member=members.get(current.user.id);pending_guard(db,current.user,member)
    if member and member.organization_id!=org.id: raise HTTPException(409,'Organization transfers are unavailable in the MVP')
    row=Application(user_id=current.user.id,kind='JOIN',organization_id=org.id,name=org.name,organization_kind=org.kind,
                    requested_role=body.requested_role,justification=body.justification,
                    prior_organization_id=member.organization_id if member else None,
                    prior_membership_revision=member.auth_revision if member else 0)
    invitation.used_at=now();db.add(row);db.flush()
    event(db,current,'MEMBERSHIP_APPLICATION_SUBMITTED',row.id,body.justification,subject=current.user.id,org=org.id)
    db.commit()
    return application_view(db,row)


@router.get('/account/applications')
def applications(credentials=Depends(account_session),db:Session=Depends(database),limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000)):
    current,_,_=context(db,credentials)
    return [application_view(db,row) for row in db.scalars(select(Application).where(Application.user_id==current.user.id).order_by(Application.created_at.desc(),Application.id).limit(limit).offset(offset))]


@router.post('/governance/invitations',status_code=201)
def invite(body:Invite,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    current,_,_=context(db,credentials,org_ids=[own_org(db,credentials)],mode='reviewer',fresh=True)
    raw=secrets.token_urlsafe(32)
    row=Invitation(organization_id=current.organization.id,email=body.email,token_hash=digest(raw),issuer_id=current.user.id,
                   issuer_user_revision=current.user.auth_revision,issuer_membership_revision=current.membership.auth_revision,
                   expires_at=now()+timedelta(hours=body.hours))
    db.add(row);db.flush()
    event(db,current,'INVITATION_CREATED',row.id,'Email-bound invitation issued',org=current.organization.id)
    db.commit()
    return {'id':row.id,'invitation':raw,'email':row.email,'expires_at':row.expires_at,
            'message':'Share privately with the intended recipient. This invitation requests review; it does not grant access.'}


@router.get('/governance/invitations')
def invitations(credentials=Depends(account_session),db:Session=Depends(database)):
    current,_,_=context(db,credentials,org_ids=[own_org(db,credentials)],mode='reviewer')
    return [{'id':r.id,'email':r.email,'expires_at':r.expires_at,'used':r.used_at is not None,'revoked':r.revoked}
            for r in db.scalars(select(Invitation).where(Invitation.organization_id==current.organization.id).order_by(Invitation.expires_at.desc()).limit(100))]


@router.post('/governance/invitations/{invitation_id}/revoke')
def revoke_invitation(invitation_id:str,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    current,_,_=context(db,credentials,org_ids=[own_org(db,credentials)],mode='reviewer',fresh=True)
    row=db.scalar(select(Invitation).where(Invitation.id==invitation_id,Invitation.organization_id==current.organization.id).with_for_update())
    if not row: raise HTTPException(404,'Invitation unavailable')
    if row.revoked or row.used_at: raise HTTPException(409,'Invitation already finalized')
    row.revoked=True
    event(db,current,'INVITATION_REVOKED',row.id,'Invitation revoked',org=current.organization.id)
    db.commit();return {'status':'revoked'}


@router.get('/governance/applications')
def review_applications(credentials=Depends(account_session),db:Session=Depends(database),limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000)):
    current,_,_=context(db,credentials,org_ids=[own_org(db,credentials)],mode='reviewer')
    return [application_view(db,row) for row in db.scalars(select(Application).where(Application.organization_id==current.organization.id,Application.kind=='JOIN').order_by(Application.created_at.desc(),Application.id).limit(limit).offset(offset))]


@router.get('/platform/applications')
def platform_applications(credentials=Depends(account_session),db:Session=Depends(database),limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000)):
    context(db,credentials,mode='platform')
    return [application_view(db,row) for row in db.scalars(select(Application).where(Application.kind=='CREATE').order_by(Application.created_at.desc(),Application.id).limit(limit).offset(offset))]


def decide(db,credentials,application_id,decision,reason,assigned_role,*,platform=False):
    initial=db.get(Application,application_id)
    if not initial: raise HTTPException(404,'Application unavailable')
    scope=own_org(db,credentials) if not platform else initial.organization_id
    current,users,members=context(db,credentials,org_ids=[scope,initial.prior_organization_id],user_ids=[initial.user_id],
                                  mode='platform' if platform else 'reviewer',fresh=True)
    row=db.scalar(select(Application).where(Application.id==application_id).with_for_update().execution_options(populate_existing=True))
    if (platform and row.kind!='CREATE') or (not platform and (row.kind!='JOIN' or row.organization_id!=current.organization.id)):
        raise HTTPException(404,'Application unavailable')
    if row.user_id==current.user.id: raise HTTPException(403,'Independent approval required')
    if row.status!='PENDING': raise HTTPException(409,'Application already decided')
    target=users.get(row.user_id);member=members.get(row.user_id)
    if decision=='APPROVE':
        authority=db.get(PlatformAuthority,row.user_id)
        if not target or not target.active or target.demo_compat or not target.email_verified_at or not target.totp_encrypted or (authority and authority.active):
            raise HTTPException(409,'Applicant is not eligible')
        if (member and member.active) or (member.auth_revision if member else 0)!=row.prior_membership_revision or (member.organization_id if member else None)!=row.prior_organization_id:
            raise HTTPException(409,'Applicant authority changed; reject and request a new application')
        if platform:
            org=Organization(name=row.name,kind=row.organization_kind,eligible=True,review_status='PLATFORM_APPLICATION_APPROVED')
            db.add(org);db.flush()
            assigned_role='reviewer'
        else:
            org=current.organization
            if not assigned_role or assigned_role not in ROLES[org.kind]: raise HTTPException(422,'An allowed assigned role is required')
        previous=authority_snapshot(target,member) if member else None
        if not member:
            member=Membership(user_id=target.id,organization_id=org.id,role=assigned_role,active=True,access_approved=True)
            db.add(member);db.flush()
        else:
            if member.organization_id!=org.id: raise HTTPException(409,'Organization transfers are unavailable in the MVP')
            member.role=assigned_role;member.active=True;member.access_approved=True
        invalidate(db,target,member,current=current,reason=reason,previous=previous)
        row.organization_id=org.id
        row.assigned_role=assigned_role
    row.status='APPROVED' if decision=='APPROVE' else 'REJECTED'
    row.decided_by=current.user.id;row.decided_at=now();row.reason=reason
    event(db,current,'APPLICATION_'+row.status,row.id,reason,subject=row.user_id,org=row.organization_id,details={'assigned_role':row.assigned_role,'status':row.status})
    db.commit();return application_view(db,row)


@router.post('/governance/applications/{application_id}/decide')
def decide_membership(application_id:str,body:Decision,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    return decide(db,credentials,application_id,body.decision,body.reason,body.assigned_role)


@router.post('/platform/applications/{application_id}/decide')
def decide_organization(application_id:str,body:PlatformDecision,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    return decide(db,credentials,application_id,body.decision,body.reason,None,platform=True)


@router.post('/governance/memberships/{membership_id}/assign')
def assign(membership_id:str,body:Assignment,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    initial=db.get(Membership,membership_id)
    if not initial: raise HTTPException(404,'Membership unavailable')
    current,users,members=context(db,credentials,org_ids=[own_org(db,credentials)],user_ids=[initial.user_id],mode='reviewer',fresh=True)
    member=members.get(initial.user_id)
    if not member or member.organization_id!=current.organization.id: raise HTTPException(404,'Membership unavailable')
    if member.user_id==current.user.id: raise HTTPException(403,'Cannot change your own authority')
    if member.auth_revision!=body.expected_revision: raise HTTPException(409,'Membership changed; refresh')
    if body.role not in ROLES[current.organization.kind]: raise HTTPException(422,'Role is not allowed for this organization kind')
    target=users[member.user_id];authority=db.get(PlatformAuthority,target.id)
    if body.active and ((authority and authority.active) or not target.active or
                        (not target.demo_compat and not (target.email_verified_at and target.totp_encrypted))):
        raise HTTPException(409,'User is not eligible')
    if member.active==body.active and member.role==body.role and (member.access_approved or target.demo_compat):
        raise HTTPException(409,'Membership is unchanged')
    previous=authority_snapshot(target,member)
    member.role=body.role;member.active=body.active;member.access_approved=body.active
    invalidate(db,target,member,current=current,reason=body.reason,previous=previous)
    db.commit();return {'status':'assigned' if body.active else 'revoked','auth_revision':member.auth_revision}


@router.get('/platform/organizations')
def platform_organizations(credentials=Depends(account_session),db:Session=Depends(database),limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000)):
    context(db,credentials,mode='platform')
    return [{'id':o.id,'name':o.name,'kind':o.kind,'eligible':o.eligible,'auth_revision':o.auth_revision,'review_status':o.review_status}
            for o in db.scalars(select(Organization).order_by(Organization.id).limit(limit).offset(offset))]


@router.post('/platform/organizations/{organization_id}/status')
def organization_status(organization_id:str,body:OrganizationStatus,request:Request,credentials=Depends(account_mutation),db:Session=Depends(database)):
    write_limit(db,request,credentials)
    lock_organizations(db,[organization_id])
    ids=list(db.scalars(select(Membership.user_id).where(Membership.organization_id==organization_id)))
    current,users,members=context(db,credentials,org_ids=[organization_id],user_ids=ids,mode='platform',fresh=True)
    org=db.get(Organization,organization_id,populate_existing=True)
    if not org: raise HTTPException(404,'Organization unavailable')
    if org.auth_revision!=body.expected_revision or org.eligible==body.eligible: raise HTTPException(409,'Organization changed or status is unchanged')
    org.eligible=body.eligible;org.auth_revision+=1
    for member in members.values():
        if member.organization_id==org.id: invalidate(db,users[member.user_id],member,current=current,reason=body.reason)
    event(db,current,'ORGANIZATION_RESTORED' if org.eligible else 'ORGANIZATION_SUSPENDED',org.id,body.reason,org=org.id,details={'eligible':org.eligible,'organization_revision':org.auth_revision})
    db.commit();return {'status':'active' if org.eligible else 'suspended','auth_revision':org.auth_revision}


@router.get('/account/governance-audit')
@router.get('/governance/audit')
@router.get('/platform/governance-audit')
def governance_audit(request:Request,credentials=Depends(account_session),db:Session=Depends(database),limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0,le=10000)):
    path=request.url.path
    mode='platform' if '/platform/' in path else 'reviewer' if '/governance/audit' in path else 'account'
    current,_,_=context(db,credentials,org_ids=[own_org(db,credentials)] if mode=='reviewer' else [],mode=mode)
    statement=select(GovernanceEvent)
    if mode=='account': statement=statement.where(GovernanceEvent.subject_id==current.user.id)
    if mode=='reviewer': statement=statement.where(GovernanceEvent.organization_id==current.organization.id)
    return [{'id':r.id,'event':r.event,'object_ref':r.object_ref,'reason':r.reason,'actor_id':r.actor_id,
             'organization_id':r.organization_id,'created_at':r.created_at,'details':r.details}
            for r in db.scalars(statement.order_by(GovernanceEvent.created_at.desc(),GovernanceEvent.id.desc()).limit(limit).offset(offset))]
