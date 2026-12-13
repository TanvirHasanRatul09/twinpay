"""Keyed address lookup for reviewer-only inbound history."""
from alembic import op

revision='0016_inbound_history'
down_revision='0015_inbound_sms'
branch_labels=depends_on=None

def upgrade():
    op.execute('ALTER TABLE twinpay.inbound_sms ADD COLUMN source_hash varchar(64)')
    op.execute('CREATE INDEX ix_inbound_sms_source_hash_received ON twinpay.inbound_sms(source_hash,received_at DESC)')

def downgrade():
    op.execute('DROP INDEX twinpay.ix_inbound_sms_source_hash_received')
    op.execute('ALTER TABLE twinpay.inbound_sms DROP COLUMN source_hash')
