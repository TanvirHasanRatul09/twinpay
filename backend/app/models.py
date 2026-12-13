import uuid
from datetime import datetime, timezone
from decimal import Decimal
from sqlalchemy import String, Boolean, Integer, DateTime, ForeignKey, UniqueConstraint, CheckConstraint, JSON, ForeignKeyConstraint, Index, Text, text, Numeric
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base

def now():
    return datetime.now(timezone.utc)

def uid():
    return str(uuid.uuid4())

class Organization(Base):
    __tablename__ = 'organizations'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(20))
    eligible: Mapped[bool] = mapped_column(Boolean, default=True)
    auth_revision: Mapped[int] = mapped_column(Integer, default=1)
    review_status: Mapped[str] = mapped_column(String(50), default='SIMULATED_ORGANIZATION_REVIEW')

class User(Base):
    __tablename__ = 'users'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(160), unique=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    totp_encrypted: Mapped[str] = mapped_column(String(500))
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    demo_compat: Mapped[bool] = mapped_column(Boolean, default=False)
    last_totp_step: Mapped[int] = mapped_column(Integer, default=-1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    auth_revision: Mapped[int] = mapped_column(Integer, default=1)

class Membership(Base):
    __tablename__ = 'memberships'
    __table_args__ = (UniqueConstraint('user_id'), CheckConstraint("role IN ('requester','verifier','approver','operator','reviewer')", name='valid_role'))
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    access_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    role: Mapped[str] = mapped_column(String(30))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    auth_revision: Mapped[int] = mapped_column(Integer, default=1)

class SessionRecord(Base):
    __tablename__ = 'sessions'
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    user_revision: Mapped[int] = mapped_column(Integer)
    membership_revision: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    step_up_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)

class TrustedContact(Base):
    __tablename__ = 'trusted_contacts'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'), unique=True)
    label: Mapped[str] = mapped_column(String(120))
    channel: Mapped[str] = mapped_column(String(40), default='SIMULATED_TRUSTED_CHANNEL')
    active: Mapped[bool] = mapped_column(Boolean,default=True)
    auth_revision: Mapped[int] = mapped_column(Integer,default=1)
    # No fabricated telephone number and no SMS claim in Module 1.

