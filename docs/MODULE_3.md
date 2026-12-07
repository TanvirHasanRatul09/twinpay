# Module 3: independent verification, approval and activation

## Implemented workflow

A requester proposes immutable bank details. A separate verifier records the result of an independent check against the exact fingerprint. A third identity, the approver, reviews that verification and approves or rejects the exact proposal. The recorded approver separately activates the approved proposal using fresh TOTP authentication.

- The requester, verifier and approver must be different user identities, with the required current roles in the owning organization. Different accounts alone cannot prove different human operators; the demo uses distinct provisioned identities.
- Review snapshots contain actor IDs, user/membership authorization revisions, fingerprint, outcome/decision, method/reference and timestamps. They are append-only; database triggers reject evidence edits/deletion.
- A verification must PASS before approval. Approval binds the exact verification ID. Activation binds the current approval ID and rechecks all three actors, current roles, fingerprints, ciphertext integrity, and the proposal's base version.
- Revoking access invalidates evidence immediately for later approval/activation. Role or account restoration cannot revive old evidence: database triggers monotonically advance authorization revisions on membership/account security changes. Fresh review/approval can be appended while preserving old evidence.
- Verification FAIL cannot approve or activate. A separate approver can reject an unexpected proposal without a passing verification. Rejection leaves the active instruction unchanged.
- Proposal snapshots capture the existing trusted contact. Legacy Module 2 proposals receive a clearly marked MIGRATION_CAPTURE snapshot during migration, not a claim that it was captured at the original submission time.
- Demo contacts are simulated. The UI records SIMULATED_INDEPENDENT_REVIEW and explicitly does not claim a real callback or bank-ownership verification. The API rejects an established-contact callback claim against a simulated contact.
- Activation, superseding the previous version, the current-version pointer, audit records and durable notification events commit in one PostgreSQL transaction. Parent registry locks, organization advisory locks, current-base checks and the unique active-version index protect competing activations.
- Activation of an owner's instruction is independent of a buyer relationship. Active, explicitly granted counterparties receive notification events, but an inactive buyer relationship cannot veto owner activation. Buyer read access still requires a live relationship and grant.
- Suspended instruction replacement is disabled. A rejected initial proposal can be replaced with a fresh version in the same registry; rejected history is retained.
- No bank payment is executed. Notification outbox rows use PENDING_INTEGRATION: no provider request or handset delivery is claimed. SMS delivery belongs to the AppLink module.
- Transaction tables and dual-party attestations are Module 4; automatic transaction revalidation is Module 5. No transaction revalidation result is fabricated in Module 3.

## Apply migration

From the backend folder:

```powershell
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m alembic current
```

Expected head: 0004_reviews. This preserves demo users and credentials, adds immutable verification/approval records and notification outbox, backfills legacy contact snapshots, and grants the existing restricted runtime role the review permissions it needs. Do not rerun seeds or regenerate encryption keys.

## Browser walkthrough

1. Requester: sign in as requester@bengal.demo, verify that account's authenticator code, propose synthetic V01 if no proposal exists, and log out.
2. Verifier: sign in as verifier@bengal.demo, verify its authenticator code, open the instruction and select the proposed version. Review the bank details and Compare with base version. Under Independent review, record a simulated check with a reference such as DEMO-CALL-001 and outcome PASS. Log out.
3. Approver: sign in as approver@bengal.demo, verify its authenticator code, inspect the same proposal and verification evidence, enter a reason and choose Approve exact proposal. Approval alone does not activate it.
4. Click Activate approved version. Expect V01 ACTIVE, proposal ACTIVATED and current approved version V01. Notification status remains pending AppLink integration.
5. Requester: propose changed details against the current active version. The active instruction must stay unchanged while the new version is pending review. Repeat the verifier/approver workflow to activate V02; V01 becomes SUPERSEDED.
6. To demonstrate rejection, create a new proposal, then reject it as the approver with a reason. The prior active instruction remains current.

Use each account's own credentials and authenticator secret from the private demo credentials file. Do not put bank details or passwords in evidence references or decision reasons. A recently used TOTP code cannot be reused; wait for the next code when necessary.

Optional explicit synthetic exporter/buyer grants can be created with the existing grant-demo-instructions setup command. This is not automatic sharing with every organization.

## Security checks and limitations

Unit tests cover role separation, exact fingerprint/base-version matching, invalidated authorization evidence, and review-input validation. PostgreSQL acceptance tests exercise the complete initial workflow, rejection recovery, scope denial, invalidated verifier/requester/approver evidence, immutable evidence, relationship-independent owner activation and concurrent activation replay. Existing Module 1/2 tests remain in the suite.

The PostgreSQL suite requires a clean loopback TEST_DATABASE_URL ending _test. It never runs against shared Supabase demo data. See FOUNDATION_STATUS.md for actual observed results; skipped database cases are not claimed as passes.

All application review/activation/revocation mutations take the same organization advisory lock before identity/registry locks. Controlled database administration that edits authorization directly must coordinate with these locks; privileged database owners remain outside the application threat boundary. Application endpoints do not provide self-service role restoration.
