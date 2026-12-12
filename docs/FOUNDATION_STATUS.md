# Implementation status

Updated 4 December 2026.

## User-reported hosted Module 1 results

The team lead successfully applied the identity migrations, created seven synthetic demo identities, provisioned restricted runtime credentials and ran the worker database connection check. The team also reported that browser login, organization/role display and logout work after the local-origin fix. Private encryption/cookie initialization and certificate configuration were completed in the user's terminal. No passwords or generated authenticator credentials are reproduced here.

TOTP and membership-revocation PostgreSQL acceptance tests have not been observed passing by the agent; they remain part of the isolated test suite.

## Modules 2 and 3 implemented

Encrypted immutable payment-instruction versions, initial proposals, proposal-only change submission, canonical content fingerprints, version history/comparisons, scoped counterparty read access, explicit demo sharing grants, role/MFA/CSRF guards, locked authorization and atomic proposal/audit writes. The registry has no activation endpoint; Module 3 provides independent verification and approval. No SMS or payment execution is claimed.

Module 3 additionally implements immutable verification and approval evidence, exact-fingerprint review, distinct reviewers, current-authorization checks, rejection/replacement, atomic activation and superseding, monotonically increasing authorization revisions, immutable trusted contact snapshots and durable PENDING_INTEGRATION notification events. SMS and transaction execution are not claimed.

Migration head: 0004_reviews. New schema includes payment_instructions, instruction_versions, change_requests and instruction_access_grants, composite ownership constraints, a one-active-version unique index, immutable-history triggers and restricted runtime grants. Supabase-managed schemas are excluded from migration autogeneration.

## Observed verification

- Backend suite in the project virtual environment: 24 passed, 12 skipped.
- Twelve skipped cases require an explicit clean loopback PostgreSQL TEST_DATABASE_URL ending _test. These run real migrations and cover identity revocation, proposal authorization, database immutability, scoped sharing simultaneous proposal submissions, exact review/activation, invalidated evidence, immutable review records, rejection recovery and concurrent activation replay. No SQLite substitute was used.
- Alembic history recognizes 0003_registry as head; Python source syntax and Git whitespace checks pass.
- Frontend TypeScript typecheck passed.
- Vite production bundling with configLoader=runner and write=false passed: JavaScript, CSS and HTML outputs generated in memory. Normal build output writing is blocked by this execution environment's file permissions; no production artifact is claimed.
- Hosted Module 3 migration was not run because this environment blocks PostgreSQL network connections. The user must run alembic upgrade head from their terminal before testing the independent review/activation UI.
- Docker's daemon is unavailable here. No local PostgreSQL acceptance environment was available.

## Next verification

Follow docs/MODULE_2.md: apply the migration without resetting demo users, log in as requester, complete authenticator step-up, submit synthetic V01 and check it stays PROPOSED with no current approved version. Inspect the persisted history, fingerprint and initial comparison. Verify other roles cannot create proposals. Follow docs/MODULE_3.md to verify V01 using the verifier account, approve/activate it with the separate approver, then demonstrate a V02 replacement and a rejected proposal. Transaction revisions/dual-party attestation remain Module 4; automatic revalidation remains Module 5. Module 3 hosted and isolated PostgreSQL verification is pending.


## Module 4 update - 5 December 2026

Implemented exact decimal transaction creation, immutable invoice/amount/instruction-bound revisions, exact-revision dual-party attestations, authorization-revision checks, preserved history, scoped party access and exporter cancellation. Closure is blocked. Confirmation state is not a VALID payment result; Module 5 has not started.

Migration head: 0005_transactions. Backend suite now reports 44 passed and 22 skipped. The skipped cases require clean isolated PostgreSQL; ten are new Module 4 workflow/security/concurrency cases. TypeScript and Vite in-memory production bundling passed. Scoped transaction SQL compilation passed. Hosted migration was attempted but blocked by PostgreSQL network permissions. Docker is not running here. Actual PostgreSQL execution and browser acceptance remain pending.

