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


## Completion review - 12 December 2026

Reviewed the Module 7 changes already present in the pulled main branch and completed the remaining audit coverage:

- Worker lease recovery now records SMS_OUTCOME_UNKNOWN in the same transaction as the UNKNOWN status and finalized interrupted attempt. Repeated recovery scans do not create duplicate history.
- Eligibility/recipient failures record SMS_PORTAL_ONLY; retry scheduling records SMS_RETRY_SCHEDULED; exhausted retry budgets record SMS_FAILED. No phone number, bank data, API key or provider response body is added to audit_events. Detailed sanitized error codes remain in Communication history.
- The reviewer audit screen supports Newer/Older pagination and refresh-to-latest. Requests are limited to 100 rows and offsets 0-10000. Pages are ordered by timestamp and ID; new activity can shift offset pages, so the screen explicitly explains refresh behavior.
- Private API responses include no-store, nosniff, no-referrer and DENY framing headers, including denied responses. Configure corresponding document/CSP/HTTPS protections at the frontend host; API headers alone do not secure the HTML document.
- Expanded database acceptance assertions cover pagination limits/order, explicit SYSTEM identity, interrupted-send audit deduplication and retry/portal-only outcomes.

Current verification: **82 passed, 39 PostgreSQL-dependent skipped, zero failures**. TypeScript and Vite in-memory production bundling passed. Alembic recognizes 0008_security_audit as head; the existing migration was preserved unchanged. No credentials were changed, no live SMS was sent and no hosted migration was applied during this review.

The historical 120/120 result above applies to the earlier source snapshot. It does not verify these new changes. Current database execution is blocked: TEST_DATABASE_URL is not configured and Docker is unavailable here. Run `.\scripts\verify-module5.ps1` with Docker's Linux engine available to verify the entire updated suite against a disposable PostgreSQL database. Keep the historical report; the current review result is in verification/module7-results.json.

Before running the updated API/worker against your hosted project, apply the migration from backend:

```powershell
..\.venv\Scripts\python.exe -m alembic upgrade head
```

Then sign in as a reviewer, inspect Organization audit history and its pages, and perform a mock notification test to check the matching SYSTEM event. Other roles must receive 403 from /api/v1/audit. Real AppLink receipt remains a separate Module 6 deployment check. This work completes the source implementation of Module 7, with PostgreSQL/hosted/browser verification still pending for this snapshot. No later module was started.
