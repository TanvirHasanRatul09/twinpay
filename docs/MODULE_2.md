# Module 2: Payment Instruction Registry

## Scope and behavior

- A requester with fresh TOTP step-up can propose the first instruction for an organization/currency. Supported currencies: USD, EUR, GBP and BDT. Each organization has at most one registry per currency.
- Beneficiary, bank, account, SWIFT/BIC, country and currency are normalized and encrypted together with authenticated encryption. Each ciphertext is bound to its instruction ID and version ID. Bank details are never written in plaintext to the database or audit history; the registry currency remains visible for filtering.
- SHA-256 fingerprints bind normalized content using the versioned canonical schema `twinpay.bank-details.v1`. JSON keys are sorted with fixed separators, Unicode is NFC-normalized, whitespace is collapsed and account/BIC/country/currency text is uppercased. Every field participates. This is content binding, not bank ownership verification.
- Versions and proposal snapshots cannot be edited or deleted. Database triggers also enforce immutability. Lifecycle status is separate from immutable content. Runtime credentials cannot update version status or current-version pointers in Module 2.
- V01 starts PROPOSED and the registry has no current approved version. Module 2 does not expose verification, approval or activation endpoints. V01 cannot activate without the later independent review workflow. Current/active state must not be fabricated to complete a demo.
- Once an independently approved active version exists in Module 3, requesters can append change proposals. Each submission names the expected current version and latest version number. Locked authorization and registry rows, unique constraints and optimistic version checks prevent stale or duplicate writes.
- Owner users can view all of their organization's instruction versions, fingerprints and field comparisons. Counterparties require an explicit grant, an active accepted relationship and an eligible owner organization; they see only the current ACTIVE version. Proposed, rejected, suspended and historical counterparty versions are hidden.
- API list results are limited to 50 by default, up to 100 using `limit` and `offset`. The current UI shows the first page.
- Sensitive mutations retain Origin/CSRF checks, role checks, authorization-revision checks and fresh TOTP. Proposal and audit writes commit together. API responses use no-store headers.
- New proposal rows are the starting point for Module 3 verification evidence. SMS and notification outbox delivery belong to the AppLink module and are not claimed here.

## Apply to your existing Supabase project

From `D:\applink\twinpay\backend`:

```powershell
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m alembic current
```

Expected migration head: `0003_registry`. It creates payment_instructions, instruction_versions, change_requests and instruction_access_grants, installs immutable-history triggers, removes public/anon/authenticated access and extends the existing twinpay_runtime role with narrow registry permissions. It preserves existing users, sessions, credentials and organization setup. Do not rerun seed or regenerate encryption keys.

Restart backend and frontend if they are not reloading automatically. Open http://localhost:5173.

## Browser acceptance walkthrough

1. Sign in as requester@bengal.demo using the private generated credentials.
2. Enroll that account's TOTP secret from backend/.demo-credentials.json in your authenticator if it has not been enrolled. Enter its six-digit code in the existing verification form. Code reuse is rejected; wait for the next code if needed.
3. In Payment instruction registry, choose Propose initial instruction. Enter synthetic details, for example:

| Field | Synthetic value |
| --- | --- |
| Label | USD export receipts |
| Beneficiary | Bengal Export Ltd. |
| Bank | Demo Bank |
| Account | DEMO-0004821 |
| SWIFT / BIC | DEMOBDDHXXX |
| Country | BD |
| Currency | USD |

4. Submit. Expect V01 PROPOSED, proposal status PROPOSED, and No approved version. The proposal is not a usable payment instruction yet.
5. Open View, inspect Version history and click Compare with base version. Initial V01 shows all six fields as newly added; later proposals compare against their bound base version.
6. Refresh the browser and confirm the proposal persists. A duplicate initial registry for USD must fail with a conflict. A verifier/approver/operator cannot create a proposal.
7. Sign in as the buyer operator. Unapproved proposals must not appear, even when a grant exists. Full activation, V02 comparison and buyer-approved details are exercised after Module 3.

Optional controlled synthetic demo sharing, after creating an exporter instruction:

```powershell
..\.venv\Scripts\python.exe -m app.setup_demo grant-demo-instructions
```

This is an explicit administration command for the two named synthetic demo organizations. It creates missing scoped grants only, does not reinstate existing revoked grants, and does not make an unapproved instruction visible. It is not a self-service sharing product feature.

## Verification and limits

Backend tests run via the project virtual environment. Unit tests cover canonical fingerprints, field diffs, validation and encrypted payload tamper/cross-record checks. Six PostgreSQL tests cover Module 1 identity behavior and Module 2 MFA/role restrictions, database immutability, scoped sharing and simultaneous proposals. They require an isolated loopback TEST_DATABASE_URL ending `_test` and run the real migrations. Test-only activation uses owner SQL to establish a fixture; no such action exists in the application.

Hosted migration and PostgreSQL acceptance remain pending when the execution environment cannot access the database. See FOUNDATION_STATUS.md for observed results. UI owner/current data is a read snapshot; future transaction validation must perform its own fresh checks and cannot rely on this screen as payment authorization.
