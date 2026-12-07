# Module 1: identity and demo organization setup

## Implemented behavior

- Password login/logout with scrypt password hashes, random salts and equal-cost unknown-user verification.
- Opaque server-side sessions; only the token hash is stored in PostgreSQL. HttpOnly, SameSite=Strict cookies; Secure defaults on. HTTP-cookie development mode is restricted to the loopback origin.
- Origin and CSRF checks for mutations, including origin checking on login. Session rotation on login, logout invalidation, fixed expiry, active-user/membership/organization checks and authorization revision checks.
- Encrypted authenticator secrets, six-digit TOTP step-up, five-minute step-up expiry, atomic one-use TOTP counters and persistent shared login/TOTP attempt limits.
- Organization-scoped identity access. Reviewer-only member listing and TOTP-protected membership revocation. Revocation increments the authorization revision and removes sessions. No self-service role editing or contact editing.
- Synthetic organization, contact and accepted-relationship seed. Seven distinct identities: exporter requester/verifier/approver/operator/reviewer and buyer operator/reviewer.
- Append-only audit writes through restricted runtime grants for login/logout, step-up and revocation. Application database credentials have no audit UPDATE/DELETE permissions.
- React login/logout, organization and role display, authenticator form and reviewer security controls. No hard-coded credentials or fabricated payment results.

Instruction-specific sharing grants begin with Module 2, when instruction objects exist. Module 1 provides organization access boundaries and accepted counterparty relationships. Verification/approval and their separation-of-duties business checks are later modules.

## Finish local provisioning

From the backend folder, using the project virtual environment:

```powershell
..\.venv\Scripts\python.exe -m app.setup_demo init-local
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m app.setup_demo seed
..\.venv\Scripts\python.exe -m app.setup_demo runtime
..\.venv\Scripts\python.exe -m app.worker --check
```

Before migrations, configure private MIGRATION_DATABASE_URL and DATABASE_SSLROOTCERT with the provider CA certificate, as described in README. init-local generates ENCRYPTION_KEY and local cookie settings in Git-ignored backend/.env.local without displaying secrets. This file overrides matching settings in backend/.env and preserves your manually saved connection string. Keep this key: replacing it makes previously encrypted authenticator secrets unreadable.

The seed command creates `backend/.demo-credentials.json` (Git-ignored). Open it privately, enroll each account's unique TOTP secret in an authenticator, and give each person only their assigned demo credentials. Never share or commit this file. Seed is repeat-safe and never resets existing users. Synthetic trusted contacts are labeled simulated; no phone number is invented and no SMS is sent here.

Runtime provisioning creates the `twinpay_runtime` role with limited grants and writes private DATABASE_URL in backend/.env.local. It refuses to reset an existing role. Migration-owner credentials are used only by migrations/provisioning. When future modules add tables, their migrations must deliberately extend runtime grants.

Start the API and frontend using README. Authenticate with a provisioned account. TOTP codes can be used once only, across sessions. Reviewer revocations are permanent through the MVP UI; recovery remains a controlled administration task.

For deployment, enable Secure cookies, use HTTPS and an exact trusted frontend origin, and configure a same-origin /api reverse proxy. Never expose Vite's development server or migration credentials.

## Verification commands

```powershell
..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
..\.venv\Scripts\python.exe -m alembic history
```

PostgreSQL acceptance tests require an explicit TEST_DATABASE_URL pointing to a clean, loopback database ending `_test`. They refuse any existing twinpay schema. Tests create/drop only their schema in that disposable database. Never point them at Supabase demo data. They cover login, CSRF/origin checks, organization isolation, role denial, TOTP reuse, sensitive-action step-up, logout and revocation/restoration.

## Current verification status

See FOUNDATION_STATUS.md for observed execution results and remaining environment blockers. An implemented module is not a verified hosted module until migrations, provisioning and PostgreSQL acceptance checks have passed.
