"""Upgrade 2: session-bound TOTP enrollment; preserve established authenticators."""
from alembic import op
revision = '0010_mfa_enrollment'
down_revision = '0009_email_identity'
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE twinpay.mfa_enrollments (
        user_id varchar(36) PRIMARY KEY REFERENCES twinpay.users(id),
        session_hash varchar(64) UNIQUE NOT NULL REFERENCES twinpay.sessions(token_hash) ON DELETE CASCADE,
        encrypted_secret text NOT NULL,
        expires_at timestamptz NOT NULL)""")
    op.execute('REVOKE ALL ON twinpay.mfa_enrollments FROM PUBLIC')
    op.execute("""DO $$ DECLARE r text; BEGIN
      FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=r) THEN
          EXECUTE format('REVOKE ALL ON twinpay.mfa_enrollments FROM %I',r);
        END IF;
      END LOOP;
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
        GRANT SELECT,INSERT,DELETE ON twinpay.mfa_enrollments TO twinpay_runtime;
        GRANT UPDATE(totp_encrypted,auth_revision) ON twinpay.users TO twinpay_runtime;
      END IF;
    END $$""")


def downgrade():
    raise RuntimeError('Authenticator enrollment history is not dropped automatically')
