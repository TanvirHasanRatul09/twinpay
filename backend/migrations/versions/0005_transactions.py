"""Module 4: immutable transaction revisions and exact dual-party attestations."""
from alembic import op
revision='0005_transactions'
down_revision='0004_reviews'
branch_labels=None
depends_on=None
DDL = [
    """CREATE TABLE twinpay.transactions (
	id VARCHAR(36) NOT NULL, 
	exporter_id VARCHAR(36) NOT NULL, 
	buyer_id VARCHAR(36) NOT NULL, 
	relationship_id VARCHAR(36) NOT NULL, 
	instruction_id VARCHAR(36) NOT NULL, 
	client_request_id VARCHAR(36) NOT NULL, 
	current_revision_id VARCHAR(36), 
	latest_revision_number INTEGER NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	created_by VARCHAR(36) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_transactions PRIMARY KEY (id), 
	CONSTRAINT uq_transactions_exporter_id UNIQUE (exporter_id, client_request_id), 
	CONSTRAINT ck_transactions_distinct_parties CHECK (exporter_id <> buyer_id), 
	CONSTRAINT ck_transactions_supported_status CHECK (status IN ('OPEN','CANCELLED')), 
	CONSTRAINT ck_transactions_positive_revision_number CHECK (latest_revision_number >= 1), 
	CONSTRAINT fk_transactions_exporter_id_organizations FOREIGN KEY(exporter_id) REFERENCES twinpay.organizations (id), 
	CONSTRAINT fk_transactions_buyer_id_organizations FOREIGN KEY(buyer_id) REFERENCES twinpay.organizations (id), 
	CONSTRAINT fk_transactions_relationship_id_relationships FOREIGN KEY(relationship_id) REFERENCES twinpay.relationships (id), 
	CONSTRAINT fk_transactions_instruction_id_payment_instructions FOREIGN KEY(instruction_id) REFERENCES twinpay.payment_instructions (id), 
	CONSTRAINT fk_transactions_created_by_users FOREIGN KEY(created_by) REFERENCES twinpay.users (id)
)""",
    """CREATE TABLE twinpay.transaction_revisions (
	id VARCHAR(36) NOT NULL, 
	transaction_id VARCHAR(36) NOT NULL, 
	number INTEGER NOT NULL, 
	invoice VARCHAR(80) NOT NULL, 
	amount NUMERIC(18, 2) NOT NULL, 
	currency VARCHAR(3) NOT NULL, 
	instruction_id VARCHAR(36) NOT NULL, 
	instruction_version_id VARCHAR(36) NOT NULL, 
	instruction_fingerprint VARCHAR(64) NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	created_by VARCHAR(36) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_transaction_revisions PRIMARY KEY (id), 
	CONSTRAINT uq_transaction_revisions_transaction_id UNIQUE (transaction_id, number), 
	CONSTRAINT uq_transaction_revisions_transaction_id_id UNIQUE (transaction_id, id),
	CONSTRAINT ck_transaction_revisions_positive_revision_number CHECK (number >= 1), 
	CONSTRAINT ck_transaction_revisions_positive_amount CHECK (amount > 0), 
	CONSTRAINT ck_transaction_revisions_supported_currency CHECK (currency IN ('USD','EUR','GBP','BDT')), 
	CONSTRAINT fk_transaction_revision_instruction_version FOREIGN KEY(instruction_id, instruction_version_id) REFERENCES twinpay.instruction_versions (instruction_id, id), 
	CONSTRAINT fk_transaction_revisions_transaction_id_transactions FOREIGN KEY(transaction_id) REFERENCES twinpay.transactions (id), 
	CONSTRAINT fk_transaction_revisions_instruction_id_payment_instructions FOREIGN KEY(instruction_id) REFERENCES twinpay.payment_instructions (id), 
	CONSTRAINT fk_transaction_revisions_created_by_users FOREIGN KEY(created_by) REFERENCES twinpay.users (id)
)""",
    """CREATE TABLE twinpay.attestations (
	id VARCHAR(36) NOT NULL, 
	transaction_id VARCHAR(36) NOT NULL, 
	revision_id VARCHAR(36) NOT NULL, 
	organization_id VARCHAR(36) NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	user_revision INTEGER NOT NULL, 
	membership_revision INTEGER NOT NULL, 
	fingerprint VARCHAR(64) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_attestations PRIMARY KEY (id), 
	CONSTRAINT fk_attestation_revision FOREIGN KEY(transaction_id, revision_id) REFERENCES twinpay.transaction_revisions (transaction_id, id), 
	CONSTRAINT uq_attestations_revision_id UNIQUE (revision_id, organization_id, actor_id, user_revision, membership_revision), 
	CONSTRAINT fk_attestations_transaction_id_transactions FOREIGN KEY(transaction_id) REFERENCES twinpay.transactions (id), 
	CONSTRAINT fk_attestations_organization_id_organizations FOREIGN KEY(organization_id) REFERENCES twinpay.organizations (id), 
	CONSTRAINT fk_attestations_actor_id_users FOREIGN KEY(actor_id) REFERENCES twinpay.users (id)
)""",
    """ALTER TABLE twinpay.transactions ADD CONSTRAINT fk_transaction_current_revision FOREIGN KEY(id, current_revision_id) REFERENCES twinpay.transaction_revisions (transaction_id, id)"""
]

