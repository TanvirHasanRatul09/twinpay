# Upgrade 3: organization applications and controlled authority

Upgrade 3 connects verified, MFA-enrolled real accounts to company access through independent decisions. It adds applications, private invitations, scoped membership approval/role assignment, platform review, suspension/restoration and immutable authority history. It does not add bank verification, payment execution, organization transfers or Upgrade 4 workflows. Existing demo identities, authenticators, private settings, applied migrations and historical verification files are preserved.

## Decisions and access

A real applicant must have a verified mailbox, a confirmed authenticator and a fresh server-verified TOTP step-up. POST `/api/v1/account/applications/create-organization` accepts bounded name, exporter/buyer kind and justification only. It requests an initial reviewer role without granting it. No organization is created until a different, independently provisioned platform administrator approves. Platform approval creates the organization and grants only its initial reviewer membership. The platform API cannot select an approver or other payment role. Approval is an application/authority decision, not proof of legal identity, bank ownership or settlement.

Existing-organization membership requires an email-bound invitation from an active authorized reviewer, followed by a separate approval with that reviewer's fresh MFA. POST `/account/applications/join` accepts the invitation, a requested role and justification. Submitting it consumes the invitation but grants no access. The authorized reviewer chooses the actual allowed role; the requested role cannot grant permissions. Exporter roles are requester, verifier, approver, operator and reviewer; buyer roles are operator and reviewer. An existing reviewer may appoint another eligible reviewer, but cannot change their own role or approve themselves. The initial reviewer of a new organization always needs independent platform review.

GET `/account/applications` shows only the caller's application history. Rejection is final, retains a reason, creates no membership and allows a new application. One pending application per user is enforced by a partial unique database index. Approved/rejected applications cannot be changed or deleted, including through owner SQL. Duplicate and concurrent decisions return a conflict. Current applicant eligibility and authority are rechecked before assignment.

Real company access now requires a current active approved membership, active organization, verified email, enrolled MFA, matching session authorization revisions and no active platform authority. An accidental membership with the default access_approved=false does not grant access. Approvals increment user/membership revisions and revoke all applicant sessions; users must sign in again. A real company user's later step-up preserves the approved membership revision while rotating the cookie and CSRF token. Sensitive payment actions retain their existing role, independent-review and fresh-MFA requirements.

The MVP retains the existing one-membership-record-per-user database constraint and immutable membership identity. Each user has at most one organizational role, including when revoked. Revoked users can request restoration in the same organization using a fresh invitation, or an authorized reviewer can restore their role. Moving a membership to a different organization or creating another organization after an existing membership is outside this upgrade; APIs return an explicit conflict rather than rewriting historical membership identity. No active role can be assigned concurrently in another organization.

## Invitations without a public directory

POST `/governance/invitations` requires an authorized organization reviewer, Origin/CSRF and fresh MFA. It accepts a normalized real recipient email and lifetime of 1-72 hours (default 24). A cryptographically random 32-byte reference is returned only by this deliberate issuance response. The database stores its SHA-256 hash, recipient email, issuer authorization revisions, expiry, use and revocation state. No plaintext invitation is stored in queues, audits or ordinary list APIs. Share it privately with its intended recipient; this implementation sends no invitation email/SMS automatically and has no public token-retrieval endpoint.

Only the exact verified recipient email may submit the invitation. Email domain matching, an organization name, a guessed UUID or the invitation alone never grants access. Expired, revoked, used, unknown, suspended-organization and no-longer-authorized-issuer references are rejected generically. Issuer role changes or suspension/restoration invalidate old references through captured revisions. GET requests never consume invitations. The reviewer can list their own organization's invitation metadata and revoke an unused reference with fresh MFA. Ordinary users have no organization directory. Platform organization listings are private and require separately provisioned platform authority.

## Controlled platform administration

Platform authority is a separate private table, not a membership role or a flag accepted from public input. Runtime credentials can SELECT it but cannot INSERT/UPDATE/DELETE it. No public authority-provisioning API exists. An operator with privately configured migration-owner credentials must independently verify who should administer the platform and explicitly run, from backend:

```powershell
python -m app.platform_admin grant --email administrator@example.com --reason "Approved operator reference"
python -m app.platform_admin revoke --email administrator@example.com --reason "Operator access removed"
```

These are manual owner-authorized commands, not startup hooks. This task did not run them against hosted data. Granting requires an existing active, genuinely verified, MFA-enrolled real account without an active company membership. No demo account is silently promoted. Changes increment user/authority revisions, revoke sessions and append an administrative event with the operator's reason/reference. Sign in again after provisioning, then verify a fresh authenticator code before any platform decision. Owner commands log no credentials, passwords or MFA material. Restrict owner credentials and record the real operator's identity/reference through your administrative process; a NULL actor_id in this history denotes the controlled owner command, not a fabricated authenticated human actor.

Platform administrators can review new-organization applications and suspend/restore organizations. They cannot access company payment APIs by virtue of platform authority and cannot approve their own organization application. Platform administration and active company membership are mutually exclusive in the supported flows; the business authorization guard also denies platform identities if an accidental membership exists.

## Role changes, suspension and evidence