See docs/MODULE_4.md for the one-command migration and distinct exporter/buyer operator walkthrough. Existing accounts and keys must be preserved. Work stops here before Module 5.


## Module 5 update - 5 December 2026

Implemented fresh exact-revision validation with VALID/PENDING_CONFIRMATION/REVALIDATION_REQUIRED/SUSPENDED/NOT_OPEN outcomes, private permission denial without a stored outcome, immutable timestamped validation receipts, synchronous activation/suspension markers and outbox events, fresh revision marker reset and owner MFA-protected suspension. The engine checks current versions directly and cannot rely on a stale display marker or notification worker. Historical VALID receipts are not continuing authorizations.

Migration head: 0006_validation. Project backend suite reports 59 passed and 30 skipped (PostgreSQL-dependent). TypeScript and Vite in-memory bundling passed. Actual hosted migration was attempted but blocked by network permissions. No isolated PostgreSQL test connection is configured. Eight new database cases remain pending along with prior acceptance cases. See docs/MODULE_5.md for setup and the V01 VALID -> V02 REVALIDATION_REQUIRED -> fresh dual confirmation VALID walkthrough.

No AppLink adapter, sending worker or delivery callbacks have been implemented. Work stops before Module 6.


## Verification gate before Module 6 - 5 December 2026

User requested Module 5 verification BEFORE starting Module 6. Reverification: 59 passed, 0 failed, 30 skipped. TypeScript and in-memory frontend bundling pass. Hosted PostgreSQL connection is still blocked, no isolated TEST_DATABASE_URL is configured, and Docker could not expose a running daemon in this execution environment. Full database verification therefore remains blocked, not passed.

Added scripts/verify-module5.ps1 and compose.verification.yaml to run all migrations/tests in a disposable loopback PostgreSQL database from the user's own terminal. The opt-in reporter refuses success if any cases are skipped or Module 5 database cases are not all observed passing. Its current counter-only report is docs/verification/module5-results.json; status is failed due to missing database coverage (0 test failures, 30 skipped).

Module 6 official API contract was researched and documented in docs/MODULE_6_PREPARATION.md, but adapter/worker/callback implementation has not started because the requested verification gate is unmet. No live SMS has been sent. Next action: start Docker Desktop's Linux engine and run the verification script, fix any real failures, then begin Module 6 using the official contract and approved private credentials.


## Module 6 source implementation - 7 December 2026

The user's latest instruction authorized starting Module 6 despite the unresolved earlier database gate. Implemented AppLink adapter, safe mock mode, durable worker, encrypted established recipient provisioning, mode snapshots, retry/ambiguous-outcome handling, optional guarded delivery receipts and scoped notification history UI. Migration head is now 0007_notifications. No private environment file was changed and no live SMS was sent. See MODULE_6.md for setup and remaining acceptance requirements. Earlier statements above describing Module 6 as unstarted are historical and superseded by this entry. Module 7 is unstarted. PostgreSQL tests and actual provider receipt remain unverified.


## Module 7 security and audit update - 9 December 2026

Module 7 implementation adds a reviewer-only, organization-scoped audit history API and UI; immutable audit records enforced by a PostgreSQL trigger; and SMS queue, worker, and delivery-result audit events. Migration head is 0008_security_audit. Existing separation-of-duties, tenant boundaries, evidence invalidation, transaction revision checks, MFA, and suspension controls are covered by the Module 7 review and acceptance tests. See MODULE_7.md for the control matrix, verification, and limitations. Earlier module entries above are historical snapshots, not current completion claims.


## Module 7 completion review - 12 December 2026

