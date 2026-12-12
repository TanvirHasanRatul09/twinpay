"""Upgrade 1: mailbox identity, no organization provisioning."""
from alembic import op
revision = '0009_email_identity'
down_revision = '0008_security_audit'
branch_labels = depends_on = None

def upgrade():
    # Fail rather than merge or overwrite any historical case-colliding identities.
    op.execute("CREATE UNIQUE INDEX uq_users_normalized_email ON twinpay.users (lower(btrim(email)))")
    op.execute("ALTER TABLE twinpay.users ADD COLUMN email_verified_at timestamptz, ADD COLUMN demo_compat boolean NOT NULL DEFAULT false")
    # Existing provisioned identities are grandfathered, never marked mailbox-verified.
    op.execute("UPDATE twinpay.users SET demo_compat=true")
    op.execute("CREATE TABLE twinpay.email_verifications (user_id varchar(36) PRIMARY KEY REFERENCES twinpay.users(id), token_hash varchar(64) UNIQUE NOT NULL, purpose varchar(30) NOT NULL, expires_at timestamptz NOT NULL, encrypted_message text, attempts integer NOT NULL, next_attempt_at timestamptz NOT NULL, delivery_status varchar(30) NOT NULL)")
    op.execute("REVOKE ALL ON twinpay.email_verifications FROM PUBLIC")
    op.execute("""DO $$ DECLARE r text; BEGIN
      FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=r) THEN
          EXECUTE format('REVOKE ALL ON twinpay.email_verifications FROM %I',r);
        END IF;
      END LOOP;
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
        GRANT SELECT,INSERT,UPDATE,DELETE ON twinpay.email_verifications TO twinpay_runtime;
        GRANT INSERT ON twinpay.users TO twinpay_runtime;
        GRANT UPDATE(email_verified_at) ON twinpay.users TO twinpay_runtime;
      END IF;
    END $$""")

def downgrade():
    raise RuntimeError('Identity history is preserved')