POST `/governance/memberships/{id}/assign` requires the organization's active reviewer, fresh MFA, a bounded reason and the expected current membership revision. It supports allowed role assignment, revocation and restoration only in that organization. Self-edits, cross-organization targets, unsupported roles, ineligible/platform users, unchanged assignments and stale revisions are rejected. The older membership-revoke endpoint retains its behavior and now also records scoped governance history and increments the user's revision.

POST `/platform/organizations/{id}/status` requires independent platform authority, fresh MFA, an expected organization revision and reason. Suspension explicitly makes the organization ineligible. Both suspension and restoration increment organization and every member/user authorization revision, remove sessions and record evidence invalidation. Restoration preserves each member's active/revoked state and never revives old review, approval or attestation evidence. Old invitations also stay invalid. Existing simulated organization review labels are preserved; restoring a demo organization does not invent genuine platform or bank verification.

Company mutations, reviewer decisions, role changes and status changes share organization advisory locks followed by sorted user/membership locks. Mutations reload sessions and current authority after persistent rate-limit commits. Tests cover conflicting assignments and decisions racing reviewer revocation or suspension. Authenticated governance writes have durable per-user/IP limits, bounded inputs, explicit field whitelists, trusted Origin/CSRF, secure cookies and no-store responses.

## Screens and audit history

Verified real accounts with MFA see organization applications on the account screen. Approved reviewers see membership requests, allowed role choices, private invitation issuance/revocation and role controls; self-edit controls are disabled and the backend repeats all checks. Separately provisioned platform accounts see new-organization decisions, a fixed initial reviewer role and explicit suspend/restore actions. Rejected, revoked and suspended states are displayed explicitly. Failed or expired MFA never changes an authorization decision.

Applicant history is scoped to that user; organization governance history is scoped to its reviewer; platform history requires platform authority. Events include actor/reference, reason, timestamp and immutable role/active/revision snapshots where authority changes. The UI describes role transitions and current authority; it does not expose MFA/password/session material. Existing business audit history remains available separately. Governance events are append-only even to owner UPDATE/DELETE, and runtime grants permit only SELECT/INSERT. Applications retain immutable request content and single-use decisions. Public inputs cannot assign audit actors or snapshots.

## Migration, setup and verification

New additive migration head: `0011_organization_governance`, after `0010_mfa_enrollment`. It creates the private governance tables, the pending-application index and immutable-history triggers; adds organization revisions and explicit membership approval; and extends narrow runtime grants. Existing demo memberships are grandfathered without changing their roles or revision evidence. Existing real accidental memberships remain unapproved. The membership trigger now also increments revisions when approval state changes. Earlier applied migrations were not rewritten.

Before enabling hosted workflows, the operator must review/apply this migration manually using the existing Alembic process and verify readiness, runtime grants, trusted HTTPS origin, private keys and existing email/MFA setup. Do not reseed, reset authenticators or regenerate encryption keys. New runtime provisioning grants the new scoped table/column permissions but expressly denies platform-authority writes. Existing runtime roles receive these extensions from the migration. No new private provider configuration is required for invitations because sharing is manual.

Observed on 12 December 2026: **205 passed, 0 failed, 0 errors, 0 skipped**, using isolated PostgreSQL 17.7. All 101 PostgreSQL cases ran, including 27 Upgrade 3 database cases. Coverage includes independent platform review, exact-recipient invitations and their lifecycle, role restrictions, self/cross-organization denial, rejected applications, single-use decisions, conflicting applications/assignments, suspension/restoration, session invalidation, authority-change races, immutable audit snapshots, persisted payment evidence invalidation, migration preservation and restricted runtime platform grants. The 104 warnings are existing Starlette/httpx and Alembic path_separator deprecations. The cluster was stopped and removed. Initial verification counters are preserved separately from the final report.

TypeScript and the final production build passed (39 modules). The three scoped mocked browser flows passed as described below. No required local checks remain failed, skipped or blocked; hosted migration, administrator provisioning and actual hosted acceptance were intentionally not performed.

Local verification is recorded in `verification/upgrade3-results.json` and `verification/upgrade3-frontend-results.json`. Reproduce the full backend suite against an isolated local PostgreSQL cluster with:

```powershell
.venv/Scripts/python.exe scripts/verify-upgrade3.py --postgres-bin <directory-containing-initdb-pg_ctl-postgres>
```

The runner uses fresh random loopback credentials/port, real migrations, disabled/mocked providers, zero-skip enforcement, counter/source-hash reports and temporary-cluster cleanup. Portable PostgreSQL 17.7 was reused from ignored verification tooling, without a system service or hosted database. On Windows, pg_ctl startup and Vite's generated dist cleanup require running outside the restricted Codex sandbox.

Browser checks use Playwright CLI/headless Chrome with all APIs mocked: applicant submission stays pending without access; platform approval fixes the initial reviewer role and exposes explicit suspension/restoration; organization review can choose an allowed role independently of the request; self-edit controls are disabled; private invitations and scoped authority history are shown. These are UI behavior checks, not proof of hosted provider delivery or real-world company identity. A test-only transaction-options mock was corrected to match the existing API contract during this check.

Hosted migration, actual platform-administrator provisioning and authorized hosted end-to-end acceptance remain operator setup. No real email/SMS, deployment, hosted migration, private configuration change or Upgrade 4 work occurred.