The pulled main branch already contained migration 0008_security_audit and the reviewer audit API/screen. Completed missing worker audit events for recovery/retry/portal-only/exhausted outcomes, added bounded audit pagination to the screen and privacy headers to API responses. The migration remains unchanged. Current local result: 82 passed, 39 database cases skipped, zero failures; TypeScript and in-memory frontend bundling passed. The earlier 120/120 database result belongs to the prior source snapshot. New database assertions remain unexecuted because no isolated PostgreSQL URL or Docker installation is available here. No live SMS, private configuration changes or hosted migrations were performed. See MODULE_7.md and verification/module7-results.json. Source implementation is complete; current database/browser deployment acceptance remains pending. No later module was started.


## Upgrade 1 verification completed - 12 December 2026

Real-email identity source and isolated database verification are complete. The full backend suite passed 149/149 cases with zero failures/errors/skips on a fresh loopback-only PostgreSQL 17.7 cluster, including all 51 previously skipped database cases and 12 email identity cases. Older demo test helpers now explicitly opt into compatibility access. Public pending-user isolation remains enforced. The temporary cluster was stopped and removed; hosted data and historical result files were preserved.

Two consecutive normal frontend production builds passed after switching the build command to Vite's runner config loader. Repeat output cleanup required running outside the Windows sandbox. A Strict Mode verification-link initialization bug was fixed and checked with Playwright CLI/headless Chrome and mocked APIs: zero redemption requests on load, one after explicit confirmation, fragment removed and success shown. Registration remains disabled by default pending private provider/origin setup, manual hosted migration, and authorized real-mailbox acceptance. No real email/SMS or deployment occurred. Upgrade 2 was not started. See UPGRADE_1.md and verification/upgrade1-results.json plus verification/upgrade1-frontend-results.json. Earlier skipped-test statements remain historical snapshots.


## Upgrade 2 MFA enrollment - 12 December 2026

Implemented password-authorized, email-verified, CSRF-protected TOTP setup and code confirmation for real account-only identities. Pending secrets are encrypted, bound to the initiating session and expire after 5-15 minutes. Confirmation consumes a timestep, establishes the encrypted credential, revokes older sessions and rotates cookie/CSRF without granting step-up or company permissions. Account-only step-up consumes a fresh timestep and rotates its session. Established authenticators cannot be replaced; no recovery/reset shortcuts were added. Demo authenticators and existing company authorization remain unchanged.

Additive migration head: 0010_mfa_enrollment. Full isolated PostgreSQL 17.7 suite passed **176 tests, zero failures/errors/skips**, including 23 MFA cases and legacy credential/runtime-grant migration assertions. Production frontend build and mocked headless-Chrome enrollment/retry/confirmation/step-up checks passed. Upgrade 1 historical evidence was preserved. Temporary test database, browser and server were stopped. No real messages, private configuration changes, hosted migrations or deployment occurred. Operator-hosted migration and authorized real-device acceptance remain setup steps. See UPGRADE_2.md, verification/upgrade2-results.json and verification/upgrade2-frontend-results.json. Upgrade 3 is unstarted.


## Upgrade 3 organization governance - 12 December 2026

Implemented real-user organization applications, email-bound hashed invitations, independent platform approval of new organizations/initial reviewers, scoped reviewer membership decisions and allowed role assignments, controlled owner-only platform authority provisioning, suspension/restoration, explicit status screens and append-only governance history with immutable authority snapshots. Platform authority grants no company/payment access. Public input cannot assign permissions, domain matching grants nothing, and self/cross-organization/stale/concurrent decisions are denied. User/membership/organization revision changes revoke sessions and keep old evidence invalid after restoration. The stable one-membership-per-user MVP model is preserved; organization transfers remain unavailable.

Additive migration head: 0011_organization_governance. The full isolated PostgreSQL 17.7 suite passed **205 tests with zero failures/errors/skips**, including 27 governance cases and 101 database cases overall. TypeScript, the 39-module production build and mocked headless-Chrome applicant/platform/reviewer flows passed. The final run also covers preserved demo migration evidence, narrow runtime platform grants, role/revision audit snapshots and decision races against suspension/revocation. Historical Upgrade 1/2 result files were preserved. No hosted migration, administrator provisioning, private configuration change, deployment or real message occurred. Temporary database, browser and development server were stopped. See UPGRADE_3.md and verification/upgrade3-results.json plus verification/upgrade3-frontend-results.json. Upgrade 4 is unstarted.


