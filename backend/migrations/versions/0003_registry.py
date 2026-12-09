"""Immutable instruction registry and scoped sharing. Snapshot DDL; no live-model imports."""
from alembic import op
revision='0003_registry'
down_revision='0002_identity'
branch_labels=None
depends_on=None

DDL = [
    """CREATE TABLE twinpay.payment_instructions (
	id VARCHAR(36) NOT NULL, 
	owner_id VARCHAR(36) NOT NULL, 
	label VARCHAR(120) NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	current_version_id VARCHAR(36), 
	latest_version_number INTEGER NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_payment_instructions PRIMARY KEY (id), 
	CONSTRAINT uq_payment_instructions_owner_id UNIQUE (owner_id, currency), 
	CONSTRAINT ck_payment_instructions_supported_currency CHECK (currency IN ('USD','EUR','GBP','BDT')), 
	CONSTRAINT ck_payment_instructions_positive_latest_version CHECK (latest_version_number >= 1), 
	CONSTRAINT fk_payment_instructions_owner_id_organizations FOREIGN KEY(owner_id) REFERENCES twinpay.organizations (id)
)""",
    """CREATE TABLE twinpay.instruction_versions (
	id VARCHAR(36) NOT NULL, 
	instruction_id VARCHAR(36) NOT NULL, 
	number INTEGER NOT NULL, 
	base_version_id VARCHAR(36), 
	encrypted_payload TEXT NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	canonical_schema VARCHAR(50) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	proposed_by VARCHAR(36) NOT NULL, 
	membership_revision INTEGER NOT NULL, 
	user_revision INTEGER NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_instruction_versions PRIMARY KEY (id), 
	CONSTRAINT uq_instruction_versions_instruction_id UNIQUE (instruction_id, number), 
	CONSTRAINT uq_instruction_versions_instruction_id_id UNIQUE (instruction_id, id),
	CONSTRAINT ck_instruction_versions_positive_number CHECK (number >= 1), 
	CONSTRAINT ck_instruction_versions_valid_status CHECK (status IN ('PROPOSED','ACTIVE','SUPERSEDED','SUSPENDED','REJECTED')), 
	CONSTRAINT fk_instruction_versions_instruction_id_payment_instructions FOREIGN KEY(instruction_id) REFERENCES twinpay.payment_instructions (id), 
	CONSTRAINT fk_instruction_versions_proposed_by_users FOREIGN KEY(proposed_by) REFERENCES twinpay.users (id)
)""",
    """CREATE TABLE twinpay.change_requests (
	id VARCHAR(36) NOT NULL, 
	instruction_id VARCHAR(36) NOT NULL, 
	version_id VARCHAR(36) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_change_requests PRIMARY KEY (id), 
	CONSTRAINT uq_change_requests_version_id UNIQUE (version_id), 
	CONSTRAINT fk_change_version FOREIGN KEY(instruction_id, version_id) REFERENCES twinpay.instruction_versions (instruction_id, id), 
	CONSTRAINT ck_change_requests_valid_status CHECK (status IN ('PROPOSED','VERIFIED','APPROVED','REJECTED','ACTIVATED')), 
	CONSTRAINT fk_change_requests_instruction_id_payment_instructions FOREIGN KEY(instruction_id) REFERENCES twinpay.payment_instructions (id)
)""",
    """CREATE TABLE twinpay.instruction_access_grants (
	id VARCHAR(36) NOT NULL, 
	instruction_id VARCHAR(36) NOT NULL, 
	grantee_id VARCHAR(36) NOT NULL, 
	relationship_id VARCHAR(36) NOT NULL, 
	active BOOLEAN NOT NULL, 
	CONSTRAINT pk_instruction_access_grants PRIMARY KEY (id), 
	CONSTRAINT uq_instruction_access_grants_instruction_id UNIQUE (instruction_id, grantee_id), 
	CONSTRAINT fk_instruction_access_grants_instruction_id_payment_ins_a753 FOREIGN KEY(instruction_id) REFERENCES twinpay.payment_instructions (id), 
	CONSTRAINT fk_instruction_access_grants_grantee_id_organizations FOREIGN KEY(grantee_id) REFERENCES twinpay.organizations (id), 
	CONSTRAINT fk_instruction_access_grants_relationship_id_relationships FOREIGN KEY(relationship_id) REFERENCES twinpay.relationships (id)
)""",
    """ALTER TABLE twinpay.payment_instructions ADD CONSTRAINT fk_instruction_current_version FOREIGN KEY(id, current_version_id) REFERENCES twinpay.instruction_versions (instruction_id, id)""",
    """ALTER TABLE twinpay.instruction_versions ADD CONSTRAINT fk_version_base FOREIGN KEY(instruction_id, base_version_id) REFERENCES twinpay.instruction_versions (instruction_id, id)""",
    """CREATE UNIQUE INDEX uq_one_active_instruction_version ON twinpay.instruction_versions (instruction_id) WHERE status = 'ACTIVE'"""
]

