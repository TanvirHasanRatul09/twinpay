# Module 5: fresh validation, automatic revalidation and instruction suspension

Implemented 5 December 2026. Work stops before Module 6. No provider adapter or SMS sending has been added.

## Implemented behavior

- POST /api/v1/transactions/{id}/validate performs a NEW current-state check. The client binds the request to the exact reviewed revision ID and fingerprint. A changed revision is rejected with HTTP 409; stale results are never replayed as a current check.
- Every check verifies the signed-in identity, current authorization revisions, eligible organizations, the accepted active relationship, explicit instruction sharing, payee ownership, currency/content integrity, current instruction status/version and both organizations' exact current authorized attestations.
- Validation locks both organization scopes in stable order, then refreshes caller authorization and locks the registry/transaction. Concurrent instruction activation or role revocation cannot produce a VALID result binding an earlier version to a newly active one.
- Unauthorized, unrelated, ineligible or no-longer-shared contexts receive non-disclosing HTTP 403 responses, with no private outcome and no ValidationRecord. An expired/revoked caller session is rejected by session authentication. Permission failure is not a persisted ACCESS_DENIED validation state.
- V02 activation synchronously marks affected OPEN transactions bound to older versions and writes audit/outbox events in the same PostgreSQL transaction as activation. Cancelled transactions are not marked. The notification worker does not determine validation correctness.
- A fresh check directly compares current instruction versions. Clearing or delaying a display marker cannot make old V01 confirmations pass against V02. An exporter must create a current-version revision and obtain both fresh confirmations. That revision clears the marker, while historical attestations remain intact.
- Owner approvers/reviewers with fresh MFA may suspend the exact current ACTIVE instruction. Suspension marks OPEN transactions and makes fresh checks fail. Requesters and counterparties cannot suspend another organization's instruction. Reinstatement and suspended-instruction replacement remain unavailable.
- Validation and suspension snapshots are append-only and protected by database triggers. A validation snapshot records who checked, when, the exact revision/fingerprint, bound/current version IDs, confirmation flags and reason codes. No full account details are placed in the audit/outbox or validation record.
- VALID describes the checked instant only. It does not verify bank ownership, execute a transfer, prove settlement or guarantee a later bank payment. The frontend presents previous checks as historical snapshots and requires an explicit action for a new current check.

## Outcomes

| Outcome | Meaning |
| --- | --- |
| VALID | All current access, integrity, version and dual-confirmation checks passed |
| PENDING_CONFIRMATION | One or both exact current confirmations are missing or their actor authorization changed |
| REVALIDATION_REQUIRED | The transaction revision binds an older instruction version |
| SUSPENDED | Current instruction is suspended or otherwise unavailable |
| NOT_OPEN | The transaction is cancelled or otherwise not open |

Authorization denial is HTTP 403 with no private outcome. Integrity/configuration failures return an error rather than a fabricated validation result. Non-open and suspended states fail closed; suspended state takes precedence over a simultaneous stale-version condition.

## Apply migration

From D:\applink\twinpay\backend:

```powershell
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m alembic current
```

Expected migration head: 0006_validation. This is the numbered migration for MODULE 5; it is not Module 6 integration work. It adds validation/suspension history, synchronous revalidation markers/indexes and runtime grants, preserves previous identities/evidence/keys, and backfills derived markers for already-stale OPEN transactions. Migration backfill does not invent past notifications or past user actions.

Do not reseed or regenerate keys. Restart servers if changes have not reloaded. Open http://localhost:5173.

## Browser walkthrough

Prerequisites: an ACTIVE V01 instruction, an accepted buyer relationship, an explicit instruction grant and an OPEN transaction from Module 4. Use only synthetic bank/transaction data.

1. Open a current transaction revision and choose Run fresh validation. With zero or one confirmation, expect PENDING_CONFIRMATION.
2. Confirm the exact revision separately as operator@bengal.demo and operator@global.demo. Run a new validation and expect VALID with a checked timestamp, exact revision fingerprint and current instruction version ID.
3. As requester@bengal.demo, propose changed synthetic bank details. Independently review as verifier@bengal.demo and approve/activate V02 as approver@bengal.demo, using each account's own TOTP step-up.
4. Refresh the transaction. Expect a revalidation marker. Run fresh validation on the old V01-bound revision: REVALIDATION_REQUIRED. This must work with no notification worker running. Both old confirmations remain historical evidence and do not validate V02.
5. As the exporter operator, create a new revision binding V02. Expect the marker to clear and validation to show PENDING_CONFIRMATION. Confirm the new revision from both organizations, then run a fresh check: VALID.
6. Open Previous checks. Earlier VALID/REVALIDATION_REQUIRED records remain clearly labeled historical; none is a continuing authorization or a cached result for the current state.
7. Cancel a separate synthetic transaction. A fresh validation returns NOT_OPEN, and its evidence history remains preserved.
8. Optional suspension test: use a SEPARATE synthetic instruction/currency (for example EUR) if the primary USD flow is needed for later demos. As the owner approver/reviewer, verify MFA and choose Suspend current instruction with a reason. Any corresponding transaction check returns SUSPENDED, and new confirmations/replacement activation fail. This MVP has no reinstatement/recovery UI, so test suspension after the main demonstration.

If relationship or sharing access is revoked, validation must deny access without exposing a private result. If an attesting operator's role is revoked and restored, the old confirmation remains invalid; a currently authorized operator must confirm afresh.

## Notifications and Module 6 boundary

Instruction activation/suspension and transaction revalidation persist durable events only. Event keys distinguish transaction, target version, reason and recipient. Owners' activations do not depend on buyer relationship eligibility; notification recipients are filtered separately. Existing outbox status remains PENDING_INTEGRATION. The worker still supports a connection check only and sends no SMS. Provider credentials, callbacks, delivery reports, retries and actual AppLink integration belong to Module 6 and have not been started.

## Observed verification

- Project backend suite: 59 passed, 30 skipped.
- New policy tests cover current dual confirmation, stale versions, suspension/unavailability, non-open transactions and input restrictions.
- Eight new PostgreSQL acceptance cases cover fresh outcomes, synchronous activation markers with the worker stopped, marker-independent stale rejection, fresh revision recovery, suspension/replacement blocking, private denial without stored outcomes, revoked evidence, cancellation, immutable snapshots and concurrent validation/activation. They are among the skipped cases until a clean local TEST_DATABASE_URL ending _test is configured.
- TypeScript and Vite in-memory production bundling passed. Normal output writes are restricted in this environment.
- Alembic recognizes 0006_validation. Actual hosted migration and PostgreSQL execution were not completed here because PostgreSQL network access is blocked and no isolated test connection is configured.

The code is implemented and local non-database checks pass. Hosted completion still requires applying the migration and observing the browser/database checks above. Work stops before Module 6 as requested.