## Upgrade 4 reviewed representatives and buyer-originated reports - 12 December 2026

Implemented independent representative nomination/platform review, fixed established-contact and identity/revision binding, revocation/redesignation epochs, encrypted structured buyer reports and explicit owner adoption with immutable original-initiation/owner-authorization provenance. Verifier role alone is not a designation; requesters cannot select or replace recipients. Missing/stale authority blocks the new path. Existing accepted relationships and explicit sharing are required, and reports alone do not modify the registry. Leading zeros are preserved. No suspicious URLs, email HTML or attachments are fetched/rendered/parsed.

Additive head: 0012_representatives_reports. New-workflow versions carry an immutable tag and remain blocked from activation by API and database triggers until Upgrade 6. No new confirmation delivery is queued, including on rejection. Existing historical versions and the explicit legacy demo path are preserved without inventing genuine verification.

Final isolated PostgreSQL 17.7 verification: **232 passed, zero failures/errors/skips**, including 24 Upgrade 4 database cases and 125 database cases overall. TypeScript and the 41-module production build passed. Mocked headless-Chrome checks passed nomination/platform review, distinct buyer/owner actions, leading-zero handling, inert suspicious text and the absent activation button. Initial fixture errors were fixed and their counters preserved. The final runner confirmed unchanged backend source during the full test run. Temporary database/browser/server were stopped. No real messages, private configuration changes, deployment or hosted migration occurred. Operator migration, controlled contact establishment and actual designation/hosted acceptance remain setup. See UPGRADE_4.md and verification/upgrade4-results.json plus verification/upgrade4-frontend-results.json. Work stops before Upgrade 5.


## Upgrade 5 company confirmation - 12 December 2026

Implemented the designated representative's scoped inbox and current/proposed detail screen, explicit fresh-MFA/CSRF Confirm or Deny, immutable request/version/fingerprint/base/designation/identity/membership/organization/contact evidence, fixed expiry with a deferred commit check, terminal denial and race-safe decisions. GETs, alert clicks, SMS replies, provider acceptance and delivery receipts cannot create evidence. Authority changes and restoration leave old confirmation invalid. Confirmation does not approve or activate instructions; both existing Upgrade 6 gates remain intact. Existing Upgrade 4 proposals require an explicit original-requester action, with no silent backfill or request renewal.

AppLink alerts reuse the durable outbox and exact active support-confirmed established contact. Missing contacts remain portal-only; portal decisions work without SMS delivery. Additive head: 0013_company_confirmation. Private configuration, demo accounts, earlier migrations and historical evidence were preserved.

Final isolated PostgreSQL 17.7 suite: **263 passed, zero failures/errors/skips**, including 30 Upgrade 5 database cases and 155 database cases overall; backend source hash stayed unchanged during the run. TypeScript, the 42-module frontend production build and mocked headless-Chrome checks passed. Initial oversized SMS-template failure (257 passed, one failed) and its source-change flag were preserved separately; the shortened single-part alert and transport regression checks pass in the final run. Temporary database/browser/server were stopped. No real email/SMS, hosted migration or deployment occurred. Manual migration, established-contact/representative provisioning and separately authorized real-provider acceptance remain setup. See UPGRADE_5.md and verification/upgrade5-results.json plus verification/upgrade5-frontend-results.json. Work stops before Upgrade 6.


## Upgrade 6 separate approval and safe activation - 12 December 2026