class Relationship(Base):
    __tablename__ = 'relationships'
    __table_args__ = (UniqueConstraint('exporter_id', 'buyer_id'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    exporter_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    buyer_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

class AuditEvent(Base):
    __tablename__ = 'audit_events'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    actor_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.users.id'), nullable=True)
    event: Mapped[str] = mapped_column(String(80))
    object_ref: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class RateBucket(Base):
    __tablename__ = 'auth_rate_limits'
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[int] = mapped_column(Integer, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=1)

class InboundSms(Base):
    __tablename__ = 'inbound_sms'
    __table_args__ = (UniqueConstraint('application_id','request_id'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    application_id: Mapped[str] = mapped_column(String(40))
    request_id: Mapped[str] = mapped_column(String(120))
    source_encrypted: Mapped[str] = mapped_column(Text)
    source_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message_encrypted: Mapped[str] = mapped_column(Text)
    encoding: Mapped[str] = mapped_column(String(3))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PaymentInstruction(Base):
    __tablename__ = 'payment_instructions'
    __table_args__ = (
        UniqueConstraint('owner_id','currency'),
        CheckConstraint("currency IN ('USD','EUR','GBP','BDT')",name='supported_currency'),
        CheckConstraint('latest_version_number >= 1',name='positive_latest_version'),
        ForeignKeyConstraint(['id','current_version_id'],['twinpay.instruction_versions.instruction_id','twinpay.instruction_versions.id'],name='fk_instruction_current_version',use_alter=True),
    )
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    label: Mapped[str] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(3))
    current_version_id: Mapped[str] = mapped_column(String(36),nullable=True)
    latest_version_number: Mapped[int] = mapped_column(Integer,default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class InstructionVersion(Base):
    __tablename__ = 'instruction_versions'
    __table_args__ = (
        UniqueConstraint('instruction_id','number'),
        UniqueConstraint('instruction_id','id',name='uq_instruction_versions_instruction_id_id'),
        CheckConstraint('number >= 1',name='positive_number'),
        CheckConstraint("status IN ('PROPOSED','ACTIVE','SUPERSEDED','SUSPENDED','REJECTED')",name='valid_status'),
        ForeignKeyConstraint(['instruction_id','base_version_id'],['twinpay.instruction_versions.instruction_id','twinpay.instruction_versions.id'],name='fk_version_base',use_alter=True),
        Index('uq_one_active_instruction_version','instruction_id',unique=True,postgresql_where=text("status = 'ACTIVE'")),
    )
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    instruction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.payment_instructions.id'))
    workflow: Mapped[str] = mapped_column(String(40),default='LEGACY_DEMO')
    number: Mapped[int] = mapped_column(Integer)
    base_version_id: Mapped[str] = mapped_column(String(36),nullable=True)
    encrypted_payload: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))
    canonical_schema: Mapped[str] = mapped_column(String(50),default='twinpay.bank-details.v1')
    status: Mapped[str] = mapped_column(String(20),default='PROPOSED')
    proposed_by: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    membership_revision: Mapped[int] = mapped_column(Integer)
    user_revision: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class ChangeRequest(Base):
    __tablename__ = 'change_requests'
    __table_args__ = (
        UniqueConstraint('version_id'),
        ForeignKeyConstraint(['instruction_id','version_id'],['twinpay.instruction_versions.instruction_id','twinpay.instruction_versions.id'],name='fk_change_version'),
        CheckConstraint("status IN ('PROPOSED','VERIFIED','APPROVED','REJECTED','ACTIVATED')",name='valid_status'),
        ForeignKeyConstraint(['id','verification_id'],['twinpay.verification_records.change_request_id','twinpay.verification_records.id'],name='fk_change_verification',use_alter=True),
        ForeignKeyConstraint(['id','approval_id'],['twinpay.approvals.change_request_id','twinpay.approvals.id'],name='fk_change_approval',use_alter=True),
    )
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    instruction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.payment_instructions.id'))
    version_id: Mapped[str] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(20),default='PROPOSED')
    trusted_contact_snapshot: Mapped[str] = mapped_column(Text,nullable=True)
    verification_id: Mapped[str] = mapped_column(String(36),nullable=True)
    approval_id: Mapped[str] = mapped_column(String(36),nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class InstructionAccessGrant(Base):
    __tablename__ = 'instruction_access_grants'
    __table_args__ = (UniqueConstraint('instruction_id','grantee_id'),)
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    instruction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.payment_instructions.id'))
    grantee_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    relationship_id: Mapped[str] = mapped_column(ForeignKey('twinpay.relationships.id'))
    active: Mapped[bool] = mapped_column(Boolean,default=True)


class VerificationRecord(Base):
    fallback_grant_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.callback_grants.id'),nullable=True)
    __tablename__ = 'verification_records'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    change_request_id: Mapped[str] = mapped_column(ForeignKey('twinpay.change_requests.id'))
    verifier_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    membership_revision: Mapped[int] = mapped_column(Integer)
    user_revision: Mapped[int] = mapped_column(Integer)
    fingerprint: Mapped[str] = mapped_column(String(64))
    method: Mapped[str] = mapped_column(String(40))
    outcome: Mapped[str] = mapped_column(String(10))
    evidence_reference: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    __table_args__=(UniqueConstraint('change_request_id','id'),CheckConstraint("outcome IN ('PASS','FAIL')",name='valid_outcome'),CheckConstraint("method IN ('SIMULATED_INDEPENDENT_REVIEW','ESTABLISHED_CONTACT_CALLBACK')",name='valid_method'))

class Approval(Base):
    confirmation_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.company_confirmation_evidence.id'),nullable=True)
    fallback_grant_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.callback_grants.id'),nullable=True)
    __tablename__ = 'approvals'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    change_request_id: Mapped[str] = mapped_column(ForeignKey('twinpay.change_requests.id'))
    verification_id: Mapped[str] = mapped_column(ForeignKey('twinpay.verification_records.id'),nullable=True)
    approver_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    membership_revision: Mapped[int] = mapped_column(Integer)
    user_revision: Mapped[int] = mapped_column(Integer)
    fingerprint: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    __table_args__=(UniqueConstraint('change_request_id','id'),ForeignKeyConstraint(['change_request_id','verification_id'],['twinpay.verification_records.change_request_id','twinpay.verification_records.id'],name='fk_approval_verification'),CheckConstraint("decision IN ('APPROVE','REJECT')",name='valid_decision'),)

class NotificationOutbox(Base):
    __tablename__ = 'notification_outbox'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    event_key: Mapped[str] = mapped_column(String(180),unique=True)
    event_type: Mapped[str] = mapped_column(String(60))
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    object_ref: Mapped[str] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(30),default='PENDING_INTEGRATION')
    transport_mode: Mapped[str] = mapped_column(String(12),default='disabled',server_default='disabled')
    recipient_id: Mapped[str] = mapped_column(ForeignKey('twinpay.notification_recipients.id'),nullable=True)
    instruction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.payment_instructions.id'),nullable=True)
    transaction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.transactions.id'),nullable=True)
    attempts: Mapped[int] = mapped_column(Integer,default=0,server_default='0')
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now,server_default=text('CURRENT_TIMESTAMP'))
    lease_id: Mapped[str] = mapped_column(String(36),nullable=True)
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=True)
    last_error_code: Mapped[str] = mapped_column(String(60),nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class Transaction(Base):
    __tablename__ = 'transactions'
    __table_args__=(
        UniqueConstraint('exporter_id','client_request_id'),
        Index('ix_transactions_instruction_status','instruction_id','status'),
        CheckConstraint('exporter_id <> buyer_id',name='distinct_parties'),
        CheckConstraint("status IN ('OPEN','CANCELLED')",name='supported_status'),
        CheckConstraint('latest_revision_number >= 1',name='positive_revision_number'),
        ForeignKeyConstraint(['instruction_id','required_instruction_version_id'],['twinpay.instruction_versions.instruction_id','twinpay.instruction_versions.id'],name='fk_transaction_required_instruction'),
        CheckConstraint("(revalidation_required AND revalidation_reason IS NOT NULL AND revalidation_at IS NOT NULL) OR (NOT revalidation_required AND revalidation_reason IS NULL AND revalidation_at IS NULL AND required_instruction_version_id IS NULL)",name='consistent_revalidation_marker'),
        ForeignKeyConstraint(['id','current_revision_id'],['twinpay.transaction_revisions.transaction_id','twinpay.transaction_revisions.id'],name='fk_transaction_current_revision',use_alter=True),
    )
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    exporter_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    buyer_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    relationship_id: Mapped[str] = mapped_column(ForeignKey('twinpay.relationships.id'))
    instruction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.payment_instructions.id'))
    client_request_id: Mapped[str] = mapped_column(String(36))
    current_revision_id: Mapped[str] = mapped_column(String(36),nullable=True)
    latest_revision_number: Mapped[int] = mapped_column(Integer,default=1)
    status: Mapped[str] = mapped_column(String(20),default='OPEN')
    revalidation_required: Mapped[bool] = mapped_column(Boolean,default=False,server_default=text('false'))
    revalidation_reason: Mapped[str] = mapped_column(String(40),nullable=True)
    revalidation_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=True)
    required_instruction_version_id: Mapped[str] = mapped_column(String(36),nullable=True)
    created_by: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class TransactionRevision(Base):
    __tablename__ = 'transaction_revisions'
    __table_args__=(
        UniqueConstraint('transaction_id','number'),UniqueConstraint('transaction_id','id',name='uq_transaction_revisions_transaction_id_id'),
        CheckConstraint('number >= 1',name='positive_revision_number'),
        CheckConstraint('amount > 0',name='positive_amount'),
        CheckConstraint("currency IN ('USD','EUR','GBP','BDT')",name='supported_currency'),
        ForeignKeyConstraint(['instruction_id','instruction_version_id'],['twinpay.instruction_versions.instruction_id','twinpay.instruction_versions.id'],name='fk_transaction_revision_instruction_version'),
    )
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    transaction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.transactions.id'))
    number: Mapped[int] = mapped_column(Integer)
    invoice: Mapped[str] = mapped_column(String(80))
    amount: Mapped[Decimal] = mapped_column(Numeric(18,2))
    currency: Mapped[str] = mapped_column(String(3))
    instruction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.payment_instructions.id'))
    instruction_version_id: Mapped[str] = mapped_column(String(36))
    instruction_fingerprint: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class Attestation(Base):
    __tablename__ = 'attestations'
    __table_args__=(
        ForeignKeyConstraint(['transaction_id','revision_id'],['twinpay.transaction_revisions.transaction_id','twinpay.transaction_revisions.id'],name='fk_attestation_revision'),
        UniqueConstraint('revision_id','organization_id','actor_id','user_revision','membership_revision'),
    )
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    transaction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.transactions.id'))
    revision_id: Mapped[str] = mapped_column(String(36))
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    actor_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    user_revision: Mapped[int] = mapped_column(Integer)
    membership_revision: Mapped[int] = mapped_column(Integer)
    fingerprint: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class ValidationRecord(Base):
    __tablename__ = 'validation_records'
    __table_args__=(
        ForeignKeyConstraint(['transaction_id','revision_id'],['twinpay.transaction_revisions.transaction_id','twinpay.transaction_revisions.id'],name='fk_validation_revision'),
        CheckConstraint("outcome IN ('VALID','PENDING_CONFIRMATION','REVALIDATION_REQUIRED','SUSPENDED','NOT_OPEN')",name='valid_outcome'),
        Index('ix_validation_records_transaction_checked','transaction_id','checked_at'),
    )
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    transaction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.transactions.id'))
    revision_id: Mapped[str] = mapped_column(String(36))
    actor_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    user_revision: Mapped[int] = mapped_column(Integer)
    membership_revision: Mapped[int] = mapped_column(Integer)
    fingerprint: Mapped[str] = mapped_column(String(64))
    bound_instruction_version_id: Mapped[str] = mapped_column(ForeignKey('twinpay.instruction_versions.id'))
    current_instruction_version_id: Mapped[str] = mapped_column(ForeignKey('twinpay.instruction_versions.id'),nullable=True)
    outcome: Mapped[str] = mapped_column(String(30))
    reason_codes: Mapped[list] = mapped_column(JSON)
    exporter_confirmed: Mapped[bool] = mapped_column(Boolean)
    buyer_confirmed: Mapped[bool] = mapped_column(Boolean)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class InstructionSuspension(Base):
    __tablename__ = 'instruction_suspensions'
    __table_args__=(ForeignKeyConstraint(['instruction_id','version_id'],['twinpay.instruction_versions.instruction_id','twinpay.instruction_versions.id'],name='fk_suspension_version'),UniqueConstraint('version_id'))
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    instruction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.payment_instructions.id'))
    version_id: Mapped[str] = mapped_column(String(36))
    actor_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    user_revision: Mapped[int] = mapped_column(Integer)
    membership_revision: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class NotificationRecipient(Base):
    __tablename__ = 'notification_recipients'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'),unique=True)
    contact_id: Mapped[str] = mapped_column(ForeignKey('twinpay.trusted_contacts.id'),unique=True)
    encrypted_address: Mapped[str] = mapped_column(Text)
    address_hash: Mapped[str] = mapped_column(String(64))
    masked_address: Mapped[str] = mapped_column(String(30))
    support_confirmed: Mapped[bool] = mapped_column(Boolean)
    active: Mapped[bool] = mapped_column(Boolean,default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)

