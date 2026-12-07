# TWINPAY

Verify the Change. Validate the Transaction.

React/TypeScript + FastAPI + Supabase-hosted PostgreSQL. This checkout implements identity/session controls and payment instruction proposals, encrypted immutable versions, fingerprints, comparisons and Module 3 independent verification/approval/activation. Module 4 adds exact transaction revisions and dual-party confirmations. Module 5 adds fresh validation, synchronous revalidation markers and owner suspension. Actual AppLink delivery remains Module 6 and has not started. See docs/MODULE_1.md, docs/MODULE_2.md, docs/MODULE_3.md, docs/MODULE_4.md and docs/MODULE_5.md for setup and observed verification.

## Windows quick start

Requirements: Python 3.12+ and Node 22.12+ (LTS recommended). Run commands from the repository root unless a different directory is shown.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt
Copy-Item backend/.env.example backend/.env
cd frontend
npm.cmd install
```

Terminal 1, from `backend`:

```powershell
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1
```

Terminal 2, from `frontend`:

```powershell
npm.cmd run dev
```

Open http://localhost:5173 and API docs at http://127.0.0.1:8000/docs. API liveness works without a configured database. Readiness deliberately returns HTTP 503 until the database is configured and migrated.

## Supabase setup

1. Create a project named `twinpay` in Supabase. Save the password privately.
2. Disable the Data API for this database-only project. Application tables use the unexposed `twinpay` schema. Do not enable browser database access.
3. Copy the exact direct or session-pooler connection parameters from Connect. Session mode supports IPv4 networks; use the direct connection when supported. Never use a publishable/anon API key as a database password.
4. Fill `MIGRATION_DATABASE_URL` in private `backend/.env`. Use `postgresql+psycopg://` URLs, percent-encode password characters and configure the provider CA certificate with `DATABASE_SSLROOTCERT`. Remote connections enforce `verify-full` TLS; do not weaken verification to fix a certificate error.
5. From `backend`, run `..\.venv\Scripts\python.exe -m alembic upgrade head`. This bootstraps only the private schema and migration version table. Migrations create identity/session tables and the Module 2 immutable instruction registry. Expected head: 0007_notifications (Module 6).
6. Provision a separate non-owner runtime login privately with a unique password, `USAGE` on `twinpay`, and only the permissions each future module requires. Put its connection URL in `DATABASE_URL`, or use the runtime provisioning command in docs/MODULE_1.md. Generated private settings are stored in Git-ignored backend/.env.local and override backend/.env. Do not grant schema creation, migration-table writes or audit UPDATE/DELETE. Do not run the API with the migration-owner login. Grant no application access to `PUBLIC`, `anon` or `authenticated`.
7. Verify `/api/v1/health/ready`. Keep credentials out of chat, screenshots, Git and frontend bundles. Runtime requires SELECT on `twinpay.alembic_version` for readiness. Audit permissions are applied when that table is introduced.

No database account/project is created automatically. Use the private demo provisioning commands in docs/MODULE_1.md to generate unique accounts, authenticator secrets and runtime-role credentials. Do not manually create business tables in the dashboard.

## Verification

From `backend`:

```powershell
..\.venv\Scripts\python.exe -m pytest
..\.venv\Scripts\python.exe -m alembic history
..\.venv\Scripts\python.exe -m app.worker --check
```

Worker `--check` checks connectivity only and sends no SMS; normal processing requires explicit APPLINK_MODE=mock or live. See docs/MODULE_6.md before starting it; live mode can send real SMS. From `frontend`, run `npm.cmd run build`.

For an optional local test database, start Docker Desktop, set `$env:LOCAL_TEST_DB_PASSWORD` to a private local password, then run `docker compose up -d postgres-test`. Set `TEST_DATABASE_URL` to this isolated database on port 55432. There is no destructive test/reset command yet. Do not use the shared Supabase demo database for tests that modify data. Local PostgreSQL is the only TLS exemption and must stay bound to loopback.

## Deployment boundary

Supabase hosts the database only. Deploy the frontend, API and worker separately; configure HTTPS, exact frontend origin, private runtime secrets and a same-origin `/api` reverse proxy. Vite's proxy is development-only. Do not deploy the development server publicly. Module 1 provides identity controls, but the complete payment application and its production review remain unfinished.

See `docs/FOUNDATION_STATUS.md` for verified results and outstanding external setup.

Module 6 communication gateway setup and honest mock/live verification status: [docs/MODULE_6.md](docs/MODULE_6.md).
