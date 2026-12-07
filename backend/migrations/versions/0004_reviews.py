"""Independent verification, separate approval, activation and durable notification events."""
from alembic import op
revision='0004_reviews'
down_revision='0003_registry'
branch_labels=None
depends_on=None
DDL = [
    """CREATE TABLE twinpay.verification_records (
	id VARCHAR(36) NOT NULL, 
	change_request_id VARCHAR(36) NOT NULL, 
	verifier_id VARCHAR(36) NOT NULL, 
	membership_revision INTEGER NOT NULL, 
	user_revision INTEGER NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	method VARCHAR(40) NOT NULL, 
	outcome VARCHAR(10) NOT NULL, 
	evidence_reference VARCHAR(160) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_verification_records PRIMARY KEY (id), 
	CONSTRAINT uq_verification_records_change_request_id UNIQUE (change_request_id, id), 
	CONSTRAINT ck_verification_records_valid_outcome CHECK (outcome IN ('PASS','FAIL')), 
	CONSTRAINT ck_verification_records_valid_method CHECK (method IN ('SIMULATED_INDEPENDENT_REVIEW','ESTABLISHED_CONTACT_CALLBACK')), 
	CONSTRAINT fk_verification_records_change_request_id_change_requests FOREIGN KEY(change_request_id) REFERENCES twinpay.change_requests (id), 
	CONSTRAINT fk_verification_records_verifier_id_users FOREIGN KEY(verifier_id) REFERENCES twinpay.users (id)
)""",
    """CREATE TABLE twinpay.approvals (
	id VARCHAR(36) NOT NULL, 
	change_request_id VARCHAR(36) NOT NULL, 
	verification_id VARCHAR(36), 
	approver_id VARCHAR(36) NOT NULL, 
	membership_revision INTEGER NOT NULL, 
	user_revision INTEGER NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	decision VARCHAR(10) NOT NULL, 
	reason VARCHAR(200) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_approvals PRIMARY KEY (id), 
	CONSTRAINT uq_approvals_change_request_id UNIQUE (change_request_id, id), 
	CONSTRAINT fk_approval_verification FOREIGN KEY(change_request_id, verification_id) REFERENCES twinpay.verification_records (change_request_id, id), 
	CONSTRAINT ck_approvals_valid_decision CHECK (decision IN ('APPROVE','REJECT')), 
	CONSTRAINT fk_approvals_change_request_id_change_requests FOREIGN KEY(change_request_id) REFERENCES twinpay.change_requests (id), 
	CONSTRAINT fk_approvals_verification_id_verification_records FOREIGN KEY(verification_id) REFERENCES twinpay.verification_records (id), 
	CONSTRAINT fk_approvals_approver_id_users FOREIGN KEY(approver_id) REFERENCES twinpay.users (id)
)""",
    """CREATE TABLE twinpay.notification_outbox (
	id VARCHAR(36) NOT NULL, 
	event_key VARCHAR(180) NOT NULL, 
	event_type VARCHAR(60) NOT NULL, 
	organization_id VARCHAR(36) NOT NULL, 
	object_ref VARCHAR(36) NOT NULL, 
	status VARCHAR(30) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_notification_outbox PRIMARY KEY (id), 
	CONSTRAINT uq_notification_outbox_event_key UNIQUE (event_key), 
	CONSTRAINT fk_notification_outbox_organization_id_organizations FOREIGN KEY(organization_id) REFERENCES twinpay.organizations (id)
)"""
]

