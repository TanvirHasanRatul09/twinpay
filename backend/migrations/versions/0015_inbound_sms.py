"""Store untrusted inbound SMS evidence only."""
from alembic import op

revision='0015_inbound_sms'
down_revision='0014_safe_activation'
branch_labels=depends_on=None

def upgrade():
    op.execute('''CREATE TABLE twinpay.inbound_sms (
      id varchar(36) PRIMARY KEY, application_id varchar(40) NOT NULL,
      request_id varchar(120) NOT NULL, source_encrypted text NOT NULL,
      message_encrypted text NOT NULL, encoding varchar(3) NOT NULL,
      received_at timestamptz NOT NULL,
      CONSTRAINT uq_inbound_sms_app_request UNIQUE(application_id,request_id),
      CONSTRAINT ck_inbound_sms_encoding CHECK(encoding IN ('0','240','245')))''')
    op.execute("DO $$ BEGIN IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN GRANT SELECT, INSERT ON twinpay.inbound_sms TO twinpay_runtime; END IF; END $$")

def downgrade():
    op.execute('DROP TABLE twinpay.inbound_sms')
