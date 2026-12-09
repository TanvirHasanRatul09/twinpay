"""Module 7: make application audit history append-only at the database boundary."""
from alembic import op

revision = '0008_security_audit'
down_revision = '0007_notifications'
branch_labels = None
depends_on = None


def upgrade():
    # Null actor denotes an automated worker/provider event, not a human action.
    op.execute('ALTER TABLE twinpay.audit_events ALTER COLUMN actor_id DROP NOT NULL')
    op.execute('CREATE INDEX ix_audit_events_organization_created ON twinpay.audit_events (organization_id, created_at DESC, id DESC)')
    op.execute("""CREATE FUNCTION twinpay.guard_audit_event() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN RAISE EXCEPTION 'Audit events are append only'; END $$""")
    op.execute('CREATE TRIGGER audit_event_immutable BEFORE UPDATE OR DELETE ON twinpay.audit_events FOR EACH ROW EXECUTE FUNCTION twinpay.guard_audit_event()')
    op.execute('REVOKE ALL ON FUNCTION twinpay.guard_audit_event() FROM PUBLIC')
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
        GRANT SELECT, INSERT ON twinpay.audit_events TO twinpay_runtime;
        REVOKE UPDATE, DELETE, TRUNCATE ON twinpay.audit_events FROM twinpay_runtime;
      END IF;
    END $$""")


def downgrade():
    raise RuntimeError('Append-only audit protection is not removed automatically.')