class SmsAttempt(Base):
    __tablename__ = 'sms_attempts'
    __table_args__=(UniqueConstraint('notification_id','number'),)
    id: Mapped[str] = mapped_column(String(36),primary_key=True)
    notification_id: Mapped[str] = mapped_column(ForeignKey('twinpay.notification_outbox.id'))
    number: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(30),default='STARTED')
    destination_hash: Mapped[str] = mapped_column(String(64),nullable=True)
    provider_request_id: Mapped[str] = mapped_column(String(120),nullable=True)
    provider_message_id: Mapped[str] = mapped_column(String(120),nullable=True)
    result_code: Mapped[str] = mapped_column(String(60),nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=True)

class NotificationDeliveryEvent(Base):
    __tablename__ = 'notification_delivery_events'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    notification_id: Mapped[str] = mapped_column(ForeignKey('twinpay.notification_outbox.id'))
    attempt_id: Mapped[str] = mapped_column(ForeignKey('twinpay.sms_attempts.id'))
    event_key: Mapped[str] = mapped_column(String(64),unique=True)
    status: Mapped[str] = mapped_column(String(30))
    provider_timestamp: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class EmailVerification(Base):
    __tablename__ = 'email_verifications'
    user_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    purpose: Mapped[str] = mapped_column(String(30), default='verify_email')
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    encrypted_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    delivery_status: Mapped[str] = mapped_column(String(30), default='queued')


