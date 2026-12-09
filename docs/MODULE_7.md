# Module 7: Essential security and audit

Module 7 consolidates the competition plan's security controls across Modules 1–6. It does not add payment execution, advanced account recovery, self-service role administration, a CLOSED transition, or suspended-instruction replacement.

## Implemented controls

- Requester, verifier, and approver are distinct active identities. Exact fingerprint, base-version, current-role, and authorization-revision checks are repeated before approval and activation. Revoked evidence cannot become valid again after restoration.
- Organization and object scope are enforced by the backend for instructions, reviews, transactions, validation, notifications, and the audit API. Sensitive mutations require Origin, CSRF, current role, and fresh TOTP step-up.
- Instruction versions, review evidence, transaction revisions, attestations, validation records, and notification delivery evidence are protected by database constraints and immutability triggers. Critical activation/revision/attestation/validation paths use locks and expected state checks.
- Current validation rejects stale, suspended, non-open, and no-longer-authorized contexts. The notification worker cannot decide or override a payment validation outcome.
- `GET /api/v1/audit` gives reviewers a paginated, organization-scoped application-action history. The portal shows actor, action, object reference, and timestamp; it does not return bank payloads, passwords, or authenticator secrets. The new migration makes `audit_events` append-only even for direct owner SQL updates/deletes, and grants the runtime role only SELECT/INSERT.
- Automated notification lifecycle events use an explicit `SYSTEM` actor. Queueing records `SMS_QUEUED`; mock processing records `SMS_SIMULATED`; live provider acceptance records `SMS_API_ACCEPTED`, **not** delivery; failed or uncertain attempts record distinct events. Confirmed delivery callbacks record `SMS_DELIVERED` or `SMS_DELIVERY_FAILED`. The detailed outbox, attempts, and callback ledgers remain the authoritative provider evidence.

## Migration and acceptance

Migration `0008_security_audit` follows `0007_notifications`. Apply it with the existing Alembic command only after configuring private migration credentials. The API readiness check requires the new head. Existing audit history is preserved; the migration does not backfill SMS events or invent past provider outcomes.

The local acceptance checks cover reviewer-only access, organization isolation, pagination, append-only database protection, separation of duties, role-revocation evidence invalidation, current-version validation, suspension, concurrent activation/revision/attestation, and notification evidence. On 9 December 2026, the disposable PostgreSQL suite passed **120/120 tests, with 0 failures and 0 skips** (run `twinpay-verify-d7bb92a5dbef`; see `verification/module5-results.json`, whose legacy filename/scope reflect the runner). The focused security tests passed 14/14, the frontend production build passed, and Alembic reports `0008_security_audit` as head. Hosted migration and browser acceptance remain separate gates; do not label them complete from local tests.

The plan's interactive suspicious-change report is conditional on provider support. It is not implemented and must not be presented as a working feature. The separate `/dashboard` summary proposed in the plan is also not implemented; the portal currently shows scoped instruction, transaction, notification, and audit sections. Neither gap is a claim of bank settlement or live SMS delivery.
