"""Module 1 identity, sessions, organization setup and audit."""
from alembic import op
revision = '0002_identity'
down_revision = '0001_foundation'
branch_labels = None
depends_on = None
DDL = [
    """CREATE TABLE twinpay.organizations (
	id VARCHAR(36) NOT NULL, 
	name VARCHAR(160) NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	eligible BOOLEAN NOT NULL, 
	review_status VARCHAR(50) NOT NULL, 
	CONSTRAINT pk_organizations PRIMARY KEY (id)
)""",
    """CREATE TABLE twinpay.users (
	id VARCHAR(36) NOT NULL, 
	email VARCHAR(160) NOT NULL, 
	password_hash VARCHAR(300) NOT NULL, 
	totp_encrypted VARCHAR(500) NOT NULL, 
	last_totp_step INTEGER NOT NULL, 
	active BOOLEAN NOT NULL, 
	auth_revision INTEGER NOT NULL, 
	CONSTRAINT pk_users PRIMARY KEY (id), 
	CONSTRAINT uq_users_email UNIQUE (email)
)""",
    """CREATE TABLE twinpay.memberships (
	id VARCHAR(36) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	organization_id VARCHAR(36) NOT NULL, 
	role VARCHAR(30) NOT NULL, 
	active BOOLEAN NOT NULL, 
	auth_revision INTEGER NOT NULL, 
	CONSTRAINT pk_memberships PRIMARY KEY (id), 
	CONSTRAINT uq_memberships_user_id UNIQUE (user_id), 
	CONSTRAINT ck_memberships_valid_role CHECK (role IN ('requester','verifier','approver','operator','reviewer')), 
	CONSTRAINT fk_memberships_user_id_users FOREIGN KEY(user_id) REFERENCES twinpay.users (id), 
	CONSTRAINT fk_memberships_organization_id_organizations FOREIGN KEY(organization_id) REFERENCES twinpay.organizations (id)
)""",
    """CREATE TABLE twinpay.sessions (
	token_hash VARCHAR(64) NOT NULL, 
	user_id VARCHAR(36) NOT NULL, 
	user_revision INTEGER NOT NULL, 
	membership_revision INTEGER NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	step_up_at TIMESTAMP WITH TIME ZONE, 
	CONSTRAINT pk_sessions PRIMARY KEY (token_hash), 
	CONSTRAINT fk_sessions_user_id_users FOREIGN KEY(user_id) REFERENCES twinpay.users (id)
)""",
    """CREATE TABLE twinpay.trusted_contacts (
	id VARCHAR(36) NOT NULL, 
	organization_id VARCHAR(36) NOT NULL, 
	label VARCHAR(120) NOT NULL, 
	channel VARCHAR(40) NOT NULL, 
	CONSTRAINT pk_trusted_contacts PRIMARY KEY (id), 
	CONSTRAINT uq_trusted_contacts_organization_id UNIQUE (organization_id), 
	CONSTRAINT fk_trusted_contacts_organization_id_organizations FOREIGN KEY(organization_id) REFERENCES twinpay.organizations (id)
)""",
    """CREATE TABLE twinpay.relationships (
	id VARCHAR(36) NOT NULL, 
	exporter_id VARCHAR(36) NOT NULL, 
	buyer_id VARCHAR(36) NOT NULL, 
	active BOOLEAN NOT NULL, 
	CONSTRAINT pk_relationships PRIMARY KEY (id), 
	CONSTRAINT uq_relationships_exporter_id UNIQUE (exporter_id, buyer_id), 
	CONSTRAINT fk_relationships_exporter_id_organizations FOREIGN KEY(exporter_id) REFERENCES twinpay.organizations (id), 
	CONSTRAINT fk_relationships_buyer_id_organizations FOREIGN KEY(buyer_id) REFERENCES twinpay.organizations (id)
)""",
    """CREATE TABLE twinpay.audit_events (
	id VARCHAR(36) NOT NULL, 
	organization_id VARCHAR(36) NOT NULL, 
	actor_id VARCHAR(36) NOT NULL, 
	event VARCHAR(80) NOT NULL, 
	object_ref VARCHAR(80) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	CONSTRAINT pk_audit_events PRIMARY KEY (id), 
	CONSTRAINT fk_audit_events_organization_id_organizations FOREIGN KEY(organization_id) REFERENCES twinpay.organizations (id), 
	CONSTRAINT fk_audit_events_actor_id_users FOREIGN KEY(actor_id) REFERENCES twinpay.users (id)
)""",
    """CREATE TABLE twinpay.auth_rate_limits (
	key VARCHAR(64) NOT NULL, 
	"window" INTEGER NOT NULL, 
	count INTEGER NOT NULL, 
	CONSTRAINT pk_auth_rate_limits PRIMARY KEY (key, "window")
)"""
]

def upgrade():
    for statement in DDL:
        op.execute(statement)
    op.execute('REVOKE ALL ON ALL TABLES IN SCHEMA twinpay FROM PUBLIC')
    # Supabase roles may not exist in a local PostgreSQL test server.
    op.execute("""DO $$ DECLARE r text; BEGIN
      FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=r) THEN
          EXECUTE format('REVOKE ALL ON SCHEMA twinpay FROM %I',r);
          EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA twinpay FROM %I',r);
        END IF;
      END LOOP;
    END $$""")

def downgrade():
    raise RuntimeError('Identity data is not dropped automatically. Use a disposable test database for resets.')