def upgrade():
    op.execute('DROP TRIGGER guard_change_snapshot ON twinpay.change_requests')
    op.execute('ALTER TABLE twinpay.change_requests ADD COLUMN trusted_contact_snapshot text, ADD COLUMN verification_id varchar(36), ADD COLUMN approval_id varchar(36)')
    op.execute("""UPDATE twinpay.change_requests AS c SET trusted_contact_snapshot=
      json_build_object('id',t.id,'label',t.label,'channel',t.channel,'source','MIGRATION_CAPTURE')::text
      FROM twinpay.payment_instructions i JOIN twinpay.trusted_contacts t ON t.organization_id=i.owner_id
      WHERE c.instruction_id=i.id""")
    for statement in DDL:op.execute(statement)
    op.execute('ALTER TABLE twinpay.change_requests ADD CONSTRAINT fk_change_verification FOREIGN KEY(id,verification_id) REFERENCES twinpay.verification_records(change_request_id,id)')
    op.execute('ALTER TABLE twinpay.change_requests ADD CONSTRAINT fk_change_approval FOREIGN KEY(id,approval_id) REFERENCES twinpay.approvals(change_request_id,id)')
    op.execute("""CREATE OR REPLACE FUNCTION twinpay.guard_change_snapshot() RETURNS trigger
      LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Change request deletion is forbidden'; END IF;
      IF TG_OP='INSERT' THEN
        IF NEW.status<>'PROPOSED' OR NEW.verification_id IS NOT NULL OR NEW.approval_id IS NOT NULL THEN
          RAISE EXCEPTION 'New requests must be unreviewed proposals';
        END IF;
      ELSE
        IF (to_jsonb(NEW)-'status'-'verification_id'-'approval_id') IS DISTINCT FROM
           (to_jsonb(OLD)-'status'-'verification_id'-'approval_id') THEN
          RAISE EXCEPTION 'Change request snapshot is immutable';
        END IF;
      END IF;
      RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER guard_change_snapshot BEFORE INSERT OR UPDATE OR DELETE ON twinpay.change_requests
      FOR EACH ROW EXECUTE FUNCTION twinpay.guard_change_snapshot()""")
    op.execute("""CREATE FUNCTION twinpay.guard_review_evidence() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      RAISE EXCEPTION 'Review evidence is immutable';
    END $$""")
    for table in ('verification_records','approvals'):
        op.execute(f'CREATE TRIGGER guard_review_evidence BEFORE UPDATE OR DELETE ON twinpay.{table} FOR EACH ROW EXECUTE FUNCTION twinpay.guard_review_evidence()')
    op.execute("""CREATE FUNCTION twinpay.guard_membership_revision() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF NEW.id<>OLD.id OR NEW.user_id<>OLD.user_id OR NEW.organization_id<>OLD.organization_id THEN
        RAISE EXCEPTION 'Membership identity is immutable';
      END IF;
      IF NEW.active IS DISTINCT FROM OLD.active OR NEW.role IS DISTINCT FROM OLD.role THEN
        NEW.auth_revision=greatest(OLD.auth_revision+1,NEW.auth_revision);
      ELSIF NEW.auth_revision<OLD.auth_revision THEN RAISE EXCEPTION 'Authorization revisions cannot decrease';
      END IF;
      RETURN NEW;
    END $$""")
    op.execute('CREATE TRIGGER guard_membership_revision BEFORE UPDATE ON twinpay.memberships FOR EACH ROW EXECUTE FUNCTION twinpay.guard_membership_revision()')
    op.execute("""CREATE FUNCTION twinpay.guard_user_revision() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF NEW.id<>OLD.id THEN RAISE EXCEPTION 'User identity is immutable'; END IF;
      IF NEW.active IS DISTINCT FROM OLD.active OR NEW.password_hash IS DISTINCT FROM OLD.password_hash OR NEW.totp_encrypted IS DISTINCT FROM OLD.totp_encrypted THEN
        NEW.auth_revision=greatest(OLD.auth_revision+1,NEW.auth_revision);
      ELSIF NEW.auth_revision<OLD.auth_revision THEN RAISE EXCEPTION 'Authorization revisions cannot decrease';
      END IF;
      RETURN NEW;
    END $$""")
    op.execute('CREATE TRIGGER guard_user_revision BEFORE UPDATE ON twinpay.users FOR EACH ROW EXECUTE FUNCTION twinpay.guard_user_revision()')
    op.execute("""INSERT INTO twinpay.notification_outbox(id,event_key,event_type,organization_id,object_ref,status,created_at)
      SELECT gen_random_uuid()::text,'INSTRUCTION_PROPOSED:'||c.id||':'||i.owner_id,'INSTRUCTION_PROPOSED',i.owner_id,c.id,'PENDING_INTEGRATION',CURRENT_TIMESTAMP
      FROM twinpay.change_requests c JOIN twinpay.payment_instructions i ON i.id=c.instruction_id""")
    op.execute('REVOKE ALL ON twinpay.verification_records,twinpay.approvals,twinpay.notification_outbox FROM PUBLIC')
    op.execute("""DO $$ DECLARE r text; BEGIN
      FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=r) THEN
          EXECUTE format('REVOKE ALL ON twinpay.verification_records,twinpay.approvals,twinpay.notification_outbox FROM %I',r);
        END IF;
      END LOOP;
      IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
        GRANT SELECT,INSERT ON twinpay.verification_records,twinpay.approvals,twinpay.notification_outbox TO twinpay_runtime;
        GRANT UPDATE(status,verification_id,approval_id) ON twinpay.change_requests TO twinpay_runtime;
        GRANT UPDATE(status) ON twinpay.instruction_versions TO twinpay_runtime;
        GRANT UPDATE(current_version_id) ON twinpay.payment_instructions TO twinpay_runtime;
      END IF;
    END $$""")
    op.execute('REVOKE ALL ON FUNCTION twinpay.guard_review_evidence(),twinpay.guard_membership_revision(),twinpay.guard_user_revision() FROM PUBLIC')

def downgrade():
    raise RuntimeError('Review evidence is not deleted automatically. Use an isolated test database for resets.')
