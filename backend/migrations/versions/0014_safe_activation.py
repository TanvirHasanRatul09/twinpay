"""Upgrade 6. No old evidence is backfilled, relabelled or automatically approved."""
from alembic import op
revision='0014_safe_activation'
down_revision='0013_company_confirmation'
branch_labels=depends_on=None

def upgrade():
    op.execute('''CREATE TABLE twinpay.callback_grants (
      id varchar(36) PRIMARY KEY, request_id varchar(36) UNIQUE NOT NULL REFERENCES twinpay.company_confirmation_requests(id),
      authorized_by varchar(36) NOT NULL REFERENCES twinpay.users(id),user_revision integer NOT NULL,platform_revision integer NOT NULL,
      reason varchar(200) NOT NULL,created_at timestamptz NOT NULL,expires_at timestamptz NOT NULL CHECK(expires_at>created_at))''')
    op.execute('ALTER TABLE twinpay.verification_records ADD COLUMN fallback_grant_id varchar(36) REFERENCES twinpay.callback_grants(id)')
    op.execute('ALTER TABLE twinpay.approvals ADD COLUMN confirmation_id varchar(36) REFERENCES twinpay.company_confirmation_evidence(id), ADD COLUMN fallback_grant_id varchar(36) REFERENCES twinpay.callback_grants(id), ADD CONSTRAINT approval_one_path CHECK (confirmation_id IS NULL OR (fallback_grant_id IS NULL AND verification_id IS NULL))')
    op.execute('''CREATE TABLE twinpay.instruction_activations (
      id varchar(36) PRIMARY KEY,version_id varchar(36) UNIQUE NOT NULL REFERENCES twinpay.instruction_versions(id),
      approval_id varchar(36) UNIQUE NOT NULL REFERENCES twinpay.approvals(id),actor_id varchar(36) NOT NULL REFERENCES twinpay.users(id),
      step_up_at timestamptz NOT NULL,created_at timestamptz NOT NULL)''')
    op.execute('''CREATE FUNCTION twinpay.company_request_eligible(identifier varchar) RETURNS boolean LANGUAGE sql VOLATILE AS $$
      SELECT EXISTS(SELECT 1 FROM twinpay.company_confirmation_requests q
       JOIN twinpay.instruction_versions v ON v.id=q.version_id JOIN twinpay.change_requests c ON c.id=q.change_id AND c.version_id=v.id
       JOIN twinpay.payment_instructions i ON i.id=q.instruction_id AND i.id=v.instruction_id
       JOIN twinpay.workflow_origins w ON w.version_id=v.id JOIN twinpay.organizations o ON o.id=q.organization_id AND o.id=i.owner_id
       JOIN twinpay.representative_states s ON s.organization_id=o.id JOIN twinpay.representative_requests d ON d.id=s.designation_id
       JOIN twinpay.users u ON u.id=q.representative_id JOIN twinpay.memberships m ON m.id=q.membership_id
       JOIN twinpay.trusted_contacts t ON t.id=q.contact_id
       JOIN twinpay.users ru ON ru.id=v.proposed_by JOIN twinpay.memberships rm ON rm.user_id=ru.id AND rm.organization_id=o.id
       WHERE q.id=identifier AND clock_timestamp()<q.expires_at AND o.eligible AND o.auth_revision=q.organization_revision
       AND v.workflow='REVIEWED_REPRESENTATIVE' AND v.status IN ('PROPOSED','ACTIVE') AND c.status IN ('PROPOSED','VERIFIED','APPROVED','ACTIVATED')
       AND v.fingerprint=q.fingerprint AND v.base_version_id IS NOT DISTINCT FROM q.base_version_id
       AND ((i.current_version_id IS NOT DISTINCT FROM q.base_version_id AND (q.base_version_id IS NULL OR EXISTS(SELECT 1 FROM twinpay.instruction_versions b WHERE b.id=q.base_version_id AND (b.status='ACTIVE' OR (b.status='SUPERSEDED' AND EXISTS(SELECT 1 FROM twinpay.instruction_activations x WHERE x.version_id=v.id)))))) OR (i.current_version_id=v.id AND v.status='ACTIVE'))
       AND s.revision=q.representative_revision AND d.id=q.designation_id AND d.status='APPROVED'
       AND d.candidate_id=u.id AND d.membership_id=m.id AND d.organization_id=o.id AND d.contact_id=t.id
       AND d.user_revision=q.user_revision AND d.membership_revision=q.membership_revision AND d.organization_revision=q.organization_revision AND d.contact_revision=q.contact_revision
       AND w.designation_id=d.id AND w.representative_revision=s.revision AND w.organization_id=o.id AND w.owner_authorized_by=ru.id
       AND u.active AND NOT u.demo_compat AND u.email_verified_at IS NOT NULL AND u.totp_encrypted<>'' AND u.auth_revision=q.user_revision
       AND m.active AND m.access_approved AND m.organization_id=o.id AND m.user_id=u.id AND m.role<>'requester' AND m.auth_revision=q.membership_revision
       AND t.active AND t.organization_id=o.id AND t.auth_revision=q.contact_revision
       AND u.id<>w.initiator_id AND u.id<>w.owner_authorized_by
       AND ru.active AND ru.auth_revision=v.user_revision AND rm.active AND rm.role='requester' AND rm.auth_revision=v.membership_revision
       AND (ru.demo_compat OR (ru.email_verified_at IS NOT NULL AND ru.totp_encrypted<>'' AND rm.access_approved))
       AND NOT EXISTS(SELECT 1 FROM twinpay.platform_authorities p WHERE p.active AND p.user_id IN (u.id,ru.id))
       AND NOT EXISTS(SELECT 1 FROM twinpay.company_confirmation_evidence e WHERE e.request_id=q.id AND e.decision='DENY')
       AND (w.origin='OWNER' OR EXISTS(SELECT 1 FROM twinpay.buyer_reports b
         JOIN twinpay.users bu ON bu.id=b.initiator_id JOIN twinpay.memberships bm ON bm.user_id=bu.id AND bm.organization_id=b.buyer_id
         JOIN twinpay.organizations bo ON bo.id=b.buyer_id JOIN twinpay.relationships r ON r.id=b.relationship_id
         JOIN twinpay.instruction_access_grants g ON g.id=b.grant_id
         WHERE b.id=w.report_id AND b.status='ADOPTED' AND b.adopted_version_id=v.id AND b.adopted_by=ru.id AND b.initiator_id=w.initiator_id
         AND b.fingerprint=v.fingerprint AND b.owner_id=o.id AND b.instruction_id=i.id
         AND bu.active AND bu.auth_revision=b.initiator_user_revision AND bm.active AND bm.auth_revision=b.initiator_membership_revision
         AND bm.role=b.initiator_role AND bm.role IN ('operator','reviewer') AND bo.eligible AND bo.auth_revision=b.buyer_revision
         AND (bu.demo_compat OR (bu.email_verified_at IS NOT NULL AND bu.totp_encrypted<>'' AND bm.access_approved))
         AND NOT EXISTS(SELECT 1 FROM twinpay.platform_authorities p WHERE p.user_id=bu.id AND p.active)
         AND r.active AND r.exporter_id=o.id AND r.buyer_id=bo.id AND g.active AND g.relationship_id=r.id AND g.instruction_id=i.id AND g.grantee_id=bo.id))) $$''')
    op.execute('''CREATE FUNCTION twinpay.callback_grant_eligible(identifier varchar) RETURNS boolean LANGUAGE sql VOLATILE AS $$
      SELECT EXISTS(SELECT 1 FROM twinpay.callback_grants g JOIN twinpay.company_confirmation_requests q ON q.id=g.request_id
       JOIN twinpay.workflow_origins w ON w.version_id=q.version_id JOIN twinpay.users u ON u.id=g.authorized_by
       JOIN twinpay.platform_authorities p ON p.user_id=u.id
       WHERE g.id=identifier AND twinpay.company_request_eligible(q.id) AND clock_timestamp()<g.expires_at AND g.expires_at<=q.expires_at
       AND u.active AND NOT u.demo_compat AND u.email_verified_at IS NOT NULL AND u.totp_encrypted<>'' AND u.auth_revision=g.user_revision
       AND p.active AND p.auth_revision=g.platform_revision AND NOT EXISTS(SELECT 1 FROM twinpay.memberships m WHERE m.user_id=u.id AND m.active)
       AND u.id NOT IN (w.initiator_id,w.owner_authorized_by,q.representative_id)
       AND NOT EXISTS(SELECT 1 FROM twinpay.company_confirmation_evidence e WHERE e.request_id=q.id)) $$''')
    op.execute('''CREATE FUNCTION twinpay.reviewed_approval_eligible(identifier varchar) RETURNS boolean LANGUAGE sql VOLATILE AS $$
      SELECT EXISTS(SELECT 1 FROM twinpay.approvals a JOIN twinpay.change_requests c ON c.id=a.change_request_id
       JOIN twinpay.company_confirmation_requests q ON q.change_id=c.id JOIN twinpay.workflow_origins w ON w.version_id=q.version_id
       JOIN twinpay.users u ON u.id=a.approver_id JOIN twinpay.memberships m ON m.user_id=u.id AND m.organization_id=q.organization_id
       WHERE a.id=identifier AND a.decision='APPROVE' AND a.fingerprint=q.fingerprint AND twinpay.company_request_eligible(q.id)
       AND u.id NOT IN (w.initiator_id,w.owner_authorized_by,q.representative_id) AND u.active AND NOT u.demo_compat
       AND u.email_verified_at IS NOT NULL AND u.totp_encrypted<>'' AND u.auth_revision=a.user_revision
       AND m.active AND m.access_approved AND m.role='approver' AND m.auth_revision=a.membership_revision
       AND NOT EXISTS(SELECT 1 FROM twinpay.platform_authorities p WHERE p.user_id=u.id AND p.active)
       AND ((a.confirmation_id IS NOT NULL AND a.verification_id IS NULL AND a.fallback_grant_id IS NULL AND EXISTS(
         SELECT 1 FROM twinpay.company_confirmation_evidence e WHERE e.id=a.confirmation_id AND e.request_id=q.id AND e.version_id=q.version_id
         AND e.change_id=c.id AND e.fingerprint=q.fingerprint AND e.base_version_id IS NOT DISTINCT FROM q.base_version_id AND e.decision='CONFIRM'
         AND e.designation_id=q.designation_id AND e.representative_revision=q.representative_revision AND e.actor_id=q.representative_id
         AND e.user_revision=q.user_revision AND e.membership_id=q.membership_id AND e.membership_revision=q.membership_revision
         AND e.organization_revision=q.organization_revision AND e.contact_id=q.contact_id AND e.contact_revision=q.contact_revision AND clock_timestamp()<e.expires_at))
       OR (a.confirmation_id IS NULL AND twinpay.callback_grant_eligible(a.fallback_grant_id) AND EXISTS(
         SELECT 1 FROM twinpay.verification_records e JOIN twinpay.callback_grants g ON g.id=e.fallback_grant_id
         JOIN twinpay.users vu ON vu.id=e.verifier_id JOIN twinpay.memberships vm ON vm.user_id=vu.id AND vm.organization_id=q.organization_id
         WHERE e.id=a.verification_id AND e.change_request_id=c.id AND e.fallback_grant_id=a.fallback_grant_id AND g.request_id=q.id
         AND e.method='ESTABLISHED_CONTACT_CALLBACK' AND e.outcome='PASS' AND e.fingerprint=q.fingerprint AND e.created_at>=g.created_at
         AND e.verifier_id NOT IN (w.initiator_id,w.owner_authorized_by,q.representative_id,u.id,g.authorized_by) AND u.id<>g.authorized_by
         AND vu.active AND NOT vu.demo_compat AND vu.email_verified_at IS NOT NULL AND vu.totp_encrypted<>'' AND vu.auth_revision=e.user_revision
         AND vm.active AND vm.access_approved AND vm.role='verifier' AND vm.auth_revision=e.membership_revision
         AND NOT EXISTS(SELECT 1 FROM twinpay.platform_authorities p WHERE p.user_id=vu.id AND p.active))))) $$''')
    op.execute('''CREATE FUNCTION twinpay.guard_callback_grant() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Callback authorizations are immutable'; END IF;
      IF NOT twinpay.callback_grant_eligible(NEW.id) THEN RAISE EXCEPTION 'Controlled current callback authority required'; END IF;
      RETURN NEW;END $$''')
    # AFTER insert lets the eligibility function see the immutable grant.
    op.execute('CREATE TRIGGER guard_callback_grant AFTER INSERT OR UPDATE OR DELETE ON twinpay.callback_grants FOR EACH ROW EXECUTE FUNCTION twinpay.guard_callback_grant()')
    op.execute('''CREATE FUNCTION twinpay.guard_new_approval() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE workflow text; BEGIN
      SELECT v.workflow INTO workflow FROM twinpay.change_requests c JOIN twinpay.instruction_versions v ON v.id=c.version_id WHERE c.id=NEW.change_request_id;
      IF NEW.decision='APPROVE' AND workflow='REVIEWED_REPRESENTATIVE' AND NOT twinpay.reviewed_approval_eligible(NEW.id) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Exact eligible current approval evidence required'; END IF;
      IF workflow<>'REVIEWED_REPRESENTATIVE' AND (NEW.confirmation_id IS NOT NULL OR NEW.fallback_grant_id IS NOT NULL) THEN RAISE EXCEPTION 'Legacy reviews cannot become direct confirmations'; END IF;
      RETURN NEW;END $$''')
    op.execute('CREATE TRIGGER guard_new_approval AFTER INSERT ON twinpay.approvals FOR EACH ROW EXECUTE FUNCTION twinpay.guard_new_approval()')
    op.execute('CREATE CONSTRAINT TRIGGER approval_expiry_at_commit AFTER INSERT ON twinpay.approvals DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION twinpay.guard_new_approval()')
    op.execute('''CREATE FUNCTION twinpay.guard_instruction_activation() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF TG_OP<>'INSERT' THEN RAISE EXCEPTION 'Activation history is immutable'; END IF;
      IF NOT twinpay.reviewed_approval_eligible(NEW.approval_id) OR NEW.step_up_at>clock_timestamp() OR NEW.step_up_at<clock_timestamp()-interval '300 seconds'
      OR NOT EXISTS(SELECT 1 FROM twinpay.approvals a JOIN twinpay.change_requests c ON c.id=a.change_request_id
        JOIN twinpay.instruction_versions v ON v.id=c.version_id JOIN twinpay.payment_instructions i ON i.id=v.instruction_id
        WHERE a.id=NEW.approval_id AND a.approver_id=NEW.actor_id AND c.approval_id=a.id AND c.status='APPROVED' AND v.id=NEW.version_id AND v.status='PROPOSED'
        AND i.current_version_id IS NOT DISTINCT FROM v.base_version_id AND (v.base_version_id IS NULL OR EXISTS(SELECT 1 FROM twinpay.instruction_versions b WHERE b.id=v.base_version_id AND b.status='ACTIVE')))
      THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Exact safe activation authority required'; END IF;
      NEW.created_at=clock_timestamp();RETURN NEW;END $$''')
    op.execute('CREATE TRIGGER guard_instruction_activation BEFORE INSERT OR UPDATE OR DELETE ON twinpay.instruction_activations FOR EACH ROW EXECUTE FUNCTION twinpay.guard_instruction_activation()')
    op.execute('''CREATE OR REPLACE FUNCTION twinpay.block_reviewed_activation() RETURNS trigger LANGUAGE plpgsql AS $$ DECLARE target varchar; workflow text; BEGIN
      IF TG_TABLE_NAME='instruction_versions' THEN
        IF NEW.status<>'ACTIVE' OR (TG_OP='UPDATE' AND OLD.status='ACTIVE') THEN RETURN NEW; END IF;target=NEW.id;workflow=NEW.workflow;
      ELSIF TG_TABLE_NAME='payment_instructions' THEN
        IF NEW.current_version_id IS NULL OR (TG_OP='UPDATE' AND NEW.current_version_id IS NOT DISTINCT FROM OLD.current_version_id) THEN RETURN NEW; END IF;target=NEW.current_version_id;
      ELSE
        IF NEW.status<>'ACTIVATED' OR (TG_OP='UPDATE' AND OLD.status='ACTIVATED') THEN RETURN NEW; END IF;target=NEW.version_id;
      END IF;
      SELECT v.workflow INTO workflow FROM twinpay.instruction_versions v WHERE v.id=target;
      IF workflow='LEGACY_EXISTING' THEN RAISE EXCEPTION 'Historical pending proposals are frozen'; END IF;
      IF workflow='REVIEWED_REPRESENTATIVE' AND NOT EXISTS(SELECT 1 FROM twinpay.instruction_activations x WHERE x.version_id=target AND twinpay.reviewed_approval_eligible(x.approval_id))
      THEN RAISE EXCEPTION 'Eligible exact activation record required'; END IF;RETURN NEW;END $$''')
    op.execute('''CREATE FUNCTION twinpay.check_activation_commit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
      IF NOT twinpay.reviewed_approval_eligible(NEW.approval_id) OR NOT EXISTS(
        SELECT 1 FROM twinpay.instruction_versions v JOIN twinpay.payment_instructions i ON i.id=v.instruction_id
        JOIN twinpay.change_requests c ON c.version_id=v.id WHERE v.id=NEW.version_id AND v.status='ACTIVE' AND i.current_version_id=v.id AND c.status='ACTIVATED'
        AND c.approval_id=NEW.approval_id AND EXISTS(SELECT 1 FROM twinpay.audit_events e WHERE e.event='INSTRUCTION_ACTIVATED' AND e.object_ref=v.id AND e.actor_id=NEW.actor_id)
        AND EXISTS(SELECT 1 FROM twinpay.notification_outbox n WHERE n.event_type='INSTRUCTION_ACTIVATED' AND n.object_ref=c.id AND n.organization_id=i.owner_id)
        AND NOT EXISTS(SELECT 1 FROM twinpay.transactions tx JOIN twinpay.transaction_revisions r ON r.id=tx.current_revision_id
          WHERE tx.instruction_id=i.id AND tx.status='OPEN' AND r.instruction_version_id<>v.id
          AND (NOT tx.revalidation_required OR tx.required_instruction_version_id IS DISTINCT FROM v.id)))
      THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='Activation expired or atomic effects missing'; END IF;RETURN NEW;END $$''')
    op.execute('CREATE CONSTRAINT TRIGGER activation_commit AFTER INSERT ON twinpay.instruction_activations DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION twinpay.check_activation_commit()')
    for table in ('callback_grants','instruction_activations'):
        op.execute('REVOKE ALL ON twinpay.'+table+' FROM PUBLIC')
        op.execute("DO $$ DECLARE r text; BEGIN FOREACH r IN ARRAY ARRAY['anon','authenticated'] LOOP IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname=r) THEN EXECUTE format('REVOKE ALL ON twinpay."+table+" FROM %I',r); END IF; END LOOP; END $$")
        op.execute("DO $$ BEGIN IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN GRANT SELECT,INSERT ON twinpay."+table+" TO twinpay_runtime; END IF; END $$")
    for function,args in [('company_request_eligible','varchar'),('callback_grant_eligible','varchar'),('reviewed_approval_eligible','varchar'),('guard_callback_grant',''),('guard_new_approval',''),('guard_instruction_activation',''),('check_activation_commit','')]:
        op.execute('REVOKE ALL ON FUNCTION twinpay.'+function+'('+args+') FROM PUBLIC')
        # Invoker trigger functions use these read-only eligibility functions.
        op.execute("DO $$ BEGIN IF EXISTS(SELECT 1 FROM pg_roles WHERE rolname='twinpay_runtime') THEN GRANT EXECUTE ON FUNCTION twinpay."+function+'('+args+") TO twinpay_runtime; END IF; END $$")

def downgrade():raise RuntimeError('Approval, callback and activation history are retained')