class MFAEnrollment(Base):
    __tablename__ = 'mfa_enrollments'
    user_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'), primary_key=True)
    session_hash: Mapped[str] = mapped_column(ForeignKey('twinpay.sessions.token_hash', ondelete='CASCADE'), unique=True)
    encrypted_secret: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PlatformAuthority(Base):
    __tablename__ = 'platform_authorities'
    user_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'),primary_key=True)
    active: Mapped[bool] = mapped_column(Boolean,default=True)
    auth_revision: Mapped[int] = mapped_column(Integer,default=1)


class OrganizationApplication(Base):
    __tablename__ = 'organization_applications'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    kind: Mapped[str] = mapped_column(String(10))
    organization_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.organizations.id'),nullable=True)
    name: Mapped[str] = mapped_column(String(160))
    organization_kind: Mapped[str] = mapped_column(String(20))
    requested_role: Mapped[str] = mapped_column(String(30))
    justification: Mapped[str] = mapped_column(String(500))
    prior_organization_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.organizations.id'),nullable=True)
    prior_membership_revision: Mapped[int] = mapped_column(Integer,default=0)
    status: Mapped[str] = mapped_column(String(20),default='PENDING')
    assigned_role: Mapped[str | None] = mapped_column(String(30),nullable=True)
    decided_by: Mapped[str | None] = mapped_column(ForeignKey('twinpay.users.id'),nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500),nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)


