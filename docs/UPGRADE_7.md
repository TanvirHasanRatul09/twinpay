# Upgrade 7 integration review and readiness report

**Decision: local integration candidate; not cleared for public submission.** Local verification does not establish real mailbox/handset delivery, hosted deployment safety or every possible edge case. No deployment, hosted migration or real message was performed. Current schema head remains **0014_safe_activation**; Upgrade 7 adds no migration and preserves earlier migrations, private configuration, demo identities and historical evidence.

## Implemented

Upgrades 1–6 provide real-email registration/verification, pending-account isolation, MFA enrollment/step-up, independently reviewed organizations and roles, reviewed fixed-contact representatives, buyer reports/owner adoption, exact direct company decisions, separately bound approval, controlled callback fallback, atomic activation and synchronous transaction revalidation. Security is enforced by backend checks, shared locks, uniqueness/foreign-key constraints and immutable/deferred database guards; SMS/provider acceptance is not company confirmation.

The integration review traced [29 requirement areas to named tests](REQUIREMENTS_MATRIX.md), including limits and external acceptance boundaries. It found and fixed these concrete gaps:

- Generic live alerts could still use a revoked established contact. The worker now checks the contact's active state as well as recipient activity/support and scope; tests cover revoked, unsupported and missing recipients without invoking the adapter.
- Email-worker startup/database failures could escape as an uncaught traceback. Its CLI now returns a generic failure; database engines also hide bound SQL parameters. Tests check that synthetic secrets and tracebacks are not printed.
- A portal-only company alert could misleadingly append SMS_QUEUED. That event is now recorded only for an actually queued transport row.
- Consumed direct confirmation could appear merely stale after successful activation. It is now shown as USED with valid=false; closed fallback requests are CLOSED, never direct confirmations or reusable authority.
- Runtime grants were embedded in credential provisioning, making credential-preserving review/testing awkward. They are now reusable without file writes, with an explicit owner-only runtime-grants command. An acceptance case uses the real grant set and SET LOCAL ROLE across API transaction boundaries to confirm/approve/activate/revalidate while evidence deletion is denied.

Added read-only configuration/runtime preflight, public environment placeholders, a same-origin HTTPS proxy reference, deployment/migration/worker instructions and a complete role-by-role demonstration with stop conditions. No public permission shortcut, recovery bypass, contact replacement or relationship-onboarding API was introduced.

## Verified locally

Final isolated PostgreSQL 17.7 acceptance: **315 passed, zero failures/errors/skips**, including **203 database cases** and **11 Upgrade 7 integration cases**. All **29 requirement rows** matched passing executed tests, including their collected parameter cases. Backend source stayed unchanged during the run; the temporary database was stopped and removed. No required local acceptance check remains failed, skipped or blocked. These results are representative integration coverage, not every possible edge case. Final counters/source hashes are recorded in [backend results](verification/upgrade7-results.json), [matrix results](verification/upgrade7-matrix-results.json) and [frontend results](verification/upgrade7-frontend-results.json). The runner rejects missing, failed or skipped referenced tests and detects backend source changes during the run. Matrix coverage is selected requirement/edge-case coverage, not an exhaustive proof.

The initial focused transport fixtures had five failures/five passes: one attempted to mutate immutable recipient support and others bypassed fixture settings through an imported function reference. Those fixtures were corrected without relaxing the application/database guards; all ten focused integration cases then passed. Their initial/focused counters are retained separately. The full run also includes the added portal-only audit assertion. Four new operational policy cases passed without network access. Existing Starlette/httpx and Alembic deprecation warnings remain.

### TypeScript check

`npm run typecheck` passed (`tsc --noEmit`).

### Frontend production build

`npm run build` passed (43 modules). Generated dist cleanup required running outside the Windows sandbox. No browser smoke test was rerun for Upgrade 7; earlier mocked browser evidence is historical, and deployed HTTPS/CSP/cookie acceptance remains unperformed.

## Blocked or intentionally unperformed

