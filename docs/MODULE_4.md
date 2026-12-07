# Module 4: exact-revision transactions and dual-party confirmation

Implemented 5 December 2026. Module 5 has not been started.

## Implemented scope

- Only an exporter operator with fresh TOTP step-up can create a transaction. It requires two eligible organizations, their accepted active exporter/buyer relationship, an explicitly shared exporter-owned instruction and a current ACTIVE instruction version. Party identity is derived from the signed-in membership; clients cannot submit a replacement actor/organization identity.
- A transaction fixes its exporter, buyer, relationship and instruction registry. Amount, invoice and instruction version live in immutable revisions. Changes append R02/R03 rather than modifying R01. Currency must match the instruction registry; changing currency requires the appropriate separate registry/transaction.
- Money is stored as PostgreSQL NUMERIC(18,2), accepted through the API as an exact decimal string and returned as a string. Floating-point and exponent-style inputs are rejected. Amount must be positive and fit 16 integer digits plus at most two decimal places.
- The server computes a SHA-256 fingerprint over the canonical transaction ID, revision number, both party IDs, normalized invoice, exact two-decimal amount, currency, instruction registry/version IDs and bank-details fingerprint. The bank payload is authenticated/decrypted before use; bank-ownership verification is not claimed.
- Operators from BOTH organizations must confirm the exact current revision ID and fingerprint. One-party confirmation stays PENDING_CONFIRMATION. A duplicate current confirmation is rejected. New revisions require fresh confirmations from both parties; previous evidence remains immutable history.
- Current authorization revisions are recorded with each attestation. Revocation invalidates old evidence; restoring the same role cannot revive it. A restored or different authorized operator can create fresh evidence after a new login/TOTP step-up.
- A pair of stable-order organization advisory locks, fresh identity checks, registry locks and transaction locks serialize revision, attestation and cancellation operations against instruction activation and role revocation. Concurrent requests cannot attach evidence from R01 to R02.
- Transactions are OPEN or CANCELLED. Only the exporter operator can cancel, using fresh MFA and the expected current revision. Cancellation preserves evidence and prevents further revisions/attestations. CLOSED/settlement acknowledgement is deliberately unsupported and blocked at API/database level.
- Database triggers protect transaction identities, revision snapshots and attestations. A deferred commit check requires every transaction header to point to its exact latest revision. A client-request UUID protects a repeated create request; no cached-response replay or general idempotency framework is claimed.
- Transaction list/detail access requires party membership, eligible organizations, the active relationship and explicit instruction sharing grant. Counterparties can inspect the exact bank details bound to their own transaction revisions, including their transaction history; this does not grant general access to other historical instruction versions.
- Creation, revision, confirmation and cancellation commit audit/outbox records with the business mutation. Notification status remains PENDING_INTEGRATION; no SMS or handset delivery is claimed.

## Confirmation state versus Module 5

Module 4 reports confirmation state only:

| State | Meaning |
| --- | --- |
| PENDING_CONFIRMATION | One or both current authorized confirmations are missing |
| DUAL_CONFIRMED | Both parties confirmed this exact current revision and its instruction remains current/active |
| INSTRUCTION_CHANGED | The bound bank version is no longer current; an exporter must create a new revision |
| INSTRUCTION_UNAVAILABLE | The bound instruction is not active |
| HISTORICAL_REVISION | This is an earlier revision; its confirmations do not apply to the current revision |
| NOT_OPEN | The transaction is cancelled |

These are fresh reads of confirmation/binding state, not a VALID payment result. Module 4 rejects attempts to attest stale instruction versions so that it never presents old confirmations as current. The broader validation engine, automatic revalidation workflow and suspension controls remain Module 5. There is no /transactions/{id}/validate endpoint or payment validation receipt yet.

## Apply migration

From D:\applink\twinpay\backend:

```powershell
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m alembic current
```

Expected migration head: 0005_transactions. It creates transactions, transaction_revisions and attestations, their constraints/triggers and narrow runtime grants. Existing identities, bank instructions, evidence and credentials are preserved. The numbered migration 0005 implements MODULE 4; it is not Module 5 work.

Before a transaction can be created, finish the Module 3 V01 activation. Then explicitly grant the synthetic exporter instruction to the synthetic buyer:

```powershell
..\.venv\Scripts\python.exe -m app.setup_demo grant-demo-instructions
```

The grant command is controlled demo setup for the two named fictional organizations. It preserves existing revoked grants and does not authorize bank ownership or restore a disabled relationship. Do not regenerate keys or rerun demo seeding.

Restart servers if hot reload has not picked up the changes; open http://localhost:5173.

## Browser acceptance walkthrough

1. Sign in as operator@bengal.demo with its private generated credentials and verify that account's authenticator code.
2. In Transactions and confirmations choose Create transaction. Select Global Retail Ltd. and its explicitly shared ACTIVE instruction. Enter synthetic invoice INV-2026-001 and amount 25000.00. Submit to create R01.
3. Open the transaction. Check invoice, exact amount, beneficiary/bank/account, instruction version and transaction fingerprint. Check the review box and confirm for Bengal Export Ltd. The result must still await the buyer.
4. Log out and sign in as operator@global.demo. Verify its own authenticator code, open the same transaction, inspect the exact details and confirm. Expect Both organizations confirmed / DUAL_CONFIRMED. This does not execute or validate a bank payment.
5. Log back in as the exporter operator. Create a new revision changing the amount to 26000.00 or changing the invoice. Expect R02 with both confirmations missing; R01 and its prior confirmations remain in Revision history.
6. Confirm R02 separately from both operator accounts. Duplicate confirmations must fail; non-operator accounts must not create/revise/confirm transactions.
7. Optionally create another synthetic transaction and cancel it as the exporter operator. Its history stays visible, while new confirmation/revision attempts are rejected.
8. If Module 3 activates V02, old V01 transactions must show Instruction changed, and attempts to confirm the old binding must fail. The exporter can create a fresh revision that explicitly binds V02, requiring both parties again. Automatic revalidation orchestration remains Module 5.

If Create transaction is absent for the exporter operator, refresh the transaction list and check that an ACTIVE instruction, accepted buyer relationship and explicit sharing grant exist. The UI shows at most 50 transactions and 100 creation options; API pagination is available through limit/offset for lists.

## Checks actually performed

- Backend suite: 44 passed, 22 skipped in the project virtual environment.
- TypeScript typecheck passed.
- Vite production bundle generated successfully in memory; output-file writes are restricted in this environment.
- Scoped transaction/creation-option SQL compiles for PostgreSQL. Alembic history recognizes 0005_transactions.
- The 22 skipped cases need an isolated local PostgreSQL TEST_DATABASE_URL ending _test. Ten Module 4 cases cover dual-party confirmation, revisions, role/scope/MFA controls, immutable evidence, duplicate/stale requests, cancellation, role restoration, sharing revocation, bank-version changes and concurrent requests.
- Actual PostgreSQL execution, hosted migration and browser acceptance are not claimed as agent-verified. Docker's daemon is unavailable and this environment blocks PostgreSQL network connections.

Module 4 code is implemented and local non-database checks pass. Completion in your hosted app still requires the migration and browser walkthrough. Work stops before Module 5 as requested.