class OrganizationInvitation(Base):
    __tablename__ = 'organization_invitations'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    email: Mapped[str] = mapped_column(String(160))
    token_hash: Mapped[str] = mapped_column(String(64),unique=True)
    issuer_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    issuer_user_revision: Mapped[int] = mapped_column(Integer)
    issuer_membership_revision: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean,default=False)


class GovernanceEvent(Base):
    __tablename__ = 'governance_events'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.users.id'),nullable=True)
    subject_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.users.id'),nullable=True)
    organization_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.organizations.id'),nullable=True)
    details: Mapped[dict] = mapped_column(JSON,default=dict)
    event: Mapped[str] = mapped_column(String(60))
    object_ref: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class RepresentativeRequest(Base):
    __tablename__='representative_requests'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    candidate_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    membership_id: Mapped[str] = mapped_column(ForeignKey('twinpay.memberships.id'))
    contact_id: Mapped[str] = mapped_column(ForeignKey('twinpay.trusted_contacts.id'))
    user_revision: Mapped[int] = mapped_column(Integer)
    membership_revision: Mapped[int] = mapped_column(Integer)
    contact_revision: Mapped[int] = mapped_column(Integer)
    organization_revision: Mapped[int] = mapped_column(Integer)
    expected_revision: Mapped[int] = mapped_column(Integer)
    requested_by: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    requester_user_revision: Mapped[int] = mapped_column(Integer)
    requester_membership_revision: Mapped[int] = mapped_column(Integer)
    justification: Mapped[str] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(20),default='PENDING')
    decided_by: Mapped[str | None] = mapped_column(ForeignKey('twinpay.users.id'),nullable=True)
    reason: Mapped[str | None] = mapped_column(String(500),nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)


class RepresentativeState(Base):
    __tablename__='representative_states'
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'),primary_key=True)
    revision: Mapped[int] = mapped_column(Integer,default=0)
    designation_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.representative_requests.id'),nullable=True)


class BuyerReport(Base):
    __tablename__='buyer_reports'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    instruction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.payment_instructions.id'))
    owner_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    buyer_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    relationship_id: Mapped[str] = mapped_column(ForeignKey('twinpay.relationships.id'))
    grant_id: Mapped[str] = mapped_column(ForeignKey('twinpay.instruction_access_grants.id'))
    observed_version_id: Mapped[str] = mapped_column(ForeignKey('twinpay.instruction_versions.id'))
    initiator_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    initiator_user_revision: Mapped[int] = mapped_column(Integer)
    initiator_membership_revision: Mapped[int] = mapped_column(Integer)
    initiator_role: Mapped[str] = mapped_column(String(30))
    buyer_revision: Mapped[int] = mapped_column(Integer)
    designation_id: Mapped[str] = mapped_column(ForeignKey('twinpay.representative_requests.id'))
    representative_revision: Mapped[int] = mapped_column(Integer)
    encrypted_payload: Mapped[str] = mapped_column(Text)
    encrypted_note: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64))
    canonical_schema: Mapped[str] = mapped_column(String(50),default='twinpay.bank-details.v1')
    status: Mapped[str] = mapped_column(String(20),default='REPORTED')
    adopted_version_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.instruction_versions.id'),nullable=True)
    adopted_by: Mapped[str | None] = mapped_column(ForeignKey('twinpay.users.id'),nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    adopted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)