def upgrade():
    for statement in DDL:op.execute(statement)
    op.execute("""CREATE FUNCTION twinpay.guard_transaction_identity() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Transaction history cannot be deleted'; END IF;
      IF TG_OP='INSERT' THEN
        IF NEW.status<>'OPEN' OR NEW.current_revision_id IS NOT NULL OR NEW.latest_revision_number<>1 THEN
          RAISE EXCEPTION 'New transactions must be open and start at revision one';
        END IF;
      ELSE
        IF (to_jsonb(NEW)-'status'-'current_revision_id'-'latest_revision_number') IS DISTINCT FROM
           (to_jsonb(OLD)-'status'-'current_revision_id'-'latest_revision_number') THEN
          RAISE EXCEPTION 'Transaction identity is immutable';
        END IF;
        IF OLD.status='CANCELLED' AND NEW IS DISTINCT FROM OLD THEN RAISE EXCEPTION 'Cancelled transactions are immutable'; END IF;
        IF NEW.latest_revision_number NOT IN (OLD.latest_revision_number,OLD.latest_revision_number+1) THEN
          RAISE EXCEPTION 'Invalid transaction revision sequence';
        END IF;
        IF NEW.status NOT IN ('OPEN','CANCELLED') THEN RAISE EXCEPTION 'Transaction closure is disabled'; END IF;
      END IF;
      RETURN NEW;
    END $$""")
    op.execute('CREATE TRIGGER guard_transaction_identity BEFORE INSERT OR UPDATE OR DELETE ON twinpay.transactions FOR EACH ROW EXECUTE FUNCTION twinpay.guard_transaction_identity()')
    op.execute("""CREATE FUNCTION twinpay.guard_transaction_head() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      PERFORM 1 FROM twinpay.transactions t JOIN twinpay.transaction_revisions r ON r.id=t.current_revision_id AND r.transaction_id=t.id
        WHERE t.id=NEW.id AND r.number=t.latest_revision_number AND r.instruction_id=t.instruction_id;
      IF NOT FOUND THEN RAISE EXCEPTION 'A transaction must have its exact latest revision at commit'; END IF;
      RETURN NULL;
    END $$""")
    op.execute('CREATE CONSTRAINT TRIGGER guard_transaction_head AFTER INSERT OR UPDATE ON twinpay.transactions DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION twinpay.guard_transaction_head()')
    op.execute("""CREATE FUNCTION twinpay.guard_transaction_revision() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Transaction revision snapshots are immutable'; END IF;
      PERFORM 1 FROM twinpay.transactions t JOIN twinpay.payment_instructions i ON i.id=t.instruction_id
        JOIN twinpay.instruction_versions v ON v.id=NEW.instruction_version_id AND v.instruction_id=i.id
        WHERE t.id=NEW.transaction_id AND t.status='OPEN' AND t.instruction_id=NEW.instruction_id AND i.owner_id=t.exporter_id
          AND NEW.number=t.latest_revision_number AND NEW.currency=i.currency AND NEW.instruction_fingerprint=v.fingerprint
          AND i.current_version_id=v.id AND v.status='ACTIVE';
      IF NOT FOUND THEN RAISE EXCEPTION 'Revision does not bind the current active payee instruction'; END IF;
      RETURN NEW;
    END $$""")
    op.execute('CREATE TRIGGER guard_transaction_revision BEFORE INSERT OR UPDATE OR DELETE ON twinpay.transaction_revisions FOR EACH ROW EXECUTE FUNCTION twinpay.guard_transaction_revision()')
    op.execute("""CREATE FUNCTION twinpay.guard_attestation() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Attestation evidence is immutable'; END IF;
      PERFORM 1 FROM twinpay.transactions t JOIN twinpay.transaction_revisions r ON r.id=t.current_revision_id AND r.transaction_id=t.id
        JOIN twinpay.payment_instructions i ON i.id=t.instruction_id
        JOIN twinpay.instruction_versions v ON v.id=r.instruction_version_id AND v.instruction_id=i.id
        JOIN twinpay.users u ON u.id=NEW.actor_id
        JOIN twinpay.memberships m ON m.user_id=u.id
        WHERE t.id=NEW.transaction_id AND t.status='OPEN' AND r.id=NEW.revision_id AND r.fingerprint=NEW.fingerprint
          AND NEW.organization_id IN (t.exporter_id,t.buyer_id) AND m.organization_id=NEW.organization_id
          AND m.role='operator' AND m.active AND u.active AND m.auth_revision=NEW.membership_revision AND u.auth_revision=NEW.user_revision
          AND i.current_version_id=v.id AND v.status='ACTIVE';
      IF NOT FOUND THEN RAISE EXCEPTION 'Attestation is not authorized for the exact current revision'; END IF;
      RETURN NEW;
    END $$""")
    op.execute('CREATE TRIGGER guard_attestation BEFORE INSERT OR UPDATE OR DELETE ON twinpay.attestations FOR EACH ROW EXECUTE FUNCTION twinpay.guard_attestation()')
    op.execute('REVOKE ALL ON twinpay.transactions,twinpay.transaction_revisions,twinpay.attestations FROM PUBLIC')
    op.execute("""DO $$ DECLARE r text; BEGIN
      FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=r) THEN
          EXECUTE format('REVOKE ALL ON twinpay.transactions,twinpay.transaction_revisions,twinpay.attestations FROM %I',r);
        END IF;
      END LOOP;
      IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
        GRANT SELECT,INSERT ON twinpay.transactions,twinpay.transaction_revisions,twinpay.attestations TO twinpay_runtime;
        GRANT UPDATE(status,current_revision_id,latest_revision_number) ON twinpay.transactions TO twinpay_runtime;
      END IF;
    END $$""")
    op.execute('REVOKE ALL ON FUNCTION twinpay.guard_transaction_identity(),twinpay.guard_transaction_head(),twinpay.guard_transaction_revision(),twinpay.guard_attestation() FROM PUBLIC')

def downgrade():
    raise RuntimeError('Transaction evidence is not deleted automatically. Use an isolated test database for resets.')