Integrated exact direct confirmation with a distinct real approver, immutable approval references and activation history. Approval and activation recheck the canonical fingerprint/base, expiry, designation/contact/organization and all initiating/confirming/approving authority revisions. Parent locks and the single-active-version index preserve one active version under competing activations. Activation atomically supersedes, updates the active pointer, audits, queues scoped notifications and marks open transactions for revalidation. A deferred database check enforces the final state and expiry; injected failures roll back all effects. Explicit owner suspension blocks replacement. Old transaction attestations cannot validate a new instruction version; revised transactions require fresh dual-party attestations.

Manual callback is available only through an independent fresh-MFA platform authorization for the exact unexpired undecided request, followed by new real-verifier callback evidence and separate approval. Requesters cannot choose the path, a company denial is terminal, and SMS status/expiry creates no fallback authority. Platform revocation and callback operations serialize on the authorizer rows. Historical manual records and existing active versions remain unchanged; no confirmations/grants/activation records are backfilled. Historical pending proposals are frozen, previously unbound reviewed approvals require fresh eligible approval, and explicit demo compatibility remains restricted to demo identities.

Additive head: 0014_safe_activation. Final frozen-source isolated PostgreSQL 17.7 verification: **300 passed, zero failures/errors/skips**, including **37 Upgrade 6 cases** and **192 database cases overall**; source hash remained unchanged. TypeScript, the 43-module production build and mocked headless-Chrome approval/activation/fallback UI checks passed. Earlier staged-transition and consumed-TOTP fixture failures were fixed and their counters retained. The intermediate all-green 297-test run was correctly rejected for a source change and retained separately. Final results are in verification/upgrade6-results.json and verification/upgrade6-frontend-results.json; policy/migration/setup details are in UPGRADE_6.md.

Temporary PostgreSQL, browser and frontend server were stopped. No real email/SMS, private configuration change, hosted migration or deployment occurred. Manual migration, existing controlled organization/representative/contact setup and separately authorized real-provider acceptance remain operator setup. Work stops before Upgrade 7.


## Upgrade 7 integration review and deployment preparation - 12 December 2026

Reviewed Upgrades 1-6 and built a 29-area requirement-to-test matrix, verified against executed JUnit cases. Fixed revoked-contact live SMS eligibility, generic email-worker CLI errors/hidden SQL parameters, misleading SMS_QUEUED audit on portal-only alerts and consumed-confirmation display. Refactored credential-preserving runtime grants, added an owner-only grants-refresh command and a read-only public/demo deployment preflight. Actual restricted runtime-role API acceptance covers confirmation, separate approval, atomic activation and transaction revalidation, while immutable evidence writes remain denied. Schema head remains 0014_safe_activation; no new migration or private configuration change was needed.

Final frozen-source isolated PostgreSQL 17.7 result: **315 passed, zero failures/errors/skips**, with **203 database cases**, **11 new integration cases**, and **29/29 matrix rows** matched to passing executed tests. Source and matrix hashes are recorded. Four new operational policy cases are included. TypeScript checking and the 43-module production build passed. Initial new-fixture failures were corrected and their counters retained. Existing Starlette/httpx and Alembic deprecation warnings remain. Browser checks were not rerun; earlier mocked UI evidence remains historical. The temporary PostgreSQL cluster was stopped and removed.

Added DEPLOYMENT.md, DEMONSTRATION.md, backend/.env.public.example, a same-origin HTTPS nginx reference and UPGRADE_7.md with implemented/verified/blocked/required status and residual risks. **Not cleared for public submission:** hosted migration/runtime login, real email and SMS/callback receipt, deployed TLS/headers/session checks, backup/restore, operational security/capacity and reviewed real relationship/share administration remain external acceptance. Public relationship/share onboarding, recovery/contact replacement and suspended-instruction restoration are unsupported; the complete demonstration documents these stop conditions. No real messages, hosted migration or deployment were performed, and no exhaustive-edge-case claim is made.

Evidence: verification/upgrade7-results.json, verification/upgrade7-matrix-results.json, verification/upgrade7-frontend-results.json and the preserved initial/focused counters. The controlled operator must complete the external checklist in UPGRADE_7.md before public submission.
