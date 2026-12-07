"""Module 5: fresh validation snapshots, synchronous revalidation and suspension."""
from alembic import op
revision='0006_validation'
down_revision='0005_transactions'
branch_labels=None
depends_on=None
DDL = [
    """CREATE TABLE twinpay.validation_records (
	id VARCHAR(36) NOT NULL, 
	transaction_id VARCHAR(36) NOT NULL, 
	revision_id VARCHAR(36) NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	organization_id VARCHAR(36) NOT NULL, 
	user_revision INTEGER NOT NULL, 
	membership_revision INTEGER NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	bound_instruction_version_id VARCHAR(36) NOT NULL, 
	current_instruction_version_id VARCHAR(36), 
	outcome VARCHAR(30) NOT NULL, 
	reason_codes JSON NOT NULL, 
	exporter_confirmed BOOLEAN NOT NULL, 
	buyer_confirmed BOOLEAN NOT NULL, 
	checked_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_validation_records PRIMARY KEY (id), 
	CONSTRAINT fk_validation_revision FOREIGN KEY(transaction_id, revision_id) REFERENCES twinpay.transaction_revisions (transaction_id, id), 
	CONSTRAINT ck_validation_records_valid_outcome CHECK (outcome IN ('VALID','PENDING_CONFIRMATION','REVALIDATION_REQUIRED','SUSPENDED','NOT_OPEN')), 
	CONSTRAINT fk_validation_records_transaction_id_transactions FOREIGN KEY(transaction_id) REFERENCES twinpay.transactions (id), 
	CONSTRAINT fk_validation_records_actor_id_users FOREIGN KEY(actor_id) REFERENCES twinpay.users (id), 
	CONSTRAINT fk_validation_records_organization_id_organizations FOREIGN KEY(organization_id) REFERENCES twinpay.organizations (id), 
	CONSTRAINT fk_validation_records_bound_instruction_version_id_inst_72b1 FOREIGN KEY(bound_instruction_version_id) REFERENCES twinpay.instruction_versions (id), 
	CONSTRAINT fk_validation_records_current_instruction_version_id_in_358d FOREIGN KEY(current_instruction_version_id) REFERENCES twinpay.instruction_versions (id)
)""",
    """CREATE TABLE twinpay.instruction_suspensions (
	id VARCHAR(36) NOT NULL, 
	instruction_id VARCHAR(36) NOT NULL, 
	version_id VARCHAR(36) NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	organization_id VARCHAR(36) NOT NULL, 
	user_revision INTEGER NOT NULL, 
	membership_revision INTEGER NOT NULL, 
	reason VARCHAR(200) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_instruction_suspensions PRIMARY KEY (id), 
	CONSTRAINT fk_suspension_version FOREIGN KEY(instruction_id, version_id) REFERENCES twinpay.instruction_versions (instruction_id, id), 
	CONSTRAINT uq_instruction_suspensions_version_id UNIQUE (version_id), 
	CONSTRAINT fk_instruction_suspensions_instruction_id_payment_instructions FOREIGN KEY(instruction_id) REFERENCES twinpay.payment_instructions (id), 
	CONSTRAINT fk_instruction_suspensions_actor_id_users FOREIGN KEY(actor_id) REFERENCES twinpay.users (id), 
	CONSTRAINT fk_instruction_suspensions_organization_id_organizations FOREIGN KEY(organization_id) REFERENCES twinpay.organizations (id)
)"""
]

