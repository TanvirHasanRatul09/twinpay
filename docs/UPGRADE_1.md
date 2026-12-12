# Upgrade 1: real email registration and verification

Scope stops at mailbox identity. No Upgrade 2 organization setup, automatic membership, roles, payment access, or MFA enrollment for public accounts is implemented. Public accounts stay outside all business APIs even after mailbox verification. Existing organization demos retain their prior features.

## Configuration and rollout

Registration defaults to `EMAIL_MODE=disabled` (503, no new workflow usable). Keep it disabled until private key, migration, provider and origin configuration are ready. No provider credentials were changed, hosted migrations applied, deployment performed, or live email/SMS sent during implementation.

Add private backend settings, never frontend variables:

- `EMAIL_MODE`: `disabled`, `development`, or `smtp`.
- `EMAIL_PUBLIC_ORIGIN`: exact trusted HTTPS frontend origin with no path, credentials, query, fragment or trailing slash. Only localhost/127.0.0.1 permit HTTP for local development. This setting constructs links; request Host/Origin/forwarded headers never construct them.
- `EMAIL_TOKEN_MINUTES`: 5-120, default 30.
- `EMAIL_SMTP_HOST`, `EMAIL_SMTP_PORT` (default 587), `EMAIL_FROM`.
- `EMAIL_SMTP_USERNAME`, private `EMAIL_SMTP_PASSWORD` when authentication is needed. SMTP uses mandatory STARTTLS with certificate verification; configure a submission provider that supports it. Provider-specific sender/domain verification and mailbox/spam acceptance must be completed separately.
- Existing `ENCRYPTION_KEY` protects queued links. Preserve it and its backups; do not regenerate the key. Queue ciphertext is sensitive and requires restricted database access.
- `DEMO_LOGIN_ENABLED=true` preserves explicitly grandfathered provisioned demo identities. Setting false immediately denies demo business sessions and new demo logins. Migration 0009 marks existing provisioned identities `demo_compat=true`, never `email_verified_at`. The private demo seeder sets this flag explicitly for future demo seeds. Public inputs cannot set it.

After reviewing and backing up the existing database, the operator can apply the new additive migration `0009_email_identity` with the existing Alembic procedure. This implementation did not apply it to hosted data. The migration preserves old migrations and history. A normalized-email collision causes migration failure rather than merging accounts; resolve historical collisions administratively without deleting evidence. Readiness requires 0009.

If `twinpay_runtime` already exists, migration 0009 extends narrow grants. New runtime provisioning also grants the email queue and users INSERT/email_verified_at UPDATE permissions. Do not run the API with migration-owner credentials. Public/anon/authenticated roles receive no queue access. The existing private schema boundary remains required.

Start delivery separately from the API. From backend, invoke `python -m app.email_worker --once` for development suppression, or explicitly `python -m app.email_worker --once --allow-live-email` for SMTP. The latter sends real email: run it only when authorized. Supervise repeated one-shot runs with your process scheduler. This worker is separate from the SMS worker. No delivery runs on API startup. Development mode is visibly labelled in API/UI messages and worker output, sends nothing, exposes no token, and never verifies a mailbox. Use tests for the local verification lifecycle; there is no public development token endpoint.

## API and security behavior

POST `/api/v1/auth/register` accepts only email and a 12-256 character password. POST `/auth/resend` accepts only email. Both enforce trusted Origin, consistent ASCII mailbox validation, trim/lower normalization, persistent shared IP/account limits and generic accepted responses independent of account existence. Registration never resets a password, replaces an identity, or reissues an existing token. A database unique index on lower(btrim(email)) arbitrates concurrent attempts. Existing scrypt hashing is retained. Validation rejects extra public fields.

POST `/auth/login` and GET `/auth/me` or `/auth/status` support pending sessions. Pending users can log out with Origin/CSRF, but cannot access business APIs or TOTP step-up. Email verification does not grant an organization or a payment role. Existing demos show compatibility access and mailbox-unverified status, never a fabricated verification claim.

Links use `/#verify-email=<random token>`. The frontend removes the fragment from browser history immediately and waits for an explicit Verify email button; it never automatically submits on page load. GET/HEAD/prefetch cannot consume a token. POST `/auth/verify-email` requires Origin and the 43-character random token. Invalid, expired, reused and wrong-purpose tokens share an error. Redemption locks the user and deletes the token atomically with the mailbox timestamp. Resend and redemption use the same lock order; successful resend replaces the old hash and encrypted message. Simultaneous redemption can succeed only once.