class WorkflowOrigin(Base):
    __tablename__='workflow_origins'
    version_id: Mapped[str] = mapped_column(ForeignKey('twinpay.instruction_versions.id'),primary_key=True)
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    origin: Mapped[str] = mapped_column(String(20))
    initiator_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    owner_authorized_by: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    designation_id: Mapped[str] = mapped_column(ForeignKey('twinpay.representative_requests.id'))
    representative_revision: Mapped[int] = mapped_column(Integer)
    report_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.buyer_reports.id'),nullable=True,unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class CompanyConfirmationRequest(Base):
    __tablename__='company_confirmation_requests'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    reference: Mapped[str] = mapped_column(String(48),unique=True)
    change_id: Mapped[str] = mapped_column(ForeignKey('twinpay.change_requests.id'),unique=True)
    version_id: Mapped[str] = mapped_column(ForeignKey('twinpay.instruction_versions.id'),unique=True)
    instruction_id: Mapped[str] = mapped_column(ForeignKey('twinpay.payment_instructions.id'))
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    fingerprint: Mapped[str] = mapped_column(String(64))
    base_version_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.instruction_versions.id'),nullable=True)
    designation_id: Mapped[str] = mapped_column(ForeignKey('twinpay.representative_requests.id'))
    representative_revision: Mapped[int] = mapped_column(Integer)
    representative_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    user_revision: Mapped[int] = mapped_column(Integer)
    membership_id: Mapped[str] = mapped_column(ForeignKey('twinpay.memberships.id'))
    membership_revision: Mapped[int] = mapped_column(Integer)
    organization_revision: Mapped[int] = mapped_column(Integer)
    contact_id: Mapped[str] = mapped_column(ForeignKey('twinpay.trusted_contacts.id'))
    contact_revision: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CompanyConfirmationEvidence(Base):
    __tablename__='company_confirmation_evidence'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    request_id: Mapped[str] = mapped_column(ForeignKey('twinpay.company_confirmation_requests.id'),unique=True)
    change_id: Mapped[str] = mapped_column(ForeignKey('twinpay.change_requests.id'))
    version_id: Mapped[str] = mapped_column(ForeignKey('twinpay.instruction_versions.id'),unique=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    base_version_id: Mapped[str | None] = mapped_column(ForeignKey('twinpay.instruction_versions.id'),nullable=True)
    designation_id: Mapped[str] = mapped_column(ForeignKey('twinpay.representative_requests.id'))
    representative_revision: Mapped[int] = mapped_column(Integer)
    actor_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    user_revision: Mapped[int] = mapped_column(Integer)
    membership_id: Mapped[str] = mapped_column(ForeignKey('twinpay.memberships.id'))
    membership_revision: Mapped[int] = mapped_column(Integer)
    organization_id: Mapped[str] = mapped_column(ForeignKey('twinpay.organizations.id'))
    organization_revision: Mapped[int] = mapped_column(Integer)
    contact_id: Mapped[str] = mapped_column(ForeignKey('twinpay.trusted_contacts.id'))
    contact_revision: Mapped[int] = mapped_column(Integer)
    decision: Mapped[str] = mapped_column(String(10))
    step_up_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CallbackGrant(Base):
    __tablename__='callback_grants'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    request_id: Mapped[str] = mapped_column(ForeignKey('twinpay.company_confirmation_requests.id'),unique=True)
    authorized_by: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    user_revision: Mapped[int] = mapped_column(Integer)
    platform_revision: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

class InstructionActivation(Base):
    __tablename__='instruction_activations'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    version_id: Mapped[str] = mapped_column(ForeignKey('twinpay.instruction_versions.id'),unique=True)
    approval_id: Mapped[str] = mapped_column(ForeignKey('twinpay.approvals.id'),unique=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey('twinpay.users.id'))
    step_up_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