def upgrade():
    op.execute("""ALTER TABLE twinpay.transactions
      ADD COLUMN revalidation_required boolean NOT NULL DEFAULT false,
      ADD COLUMN revalidation_reason varchar(40),ADD COLUMN revalidation_at timestamptz,
      ADD COLUMN required_instruction_version_id varchar(36),
      ADD CONSTRAINT fk_transaction_required_instruction FOREIGN KEY(instruction_id,required_instruction_version_id)
        REFERENCES twinpay.instruction_versions(instruction_id,id),
      ADD CONSTRAINT ck_transactions_consistent_revalidation_marker CHECK
        ((revalidation_required AND revalidation_reason IS NOT NULL AND revalidation_at IS NOT NULL) OR
        (NOT revalidation_required AND revalidation_reason IS NULL AND revalidation_at IS NULL AND required_instruction_version_id IS NULL))""")
    op.execute("""CREATE OR REPLACE FUNCTION twinpay.guard_transaction_identity() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Transaction history cannot be deleted'; END IF;
      IF TG_OP='INSERT' THEN
        IF NEW.status<>'OPEN' OR NEW.current_revision_id IS NOT NULL OR NEW.latest_revision_number<>1 OR NEW.revalidation_required THEN
          RAISE EXCEPTION 'New transactions must be open, unmarked and start at revision one';
        END IF;
      ELSE
        IF (to_jsonb(NEW)-'status'-'current_revision_id'-'latest_revision_number'-'revalidation_required'-'revalidation_reason'-'revalidation_at'-'required_instruction_version_id') IS DISTINCT FROM
           (to_jsonb(OLD)-'status'-'current_revision_id'-'latest_revision_number'-'revalidation_required'-'revalidation_reason'-'revalidation_at'-'required_instruction_version_id') THEN
          RAISE EXCEPTION 'Transaction identity is immutable';
        END IF;
        IF OLD.status='CANCELLED' AND NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION 'Cancelled transactions are immutable'; END IF;
        IF NEW.latest_revision_number NOT IN (OLD.latest_revision_number,OLD.latest_revision_number+1) THEN RAISE EXCEPTION 'Invalid transaction revision sequence'; END IF;
        IF NEW.status NOT IN ('OPEN','CANCELLED') THEN RAISE EXCEPTION 'Transaction closure is disabled'; END IF;
      END IF;
      RETURN NEW;
    END $$""")
    for statement in DDL:op.execute(statement)
    op.execute("""CREATE FUNCTION twinpay.guard_validation_snapshot() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      RAISE EXCEPTION 'Validation and suspension snapshots are immutable';
    END $$""")
    for table in ('validation_records','instruction_suspensions'):
        op.execute(f'CREATE TRIGGER guard_validation_snapshot BEFORE UPDATE OR DELETE ON twinpay.{table} FOR EACH ROW EXECUTE FUNCTION twinpay.guard_validation_snapshot()')
    # Backfill an honest derived marker for transactions already stale at migration time.
    op.execute("""UPDATE twinpay.transactions t SET revalidation_required=true,
      revalidation_reason=CASE WHEN v.id IS NULL OR v.status<>'ACTIVE' THEN 'INSTRUCTION_SUSPENDED' ELSE 'INSTRUCTION_CHANGED' END,
      revalidation_at=CURRENT_TIMESTAMP,required_instruction_version_id=i.current_version_id
      FROM twinpay.transaction_revisions r,twinpay.payment_instructions i LEFT JOIN twinpay.instruction_versions v ON v.id=i.current_version_id
      WHERE t.current_revision_id=r.id AND t.instruction_id=i.id AND t.status='OPEN'
        AND (i.current_version_id IS DISTINCT FROM r.instruction_version_id OR v.id IS NULL OR v.status<>'ACTIVE')""")
    op.execute('CREATE INDEX ix_transactions_instruction_status ON twinpay.transactions(instruction_id,status)')
    op.execute('CREATE INDEX ix_validation_records_transaction_checked ON twinpay.validation_records(transaction_id,checked_at)')
    op.execute('REVOKE ALL ON twinpay.validation_records,twinpay.instruction_suspensions FROM PUBLIC')
    op.execute("""DO $$ DECLARE r text; BEGIN
      FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=r) THEN
          EXECUTE format('REVOKE ALL ON twinpay.validation_records,twinpay.instruction_suspensions FROM %I',r);
        END IF;
      END LOOP;
      IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
        GRANT SELECT,INSERT ON twinpay.validation_records,twinpay.instruction_suspensions TO twinpay_runtime;
        GRANT UPDATE(revalidation_required,revalidation_reason,revalidation_at,required_instruction_version_id) ON twinpay.transactions TO twinpay_runtime;
      END IF;
    END $$""")
    op.execute('REVOKE ALL ON FUNCTION twinpay.guard_validation_snapshot() FROM PUBLIC')

def downgrade():
    raise RuntimeError('Validation history is not deleted automatically. Use an isolated test database for resets.')
