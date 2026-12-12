"""Upgrade 5: immutable, expiring exact-detail company decisions; activation stays blocked."""
from alembic import op
revision='0013_company_confirmation'
down_revision='0012_representatives_reports'
branch_labels=depends_on=None


def upgrade():
    op.execute("""CREATE TABLE twinpay.company_confirmation_requests (
      id varchar(36) PRIMARY KEY,reference varchar(48) UNIQUE NOT NULL,
      change_id varchar(36) UNIQUE NOT NULL REFERENCES twinpay.change_requests(id),
      version_id varchar(36) UNIQUE NOT NULL REFERENCES twinpay.instruction_versions(id),
      instruction_id varchar(36) NOT NULL REFERENCES twinpay.payment_instructions(id),organization_id varchar(36) NOT NULL REFERENCES twinpay.organizations(id),
      fingerprint varchar(64) NOT NULL,base_version_id varchar(36) REFERENCES twinpay.instruction_versions(id),
      designation_id varchar(36) NOT NULL REFERENCES twinpay.representative_requests(id),representative_revision integer NOT NULL CHECK(representative_revision>0),
      representative_id varchar(36) NOT NULL REFERENCES twinpay.users(id),user_revision integer NOT NULL,
      membership_id varchar(36) NOT NULL REFERENCES twinpay.memberships(id),membership_revision integer NOT NULL,organization_revision integer NOT NULL,
      contact_id varchar(36) NOT NULL REFERENCES twinpay.trusted_contacts(id),contact_revision integer NOT NULL,
      created_at timestamptz NOT NULL,expires_at timestamptz NOT NULL,
      CHECK(expires_at>created_at AND expires_at<=created_at+interval '24 hours'))""")
    op.execute('CREATE INDEX ix_company_confirmation_inbox ON twinpay.company_confirmation_requests(organization_id,representative_id,created_at)')
    op.execute("""CREATE TABLE twinpay.company_confirmation_evidence (
      id varchar(36) PRIMARY KEY,request_id varchar(36) UNIQUE NOT NULL REFERENCES twinpay.company_confirmation_requests(id),
      change_id varchar(36) NOT NULL REFERENCES twinpay.change_requests(id),version_id varchar(36) UNIQUE NOT NULL REFERENCES twinpay.instruction_versions(id),
      fingerprint varchar(64) NOT NULL,base_version_id varchar(36) REFERENCES twinpay.instruction_versions(id),
      designation_id varchar(36) NOT NULL REFERENCES twinpay.representative_requests(id),representative_revision integer NOT NULL,
      actor_id varchar(36) NOT NULL REFERENCES twinpay.users(id),user_revision integer NOT NULL,
      membership_id varchar(36) NOT NULL REFERENCES twinpay.memberships(id),membership_revision integer NOT NULL,
      organization_id varchar(36) NOT NULL REFERENCES twinpay.organizations(id),organization_revision integer NOT NULL,
      contact_id varchar(36) NOT NULL REFERENCES twinpay.trusted_contacts(id),contact_revision integer NOT NULL,
      decision varchar(10) NOT NULL CHECK(decision IN ('CONFIRM','DENY')),step_up_at timestamptz NOT NULL,
      decided_at timestamptz NOT NULL,expires_at timestamptz NOT NULL)""")
    op.execute("""CREATE FUNCTION twinpay.guard_company_confirmation_request() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Company confirmation requests are immutable'; END IF;
      IF NOT EXISTS(SELECT 1 FROM twinpay.workflow_origins w
        JOIN twinpay.instruction_versions v ON v.id=w.version_id JOIN twinpay.payment_instructions i ON i.id=v.instruction_id
        JOIN twinpay.change_requests c ON c.version_id=v.id
        JOIN twinpay.representative_states s ON s.organization_id=i.owner_id
        JOIN twinpay.representative_requests d ON d.id=s.designation_id
        JOIN twinpay.memberships m ON m.id=d.membership_id JOIN twinpay.users u ON u.id=d.candidate_id
        JOIN twinpay.organizations o ON o.id=i.owner_id JOIN twinpay.trusted_contacts t ON t.id=d.contact_id
        WHERE v.id=NEW.version_id AND c.id=NEW.change_id AND v.instruction_id=NEW.instruction_id AND i.owner_id=NEW.organization_id
          AND v.workflow='REVIEWED_REPRESENTATIVE' AND v.status='PROPOSED' AND c.status IN ('PROPOSED','VERIFIED','APPROVED')
          AND v.fingerprint=NEW.fingerprint AND v.base_version_id IS NOT DISTINCT FROM NEW.base_version_id
          AND i.current_version_id IS NOT DISTINCT FROM NEW.base_version_id
          AND s.revision=NEW.representative_revision AND d.id=NEW.designation_id AND d.status='APPROVED'
          AND w.designation_id=d.id AND w.representative_revision=s.revision
          AND d.organization_id=i.owner_id AND d.candidate_id=NEW.representative_id
          AND d.user_revision=NEW.user_revision AND u.auth_revision=NEW.user_revision AND u.active AND u.email_verified_at IS NOT NULL AND u.totp_encrypted<>'' AND NOT u.demo_compat
          AND m.user_id=u.id AND m.organization_id=i.owner_id AND m.active AND m.access_approved AND m.role<>'requester'
          AND m.id=NEW.membership_id AND m.auth_revision=NEW.membership_revision AND d.membership_revision=m.auth_revision
          AND o.eligible AND o.auth_revision=NEW.organization_revision AND d.organization_revision=o.auth_revision
          AND t.id=NEW.contact_id AND t.organization_id=i.owner_id AND t.active AND t.auth_revision=NEW.contact_revision AND d.contact_revision=t.auth_revision
          AND NEW.representative_id<>w.initiator_id AND NEW.representative_id<>w.owner_authorized_by
          AND NOT EXISTS(SELECT 1 FROM twinpay.platform_authorities p WHERE p.user_id=u.id AND p.active))
      THEN RAISE EXCEPTION 'Company confirmation request binding is invalid'; END IF;
      RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER company_confirmation_request_immutable BEFORE INSERT OR UPDATE OR DELETE ON twinpay.company_confirmation_requests FOR EACH ROW EXECUTE FUNCTION twinpay.guard_company_confirmation_request()')
    op.execute("""CREATE FUNCTION twinpay.guard_company_confirmation_evidence() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE q record; BEGIN
      IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Company confirmation evidence is immutable'; END IF;
      SELECT * INTO q FROM twinpay.company_confirmation_requests WHERE id=NEW.request_id;
      IF NOT FOUND THEN RAISE EXCEPTION 'Company confirmation request missing'; END IF;
      IF clock_timestamp()>=q.expires_at THEN RAISE EXCEPTION USING ERRCODE='23514',CONSTRAINT='company_confirmation_expired',MESSAGE='Company confirmation expired'; END IF;
      IF NEW.change_id<>q.change_id OR NEW.version_id<>q.version_id OR NEW.fingerprint<>q.fingerprint OR NEW.base_version_id IS DISTINCT FROM q.base_version_id
        OR NEW.designation_id<>q.designation_id OR NEW.representative_revision<>q.representative_revision OR NEW.actor_id<>q.representative_id
        OR NEW.user_revision<>q.user_revision OR NEW.membership_id<>q.membership_id OR NEW.membership_revision<>q.membership_revision
        OR NEW.organization_id<>q.organization_id OR NEW.organization_revision<>q.organization_revision OR NEW.contact_id<>q.contact_id
        OR NEW.contact_revision<>q.contact_revision OR NEW.expires_at<>q.expires_at OR NEW.step_up_at>clock_timestamp()
        OR NEW.step_up_at<clock_timestamp()-interval '300 seconds'
      THEN RAISE EXCEPTION 'Company confirmation evidence binding is invalid'; END IF;
      IF NOT EXISTS(SELECT 1 FROM twinpay.instruction_versions v JOIN twinpay.change_requests c ON c.version_id=v.id
        JOIN twinpay.payment_instructions i ON i.id=v.instruction_id JOIN twinpay.organizations o ON o.id=i.owner_id
        JOIN twinpay.representative_states s ON s.organization_id=o.id JOIN twinpay.representative_requests d ON d.id=s.designation_id
        JOIN twinpay.users u ON u.id=d.candidate_id JOIN twinpay.memberships m ON m.id=d.membership_id
        JOIN twinpay.trusted_contacts t ON t.id=d.contact_id
        WHERE v.id=q.version_id AND c.id=q.change_id AND v.workflow='REVIEWED_REPRESENTATIVE' AND v.status='PROPOSED' AND c.status IN ('PROPOSED','VERIFIED','APPROVED')
          AND v.fingerprint=q.fingerprint AND v.base_version_id IS NOT DISTINCT FROM q.base_version_id AND i.current_version_id IS NOT DISTINCT FROM q.base_version_id
          AND o.id=q.organization_id AND o.eligible AND o.auth_revision=q.organization_revision
          AND s.revision=q.representative_revision AND d.id=q.designation_id AND d.status='APPROVED'
          AND u.id=q.representative_id AND u.active AND u.auth_revision=q.user_revision AND u.email_verified_at IS NOT NULL AND u.totp_encrypted<>'' AND NOT u.demo_compat
          AND m.id=q.membership_id AND m.user_id=u.id AND m.organization_id=o.id AND m.active AND m.access_approved AND m.role<>'requester' AND m.auth_revision=q.membership_revision
          AND t.id=q.contact_id AND t.organization_id=o.id AND t.active AND t.auth_revision=q.contact_revision
          AND NOT EXISTS(SELECT 1 FROM twinpay.platform_authorities p WHERE p.user_id=u.id AND p.active))
      THEN RAISE EXCEPTION 'Current representative authority or proposal changed'; END IF;
      NEW.decided_at=clock_timestamp();
      RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER company_confirmation_evidence_immutable BEFORE INSERT OR UPDATE OR DELETE ON twinpay.company_confirmation_evidence FOR EACH ROW EXECUTE FUNCTION twinpay.guard_company_confirmation_evidence()')
    op.execute("""CREATE FUNCTION twinpay.check_company_confirmation_commit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF clock_timestamp()>=NEW.expires_at THEN RAISE EXCEPTION USING ERRCODE='23514',CONSTRAINT='company_confirmation_expired',MESSAGE='Company confirmation expired before commit'; END IF;
      RETURN NEW; END $$""")
    op.execute('CREATE CONSTRAINT TRIGGER company_confirmation_commit_expiry AFTER INSERT ON twinpay.company_confirmation_evidence DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION twinpay.check_company_confirmation_commit()')
    op.execute("""CREATE FUNCTION twinpay.apply_company_denial() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF NEW.decision='DENY' THEN
        UPDATE twinpay.instruction_versions SET status='REJECTED' WHERE id=NEW.version_id;
        UPDATE twinpay.change_requests SET status='REJECTED' WHERE id=NEW.change_id;
      END IF;
      RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER company_denial_terminal AFTER INSERT ON twinpay.company_confirmation_evidence FOR EACH ROW EXECUTE FUNCTION twinpay.apply_company_denial()')
    op.execute("""CREATE FUNCTION twinpay.guard_company_denial_terminal() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE denied boolean; BEGIN
      IF TG_TABLE_NAME='instruction_versions' THEN
        SELECT EXISTS(SELECT 1 FROM twinpay.company_confirmation_evidence WHERE version_id=NEW.id AND decision='DENY') INTO denied;
      ELSE
        SELECT EXISTS(SELECT 1 FROM twinpay.company_confirmation_evidence WHERE change_id=NEW.id AND decision='DENY') INTO denied;
      END IF;
      IF denied AND NEW.status<>'REJECTED' THEN RAISE EXCEPTION 'Company denial is terminal for this proposal'; END IF;
      RETURN NEW; END $$""")
    for table in ('instruction_versions','change_requests'):
        op.execute('CREATE TRIGGER company_denial_no_restore BEFORE UPDATE ON twinpay.'+table+' FOR EACH ROW EXECUTE FUNCTION twinpay.guard_company_denial_terminal()')
    for table in ('company_confirmation_requests','company_confirmation_evidence'):
        op.execute('REVOKE ALL ON twinpay.'+table+' FROM PUBLIC')
        op.execute("""DO $$ DECLARE r text; BEGIN FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
          IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=r) THEN EXECUTE format('REVOKE ALL ON twinpay."""+table+""" FROM %I',r); END IF;
        END LOOP; END $$""")
    for function in ('guard_company_confirmation_request','guard_company_confirmation_evidence','check_company_confirmation_commit','apply_company_denial','guard_company_denial_terminal'):
        op.execute('REVOKE ALL ON FUNCTION twinpay.'+function+'() FROM PUBLIC')
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
      GRANT SELECT,INSERT ON twinpay.company_confirmation_requests,twinpay.company_confirmation_evidence TO twinpay_runtime;
      REVOKE UPDATE,DELETE,TRUNCATE ON twinpay.company_confirmation_requests,twinpay.company_confirmation_evidence FROM twinpay_runtime;
    END IF; END $$""")


def downgrade():
    raise RuntimeError('Company confirmation requests and evidence are retained')
