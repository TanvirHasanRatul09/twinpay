# TWINPAY

Verify the Change. Validate the Transaction.

React/TypeScript + FastAPI + private PostgreSQL. Upgrades 1–6 implement real-email identity, MFA, reviewed organizations/roles and representatives, buyer reports, exact company confirmation, separate approval, safe activation and transaction revalidation. Upgrade 7 reviews their integration, adds a requirement-to-test matrix and prepares deployment/demo instructions. Earlier MODULE_* / UPGRADE_1–6 reports are historical snapshots.

Start with [Upgrade 7 readiness and residual risks](docs/UPGRADE_7.md), [requirement matrix](docs/REQUIREMENTS_MATRIX.md), [deployment runbook](docs/DEPLOYMENT.md) and [multi-role demonstration](docs/DEMONSTRATION.md). Local acceptance is not hosted/provider acceptance or public-submission readiness. No automatic hosted migration, deployment or real messaging is part of these instructions.

## Windows quick start

Requirements: Python 3.12+ and Node 22.12+ (LTS recommended). Run commands from the repository root unless a different directory is shown.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt
if (-not (Test-Path -LiteralPath backend/.env)) { Copy-Item backend/.env.example backend/.env }
cd frontend
npm.cmd ci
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
5. From `backend`, run `..\.venv\Scripts\python.exe -m alembic upgrade head`. This bootstraps the private schema and applies the versioned module migrations. Expected head: 0014_safe_activation (Upgrade 6; Upgrade 7 adds no migration). This is a manual operator step, not an automatic deployment action.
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

For an optional local test database, start Docker Desktop, set `$env:LOCAL_TEST_DB_PASSWORD` to a private local password, then run `docker compose up -d postgres-test`. Set `TEST_DATABASE_URL` to this isolated database on port 55432. The Upgrade 7 verification runner creates and removes its own disposable local cluster and rejects skipped/source-changing runs. Do not use the shared Supabase demo database for tests that modify data. Local PostgreSQL is the only TLS exemption and must stay bound to loopback.

## Deployment boundary

Supabase hosts the database only. Deploy the frontend, API and worker separately; configure HTTPS, exact frontend origin, private runtime secrets and a same-origin `/api` reverse proxy. Vite's proxy is development-only. Do not deploy the development server publicly. Public submission still requires controlled hosted/runtime/TLS/backup/provider acceptance and the operational boundaries in docs/UPGRADE_7.md.

See `docs/FOUNDATION_STATUS.md` for verified results and outstanding external setup.

Module 6 communication gateway setup and honest mock/live verification status: [docs/MODULE_6.md](docs/MODULE_6.md).

Module 7 security controls and organization-scoped audit history: [docs/MODULE_7.md](docs/MODULE_7.md).

Upgrade 1 email identity: [configuration, security policy and verification status](docs/UPGRADE_1.md). New additive head: `0009_email_identity`. Registration is disabled by default; public verified accounts remain pending organization setup.

Upgrade 2 TOTP enrollment: [security policy, setup and verification](docs/UPGRADE_2.md). New additive head: `0010_mfa_enrollment`. Real accounts remain pending company access after MFA enrollment and step-up.

Upgrade 3 organization applications and controlled roles: [setup, authority policy and verification](docs/UPGRADE_3.md). New additive head: `0011_organization_governance`. Platform administration requires separate, manual owner provisioning and grants no payment role.

Upgrade 4 reviewed representatives and buyer reports: [policy, controlled setup and verification](docs/UPGRADE_4.md). Head: `0012_representatives_reports`. Reviewed activation integration is documented in Upgrade 6.

Upgrade 5 exact-detail company confirmation: [portal, alert configuration and verification](docs/UPGRADE_5.md). Additive head: `0013_company_confirmation`. Confirmation does not itself approve or activate instructions; see Upgrade 6 for the separate approval and activation controls.

Upgrade 6 separate approval and safe activation: [evidence policy, controlled callback fallback, migration and results](docs/UPGRADE_6.md). Additive head: `0014_safe_activation`. Reviewed activation requires exact eligible evidence and a distinct current approver; See Upgrade 7 for integration verification and deployment preparation.

Upgrade 7 integration review: [readiness report](docs/UPGRADE_7.md). Reproduce isolated acceptance with `scripts/verify-upgrade7.py`; run `npm run typecheck` and `npm run build` from frontend. Preflight is read-only and does not prove real delivery.