def upgrade():
    for statement in DDL:
        op.execute(statement)
    op.execute("""CREATE FUNCTION twinpay.guard_instruction_version() RETURNS trigger
      LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Instruction version deletion is forbidden'; END IF;
      IF TG_OP='INSERT' THEN
        IF NEW.status <> 'PROPOSED' THEN RAISE EXCEPTION 'New versions must be proposed'; END IF;
      ELSE
        IF (to_jsonb(NEW)-'status') IS DISTINCT FROM (to_jsonb(OLD)-'status') THEN
          RAISE EXCEPTION 'Instruction version content is immutable';
        END IF;
      END IF;
      RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER guard_instruction_version BEFORE INSERT OR UPDATE OR DELETE
      ON twinpay.instruction_versions FOR EACH ROW EXECUTE FUNCTION twinpay.guard_instruction_version()""")
    op.execute("""CREATE FUNCTION twinpay.guard_instruction_identity() RETURNS trigger
      LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Instruction registry deletion is forbidden'; END IF;
      IF TG_OP='INSERT' THEN
        IF NEW.current_version_id IS NOT NULL OR NEW.latest_version_number<>1 THEN
          RAISE EXCEPTION 'Initial instruction must be unapproved';
        END IF;
      ELSE
        IF (to_jsonb(NEW)-'current_version_id'-'latest_version_number') IS DISTINCT FROM
           (to_jsonb(OLD)-'current_version_id'-'latest_version_number') THEN
          RAISE EXCEPTION 'Instruction registry identity is immutable';
        END IF;
        IF NEW.latest_version_number NOT IN (OLD.latest_version_number,OLD.latest_version_number+1) THEN
          RAISE EXCEPTION 'Invalid instruction version sequence';
        END IF;
      END IF;
      RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER guard_instruction_identity BEFORE INSERT OR UPDATE OR DELETE
      ON twinpay.payment_instructions FOR EACH ROW EXECUTE FUNCTION twinpay.guard_instruction_identity()""")
    op.execute("""CREATE FUNCTION twinpay.guard_change_snapshot() RETURNS trigger
      LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Change request deletion is forbidden'; END IF;
      IF TG_OP='INSERT' THEN
        IF NEW.status<>'PROPOSED' THEN RAISE EXCEPTION 'New requests must be proposed'; END IF;
      ELSE
        IF (to_jsonb(NEW)-'status') IS DISTINCT FROM (to_jsonb(OLD)-'status') THEN
          RAISE EXCEPTION 'Change request snapshot is immutable';
        END IF;
      END IF;
      RETURN NEW;
    END $$""")
    op.execute("""CREATE TRIGGER guard_change_snapshot BEFORE INSERT OR UPDATE OR DELETE
      ON twinpay.change_requests FOR EACH ROW EXECUTE FUNCTION twinpay.guard_change_snapshot()""")
    op.execute("REVOKE ALL ON twinpay.payment_instructions,twinpay.instruction_versions,twinpay.change_requests,twinpay.instruction_access_grants FROM PUBLIC")
    op.execute("""DO $$ DECLARE r text; BEGIN
      FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=r) THEN
          EXECUTE format('REVOKE ALL ON twinpay.payment_instructions,twinpay.instruction_versions,twinpay.change_requests,twinpay.instruction_access_grants FROM %I',r);
        END IF;
      END LOOP;
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
        GRANT SELECT ON twinpay.payment_instructions,twinpay.instruction_versions,twinpay.change_requests,twinpay.instruction_access_grants TO twinpay_runtime;
        GRANT INSERT ON twinpay.payment_instructions,twinpay.instruction_versions,twinpay.change_requests TO twinpay_runtime;
        GRANT UPDATE(latest_version_number) ON twinpay.payment_instructions TO twinpay_runtime;
      END IF;
    END $$""")
    op.execute('REVOKE ALL ON FUNCTION twinpay.guard_instruction_version(),twinpay.guard_instruction_identity(),twinpay.guard_change_snapshot() FROM PUBLIC')

def downgrade():
    raise RuntimeError('Registry history is not destroyed automatically. Use a disposable test database for resets.')
