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