| Area | Current status | Required evidence |
|---|---|---|
| Hosted migration / actual runtime login | Not performed by instruction | Reviewed backup and migration through 0014; actual runtime/pooler/CA/permissions/preflight acceptance |
| Real SMTP/mailbox delivery | Not performed; fake/suppressed transport is not delivery proof | Authorized sender/TLS/receipt/spam/link-scanner and explicit-token-redemption checks |
| Real AppLink / supported handset / callbacks | Not performed; fake API_ACCEPTED/DELIVERED is not receipt proof | Authorized supported recipient, provider contract/allowlist, handset receipt, correlation, peer authentication and duplicate/out-of-order checks |
| Public HTTPS/proxy deployment | Not performed | DNS/certificate/CSP/forwarding/Origin/CSRF/secure-cookie/revocation checks in the deployed browser; nginx reference remains unexecuted |
| Backup/restore and key custody | Not performed | Successful isolated restore with the matching preserved encryption key and operational owner access controls |
| Real accepted relationships and instruction sharing | Administrative prerequisite, no public management workflow | Independently recorded bilateral acceptance and exact share authorization; reviewed administration procedure before public counterparties |
| Production capacity / external security | Not assessed | Deployment-specific load/abuse/monitoring/reconciliation review and independent security assessment |

These external items are not counted as passed automated checks and are separate from pytest's skipped count. The agent was explicitly prohibited from real sends, hosted migration and deployment; this report does not request or imply permission to perform them.

## Residual risks and unsupported features

- Password login establishes a session; sensitive actions require fresh server-side TOTP step-up. This is not a mandatory two-stage MFA login challenge. MFA/password recovery, established authenticator replacement/disable, verified-email change and recovery shortcuts are unsupported. Do not work around lost access by direct public role or verification edits.
- Established contact replacement/restoration, suspended-instruction restoration, arbitrary organization transfer and multiple active organizational roles are unsupported. Missing/revoked contact or designation and explicit owner suspension block forward progress. Public relationship/share onboarding is also absent; the demo script stops that branch unless controlled prerequisites exist.
- Manual callback truth depends on independent authorized humans and the established contact process. A case reference is not automatically validated offline evidence. Grants are exact, expiring and reviewed; denial cannot be overridden and SMS failure/expiry never authorizes fallback.
- Email may duplicate after a crash following provider acceptance. SMS ambiguous/interrupted sends remain UNKNOWN for controlled reconciliation, not automatic resend; already in-flight alerts cannot be recalled after revocation. Exactly-once external delivery is not claimed.
- Database-owner administrators and private encryption-key custody remain trusted. Append-only application/database guards are not independent external WORM storage. Preserve both data and matching key backups; key rotation/forensic retention need a controlled future process.
- Fixed-window limits and sampled concurrency schedules are not a complete distributed abuse, timing, denial-of-service or scheduler proof. Provider outages, real proxy topology, clock synchronization, privacy of infrastructure logs, operational recovery and load remain deployment responsibilities.
- Validation receipts are point-in-time checks. The platform does not prove bank ownership, execute/block/reverse a transfer or confirm settlement.

## Still required before public submission

Follow [DEPLOYMENT.md](DEPLOYMENT.md) and the [multi-role demonstration](DEMONSTRATION.md): review/apply hosted migration manually with backup; verify a least-privilege actual runtime login and read-only public preflight; establish real approved identities/organizations/roles/representatives/contacts and the relationship/share administrative prerequisites; obtain separate authorization and sanitized evidence for real email/SMS/callback acceptance; validate HTTPS/proxy/browser/session controls and a backup restore; exercise the complete staging demonstration; review monitoring, queue reconciliation, capacity and residual risk with responsible operators.

A clearly labelled synthetic demonstration may use the isolated acceptance suite or preserved explicit legacy demos, but must not be presented as genuine mailbox/company/handset acceptance. Work on Upgrade 7 ends with this report and preparation artifacts; no public deployment or stronger readiness claim is made.
