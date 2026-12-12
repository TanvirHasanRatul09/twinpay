"""Upgrade 4: reviewed representatives, immutable report/adoption provenance; no activation."""
from alembic import op
revision='0012_representatives_reports'
down_revision='0011_organization_governance'
branch_labels=depends_on=None


def upgrade():
    op.execute('ALTER TABLE twinpay.trusted_contacts ADD COLUMN active boolean NOT NULL DEFAULT true, ADD COLUMN auth_revision integer NOT NULL DEFAULT 1')
    op.execute("ALTER TABLE twinpay.instruction_versions ADD COLUMN workflow varchar(40) NOT NULL DEFAULT 'LEGACY_EXISTING' CHECK(workflow IN ('LEGACY_EXISTING','LEGACY_DEMO','REVIEWED_REPRESENTATIVE'))")
    op.execute("""CREATE FUNCTION twinpay.guard_established_contact() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Established contacts are retained'; END IF;
      IF (to_jsonb(NEW)-ARRAY['active','auth_revision']) IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['active','auth_revision']) THEN
        RAISE EXCEPTION 'Unrestricted established contact replacement is unavailable'; END IF;
      IF NEW.active IS DISTINCT FROM OLD.active THEN NEW.auth_revision=greatest(OLD.auth_revision+1,NEW.auth_revision);
      ELSIF NEW.auth_revision<OLD.auth_revision THEN RAISE EXCEPTION 'Contact revisions cannot decrease'; END IF;
      RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER established_contact_immutable BEFORE UPDATE OR DELETE ON twinpay.trusted_contacts FOR EACH ROW EXECUTE FUNCTION twinpay.guard_established_contact()')
    op.execute("""CREATE TABLE twinpay.representative_requests (
      id varchar(36) PRIMARY KEY,organization_id varchar(36) NOT NULL REFERENCES twinpay.organizations(id),
      candidate_id varchar(36) NOT NULL REFERENCES twinpay.users(id),membership_id varchar(36) NOT NULL REFERENCES twinpay.memberships(id),
      contact_id varchar(36) NOT NULL REFERENCES twinpay.trusted_contacts(id),user_revision integer NOT NULL,membership_revision integer NOT NULL,
      contact_revision integer NOT NULL,organization_revision integer NOT NULL,expected_revision integer NOT NULL CHECK(expected_revision>=0),
      requested_by varchar(36) NOT NULL REFERENCES twinpay.users(id),requester_user_revision integer NOT NULL,requester_membership_revision integer NOT NULL,
      justification varchar(500) NOT NULL,status varchar(20) NOT NULL CHECK(status IN ('PENDING','APPROVED','REJECTED')),
      decided_by varchar(36) REFERENCES twinpay.users(id),reason varchar(500),created_at timestamptz NOT NULL,decided_at timestamptz,
      CHECK(candidate_id<>requested_by),CHECK(decided_by IS NULL OR (decided_by<>requested_by AND decided_by<>candidate_id)),
      CHECK((status='PENDING' AND decided_by IS NULL AND decided_at IS NULL) OR
        (status IN ('APPROVED','REJECTED') AND decided_by IS NOT NULL AND decided_at IS NOT NULL AND reason IS NOT NULL)))""")
    op.execute('ALTER TABLE twinpay.representative_requests ADD CONSTRAINT uq_representative_request_org UNIQUE(organization_id,id)')
    op.execute("CREATE UNIQUE INDEX uq_pending_representative_request ON twinpay.representative_requests(organization_id) WHERE status='PENDING'")
    op.execute("""CREATE TABLE twinpay.representative_states (
      organization_id varchar(36) PRIMARY KEY REFERENCES twinpay.organizations(id),revision integer NOT NULL CHECK(revision>=0),
      designation_id varchar(36),FOREIGN KEY(organization_id,designation_id) REFERENCES twinpay.representative_requests(organization_id,id))""")
    op.execute("""CREATE TABLE twinpay.buyer_reports (
      id varchar(36) PRIMARY KEY,instruction_id varchar(36) NOT NULL REFERENCES twinpay.payment_instructions(id),
      owner_id varchar(36) NOT NULL REFERENCES twinpay.organizations(id),buyer_id varchar(36) NOT NULL REFERENCES twinpay.organizations(id),
      relationship_id varchar(36) NOT NULL REFERENCES twinpay.relationships(id),grant_id varchar(36) NOT NULL REFERENCES twinpay.instruction_access_grants(id),
      observed_version_id varchar(36) NOT NULL REFERENCES twinpay.instruction_versions(id),initiator_id varchar(36) NOT NULL REFERENCES twinpay.users(id),
      initiator_user_revision integer NOT NULL,initiator_membership_revision integer NOT NULL,initiator_role varchar(30) NOT NULL,buyer_revision integer NOT NULL,
      designation_id varchar(36) NOT NULL REFERENCES twinpay.representative_requests(id),representative_revision integer NOT NULL CHECK(representative_revision>0),
      encrypted_payload text NOT NULL,encrypted_note text NOT NULL,fingerprint varchar(64) NOT NULL,canonical_schema varchar(50) NOT NULL,
      status varchar(20) NOT NULL CHECK(status IN ('REPORTED','ADOPTED')),adopted_version_id varchar(36) UNIQUE REFERENCES twinpay.instruction_versions(id),
      adopted_by varchar(36) REFERENCES twinpay.users(id),created_at timestamptz NOT NULL,adopted_at timestamptz,
      CHECK(owner_id<>buyer_id),CHECK(adopted_by IS NULL OR adopted_by<>initiator_id),
      CHECK((status='REPORTED' AND adopted_by IS NULL AND adopted_version_id IS NULL AND adopted_at IS NULL) OR
            (status='ADOPTED' AND adopted_by IS NOT NULL AND adopted_version_id IS NOT NULL AND adopted_at IS NOT NULL)))""")
    op.execute('CREATE INDEX ix_buyer_reports_scope ON twinpay.buyer_reports(owner_id,buyer_id,created_at)')
    op.execute("""CREATE TABLE twinpay.workflow_origins (
      version_id varchar(36) PRIMARY KEY REFERENCES twinpay.instruction_versions(id),organization_id varchar(36) NOT NULL REFERENCES twinpay.organizations(id),
      origin varchar(20) NOT NULL CHECK(origin IN ('OWNER','BUYER_REPORT')),initiator_id varchar(36) NOT NULL REFERENCES twinpay.users(id),
      owner_authorized_by varchar(36) NOT NULL REFERENCES twinpay.users(id),designation_id varchar(36) NOT NULL REFERENCES twinpay.representative_requests(id),
      representative_revision integer NOT NULL CHECK(representative_revision>0),report_id varchar(36) UNIQUE REFERENCES twinpay.buyer_reports(id),created_at timestamptz NOT NULL,
      CHECK((origin='OWNER' AND report_id IS NULL AND initiator_id=owner_authorized_by) OR
            (origin='BUYER_REPORT' AND report_id IS NOT NULL AND initiator_id<>owner_authorized_by)))""")
    op.execute("""CREATE FUNCTION twinpay.guard_representative_request() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Designation requests are retained'; END IF;
      IF OLD.status<>'PENDING' OR NEW.status NOT IN ('APPROVED','REJECTED') OR
         (to_jsonb(NEW)-ARRAY['status','decided_by','reason','decided_at']) IS DISTINCT FROM
         (to_jsonb(OLD)-ARRAY['status','decided_by','reason','decided_at']) THEN RAISE EXCEPTION 'Designation decision is single use; nomination immutable'; END IF;
      RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER representative_request_immutable BEFORE UPDATE OR DELETE ON twinpay.representative_requests FOR EACH ROW EXECUTE FUNCTION twinpay.guard_representative_request()')
    op.execute("""CREATE FUNCTION twinpay.guard_representative_state() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Representative authority is retained'; END IF;
      IF NEW.organization_id<>OLD.organization_id OR NEW.revision<>OLD.revision+1 THEN RAISE EXCEPTION 'Representative revision must increase monotonically'; END IF;
      RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER representative_state_revision BEFORE UPDATE OR DELETE ON twinpay.representative_states FOR EACH ROW EXECUTE FUNCTION twinpay.guard_representative_state()')
    op.execute("""CREATE FUNCTION twinpay.guard_buyer_report() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Buyer reports are retained'; END IF;
      IF OLD.status<>'REPORTED' OR NEW.status<>'ADOPTED' OR
        (to_jsonb(NEW)-ARRAY['status','adopted_by','adopted_at','adopted_version_id']) IS DISTINCT FROM
        (to_jsonb(OLD)-ARRAY['status','adopted_by','adopted_at','adopted_version_id']) THEN RAISE EXCEPTION 'Report payload and original initiator are immutable; adoption is single use'; END IF;
      RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER buyer_report_immutable BEFORE UPDATE OR DELETE ON twinpay.buyer_reports FOR EACH ROW EXECUTE FUNCTION twinpay.guard_buyer_report()')
    op.execute("""CREATE FUNCTION twinpay.guard_workflow_origin() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Workflow provenance is immutable'; END IF;
      IF NOT EXISTS(SELECT 1 FROM twinpay.instruction_versions v JOIN twinpay.payment_instructions i ON i.id=v.instruction_id
        JOIN twinpay.representative_requests d ON d.id=NEW.designation_id
        WHERE v.id=NEW.version_id AND v.workflow='REVIEWED_REPRESENTATIVE' AND v.proposed_by=NEW.owner_authorized_by
          AND i.owner_id=NEW.organization_id AND d.organization_id=NEW.organization_id AND d.status='APPROVED') THEN
        RAISE EXCEPTION 'Workflow provenance binding invalid'; END IF;
      IF NEW.origin='BUYER_REPORT' AND NOT EXISTS(SELECT 1 FROM twinpay.buyer_reports r JOIN twinpay.instruction_versions v ON v.id=NEW.version_id
        WHERE r.id=NEW.report_id AND r.initiator_id=NEW.initiator_id AND r.owner_id=NEW.organization_id
          AND r.instruction_id=v.instruction_id AND r.fingerprint=v.fingerprint AND r.designation_id=NEW.designation_id
          AND r.representative_revision=NEW.representative_revision) THEN RAISE EXCEPTION 'Report adoption provenance invalid'; END IF;
      RETURN NEW; END $$""")
    op.execute('CREATE TRIGGER workflow_origin_immutable BEFORE INSERT OR UPDATE OR DELETE ON twinpay.workflow_origins FOR EACH ROW EXECUTE FUNCTION twinpay.guard_workflow_origin()')
    op.execute("""CREATE FUNCTION twinpay.block_reviewed_activation() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE guarded boolean; BEGIN
      IF TG_TABLE_NAME='instruction_versions' THEN guarded=NEW.workflow='REVIEWED_REPRESENTATIVE' AND NEW.status='ACTIVE';
      ELSIF TG_TABLE_NAME='payment_instructions' THEN
        SELECT workflow='REVIEWED_REPRESENTATIVE' INTO guarded FROM twinpay.instruction_versions WHERE id=NEW.current_version_id;
      ELSE
        SELECT workflow='REVIEWED_REPRESENTATIVE' AND NEW.status='ACTIVATED' INTO guarded FROM twinpay.instruction_versions WHERE id=NEW.version_id;
      END IF;
      IF guarded THEN RAISE EXCEPTION 'Reviewed workflow activation is blocked until Upgrade 6'; END IF;
      RETURN NEW; END $$""")
    for table in ('instruction_versions','payment_instructions','change_requests'):
        op.execute('CREATE TRIGGER block_reviewed_activation BEFORE INSERT OR UPDATE ON twinpay.'+table+' FOR EACH ROW EXECUTE FUNCTION twinpay.block_reviewed_activation()')
    for table in ('representative_requests','representative_states','buyer_reports','workflow_origins'):
        op.execute('REVOKE ALL ON twinpay.'+table+' FROM PUBLIC')
        op.execute("""DO $$ DECLARE r text; BEGIN FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
          IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=r) THEN EXECUTE format('REVOKE ALL ON twinpay."""+table+""" FROM %I',r); END IF;
        END LOOP; END $$""")
    for function in ('guard_established_contact','guard_representative_request','guard_representative_state','guard_buyer_report','guard_workflow_origin','block_reviewed_activation'):
        op.execute('REVOKE ALL ON FUNCTION twinpay.'+function+'() FROM PUBLIC')
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
      GRANT SELECT,INSERT ON twinpay.representative_requests,twinpay.representative_states,twinpay.buyer_reports,twinpay.workflow_origins TO twinpay_runtime;
      GRANT UPDATE(status,decided_by,reason,decided_at) ON twinpay.representative_requests TO twinpay_runtime;
      GRANT UPDATE(revision,designation_id) ON twinpay.representative_states TO twinpay_runtime;
      GRANT UPDATE(status,adopted_by,adopted_at,adopted_version_id) ON twinpay.buyer_reports TO twinpay_runtime;
    END IF; END $$""")


def downgrade():
    raise RuntimeError('Designation, report and proposal provenance are retained')