The token table stores SHA-256 token hashes, expiry and purpose. Only the durable delivery payload contains a recoverable link, encrypted with authenticated Fernet encryption. Tokens are never returned from public APIs or written to application logs. SMTP exceptions and response text are not persisted or logged. Do not enable HTTP body tracing, SQL parameter logging, SMTP debug logging or frontend session recording of verification input. Serve frontend documents with no-referrer and restrictive CSP; do not add third-party scripts to the verification screen.

Queue insertion and account/token creation commit together. Worker failures retry up to three times with five-minute delays, then mark failed and clear ciphertext; resend can queue a fresh token. Expired jobs clear their ciphertext without sending. Provider acceptance clears ciphertext and records only provider_accepted; it never sets email_verified_at. A process crash after provider acceptance but before commit may duplicate an email on retry. User-row locks serialize workers, resend and redemption, with skip-locked worker selection. SMTP timeout is bounded; database transaction timeouts must accommodate delivery if customized. No claim of exactly-once delivery or mailbox receipt is made.

## Verification and remaining setup

Initial source-only verification on 12 December 2026 reported 98 passed / 51 skipped / zero failures. That result and the original build permission blocker are superseded by the isolated verification below.

### Isolated PostgreSQL verification - 12 December 2026

Full backend suite: **149 passed, 0 failed, 0 errors, 0 skipped**, using portable **PostgreSQL 17.7**, a fresh random-port loopback-only cluster, a new twinpay_test database, and the real migrations through 0009_email_identity. All 51 previously skipped database cases ran, including all 12 Upgrade 1 cases. The cluster was stopped and its temporary data removed. All providers were disabled or mocked; no real email/SMS was sent. Existing deprecation warnings (52) concern Starlette's httpx integration and Alembic path_separator configuration.

The first database run passed every Upgrade 1 case but found seven regression failures and 18 setup errors in older payment/review tests: their manually provisioned demo helpers lacked the explicit demo_compat flag. Those helpers now opt in, matching the private demo seeder. Public-user defaults and backend access checks were retained. The subsequent full run passed. Counter-only evidence and a backend source hash are in [verification/upgrade1-results.json](verification/upgrade1-results.json); the initial failed-run counters are preserved in [verification/upgrade1-initial-results.json](verification/upgrade1-initial-results.json). Historical module evidence was not overwritten.

Reproduce with existing portable Windows PostgreSQL binaries and the project virtual environment, from the repository root:

```powershell
.venv/Scripts/python.exe scripts/verify-upgrade1.py --postgres-bin <directory-containing-initdb-pg_ctl-postgres>
```

The runner starts a fresh SCRAM-authenticated cluster bound only to 127.0.0.1, uses a random local credential and port, runs the entire suite, fails on skips, saves counters/source hashes without environment credentials or tracebacks, and removes its temporary cluster afterward. Windows may require running it outside the Codex restricted sandbox because pg_ctl creates a restricted child process. No PostgreSQL service is installed. Temporary files and binaries belong in the ignored .verification directory. For this run, binaries came from the npm package @embedded-postgres/windows-x64@17.7.0-beta.16; the actual server reports PostgreSQL 17.7. The package is a verification tool only, not an application dependency. The existing Docker verification route remains available.

### Frontend build and browser verification - 12 December 2026

The production command `npm run build` now uses Vite's runner config loader, avoiding generated config writes under node_modules/.vite-temp. TypeScript and two consecutive normal production builds passed, writing all 37 modules to dist. The Windows sandbox separately denies recursive cleanup of generated dist/assets; both repeat builds passed outside that sandbox without disabling output cleanup or changing filesystem permissions.

A browser check also exposed and fixed a Strict Mode issue: the state initializer formerly removed the verification fragment while reading it. It is now a pure reader, and a layout effect removes the fragment after state initialization, preserving confirmation under repeated React initialization. Playwright CLI with headless Chrome checked development React StrictMode using mocked API responses: the fragment was cleared, page load produced zero verification POSTs, one explicit button click produced exactly one POST, and success was displayed. This is browser behavior evidence, not proof of real provider delivery. See [verification/upgrade1-frontend-results.json](verification/upgrade1-frontend-results.json).

Alembic reports 0009_email_identity as the sole head. Hosted migration, real provider delivery, and authorized real-mailbox/browser acceptance remain operator setup. Keep registration disabled until those settings are ready. Provider acceptance alone is not mailbox verification. Upgrade 2 remains unstarted.
