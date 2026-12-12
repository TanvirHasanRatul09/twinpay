"""Upgrade 3: independent organization/membership governance."""
from alembic import op
revision='0011_organization_governance'
down_revision='0010_mfa_enrollment'
branch_labels=depends_on=None


def upgrade():
    op.execute('ALTER TABLE twinpay.organizations ADD COLUMN auth_revision integer NOT NULL DEFAULT 1')
    op.execute('ALTER TABLE twinpay.memberships ADD COLUMN access_approved boolean NOT NULL DEFAULT false')
    op.execute('UPDATE twinpay.memberships SET access_approved=true WHERE user_id IN (SELECT id FROM twinpay.users WHERE demo_compat)')
    op.execute("""CREATE OR REPLACE FUNCTION twinpay.guard_membership_revision() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF NEW.id<>OLD.id OR NEW.user_id<>OLD.user_id OR NEW.organization_id<>OLD.organization_id THEN
        RAISE EXCEPTION 'Membership identity is immutable';
      END IF;
      IF NEW.active IS DISTINCT FROM OLD.active OR NEW.role IS DISTINCT FROM OLD.role OR NEW.access_approved IS DISTINCT FROM OLD.access_approved THEN
        NEW.auth_revision=greatest(OLD.auth_revision+1,NEW.auth_revision);
      ELSIF NEW.auth_revision<OLD.auth_revision THEN RAISE EXCEPTION 'Authorization revisions cannot decrease'; END IF;
      RETURN NEW; END $$""")
    op.execute("""CREATE TABLE twinpay.platform_authorities (
      user_id varchar(36) PRIMARY KEY REFERENCES twinpay.users(id),active boolean NOT NULL,auth_revision integer NOT NULL)""")
    op.execute("""CREATE TABLE twinpay.organization_applications (
      id varchar(36) PRIMARY KEY,user_id varchar(36) NOT NULL REFERENCES twinpay.users(id),
      kind varchar(10) NOT NULL CHECK(kind IN ('CREATE','JOIN')),
      organization_id varchar(36) REFERENCES twinpay.organizations(id),name varchar(160) NOT NULL,
      organization_kind varchar(20) NOT NULL CHECK(organization_kind IN ('exporter','buyer')),
      requested_role varchar(30) NOT NULL CHECK(requested_role IN ('requester','verifier','approver','operator','reviewer')),
      justification varchar(500) NOT NULL,prior_organization_id varchar(36) REFERENCES twinpay.organizations(id),
      prior_membership_revision integer NOT NULL,status varchar(20) NOT NULL CHECK(status IN ('PENDING','APPROVED','REJECTED')),
      assigned_role varchar(30),decided_by varchar(36) REFERENCES twinpay.users(id),reason varchar(500),
      created_at timestamptz NOT NULL,decided_at timestamptz,
      CHECK(decided_by IS NULL OR decided_by<>user_id),
      CHECK((status='PENDING' AND decided_by IS NULL AND decided_at IS NULL AND assigned_role IS NULL)
         OR (status='REJECTED' AND decided_by IS NOT NULL AND decided_at IS NOT NULL AND assigned_role IS NULL AND reason IS NOT NULL)
         OR (status='APPROVED' AND decided_by IS NOT NULL AND decided_at IS NOT NULL AND organization_id IS NOT NULL AND assigned_role IS NOT NULL AND assigned_role IN ('requester','verifier','approver','operator','reviewer') AND reason IS NOT NULL)))""")
    op.execute("CREATE UNIQUE INDEX uq_pending_organization_application ON twinpay.organization_applications(user_id) WHERE status='PENDING'")
    op.execute("CREATE INDEX ix_organization_application_scope ON twinpay.organization_applications(organization_id,created_at)")
    op.execute("""CREATE TABLE twinpay.organization_invitations (
      id varchar(36) PRIMARY KEY,organization_id varchar(36) NOT NULL REFERENCES twinpay.organizations(id),
      email varchar(160) NOT NULL,token_hash varchar(64) UNIQUE NOT NULL,issuer_id varchar(36) NOT NULL REFERENCES twinpay.users(id),
      issuer_user_revision integer NOT NULL,issuer_membership_revision integer NOT NULL,expires_at timestamptz NOT NULL,
      used_at timestamptz,revoked boolean NOT NULL)""")
    op.execute("""CREATE TABLE twinpay.governance_events (
      id varchar(36) PRIMARY KEY,actor_id varchar(36) REFERENCES twinpay.users(id),subject_id varchar(36) REFERENCES twinpay.users(id),
      organization_id varchar(36) REFERENCES twinpay.organizations(id),event varchar(60) NOT NULL,
      object_ref varchar(80) NOT NULL,reason varchar(500) NOT NULL,details jsonb NOT NULL DEFAULT '{}'::jsonb,created_at timestamptz NOT NULL)""")
    op.execute('CREATE INDEX ix_governance_event_scope ON twinpay.governance_events(organization_id,created_at)')
    op.execute("""CREATE FUNCTION twinpay.guard_governance_event() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN RAISE EXCEPTION 'Governance events are append only'; END $$""")
    op.execute('CREATE TRIGGER governance_event_immutable BEFORE UPDATE OR DELETE ON twinpay.governance_events FOR EACH ROW EXECUTE FUNCTION twinpay.guard_governance_event()')
    op.execute("""CREATE FUNCTION twinpay.guard_organization_application() RETURNS trigger LANGUAGE plpgsql AS $$
      BEGIN
        IF TG_OP='DELETE' THEN RAISE EXCEPTION 'Applications are retained'; END IF;
        IF OLD.status<>'PENDING' OR NEW.status NOT IN ('APPROVED','REJECTED')
          OR (to_jsonb(NEW)-ARRAY['status','organization_id','assigned_role','decided_by','decided_at','reason'])
             IS DISTINCT FROM (to_jsonb(OLD)-ARRAY['status','organization_id','assigned_role','decided_by','decided_at','reason'])
          OR (OLD.kind='JOIN' AND NEW.organization_id IS DISTINCT FROM OLD.organization_id)
        THEN RAISE EXCEPTION 'Application decisions are single use and content immutable'; END IF;
        RETURN NEW;
      END $$""")
    op.execute('CREATE TRIGGER organization_application_immutable BEFORE UPDATE OR DELETE ON twinpay.organization_applications FOR EACH ROW EXECUTE FUNCTION twinpay.guard_organization_application()')
    for name in ('platform_authorities','organization_applications','organization_invitations','governance_events'):
        op.execute('REVOKE ALL ON twinpay.'+name+' FROM PUBLIC')
        op.execute("""DO $$ DECLARE r text; BEGIN
          FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP
            IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=r) THEN
              EXECUTE format('REVOKE ALL ON twinpay."""+name+""" FROM %I',r);
            END IF;
          END LOOP; END $$""")
    op.execute('REVOKE ALL ON FUNCTION twinpay.guard_governance_event(),twinpay.guard_organization_application() FROM PUBLIC')
    op.execute("""DO $$ BEGIN IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN
      GRANT SELECT ON twinpay.platform_authorities TO twinpay_runtime;
      REVOKE INSERT,UPDATE,DELETE,TRUNCATE ON twinpay.platform_authorities FROM twinpay_runtime;
      GRANT SELECT,INSERT ON twinpay.organization_applications,twinpay.organization_invitations,twinpay.governance_events TO twinpay_runtime;
      GRANT UPDATE(status,organization_id,assigned_role,decided_by,decided_at,reason) ON twinpay.organization_applications TO twinpay_runtime;
      GRANT UPDATE(used_at,revoked) ON twinpay.organization_invitations TO twinpay_runtime;
      GRANT INSERT ON twinpay.organizations,twinpay.memberships TO twinpay_runtime;
      GRANT UPDATE(eligible,auth_revision) ON twinpay.organizations TO twinpay_runtime;
      GRANT UPDATE(role,active,auth_revision,access_approved) ON twinpay.memberships TO twinpay_runtime;
    END IF; END $$""")


def downgrade():
    raise RuntimeError('Organization governance history is retained')
