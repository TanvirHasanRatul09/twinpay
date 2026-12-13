# Upgrade 7 deployment and setup runbook

This runbook prepares an operator-reviewed deployment. It does not authorize deployment, hosted migrations or real messages. No such action was performed by the integration review. The current additive migration head is **0016_inbound_history**; Upgrade 7 itself needed no schema change. Earlier module/upgrade reports are historical snapshots. Start with [the readiness report](UPGRADE_7.md), [requirement matrix](REQUIREMENTS_MATRIX.md), and [SMS Module 3 configuration](SMS_INTEGRATION_MODULE_3.md).

## Preserve before preparing

Preserve the existing database backup, migration ledger, all instruction/evidence/audit history, demo accounts/authenticators and the current private ENCRYPTION_KEY. Test a restore separately before public use. Do not reseed a hosted database, regenerate encryption keys, edit applied migrations or replace established contacts as an upgrade step. Verify your backup includes the encrypted email/MFA/contact payloads and retain the matching key in controlled backup storage.

Operating-system environment variables override both files; private backend/.env.local overrides backend/.env. Inspect precedence privately; never print these files, database URLs, tokens, MFA setup keys or provider responses into a terminal recording or submission. Public examples contain placeholders only: backend/.env.example is the local/demo template; backend/.env.public.example is the public HTTPS template. Copying an example over existing settings is not an upgrade procedure.

## Operator migration and runtime role

Use a reviewed maintenance window, a verified backup and a dedicated migration-operator environment. API and worker processes receive only DATABASE_URL for the non-owner runtime role, ENCRYPTION_KEY, CA/origin/cookie settings and the credentials needed by their provider. Do not distribute MIGRATION_DATABASE_URL to API/worker hosts. Keep the twinpay schema outside the Data API and revoke public/anon/authenticated access.

The following are **manual operator commands, not executed against hosted data by this task**. From backend, with the operator's private owner connection configured:

```powershell
..\.venv\Scripts\python.exe -m alembic heads
..\.venv\Scripts\python.exe -m alembic history
..\.venv\Scripts\python.exe -m alembic current
..\.venv\Scripts\python.exe -m alembic upgrade 0014_safe_activation
```

Review the existing revision and each unapplied migration before the last command. `heads` should report only 0014_safe_activation. Do not stamp a database to bypass failed migrations. Historical LEGACY_EXISTING pending proposals are frozen; reject and submit a fresh reviewed proposal rather than relabelling old manual records. Existing eligible reviewed confirmations require newly bound approval. Active history is unchanged. See UPGRADE_6.md for the full migration policy.

For a genuinely new runtime login, the controlled operator may use `python -m app.setup_demo runtime` once. It writes a generated runtime URL privately, never prints it, and refuses to reset an existing role. For an existing standard twinpay_runtime role, `python -m app.setup_demo runtime-grants` reapplies reviewed application grants without resetting credentials, seeding data or changing private settings. Review unexpected existing privileges separately; additive grants do not remove every possible historical overgrant. Never use `seed`, `init-local` or `grant-demo-instructions` to provision real company authority.

Remote PostgreSQL uses verify-full TLS and the provider CA (DATABASE_SSLROOTCERT). Use the provider's exact session-pooler/direct connection values; percent-encode credentials. Loopback PostgreSQL is the test/development exception. Validate actual pooler/runtime login and network/firewall configuration separately; the local runtime acceptance test uses SET LOCAL ROLE, not hosted credentials.

## Safe local verification

Do not run the mutation acceptance suite against hosted or shared demonstration data. Reuse local portable PostgreSQL binaries, or the existing isolated Docker test service; never point TEST_DATABASE_URL at a shared database.

```powershell
# Repository root: creates its own isolated SCRAM/loopback test cluster, disables providers,
# runs all migrations/tests and the requirement matrix, then stops/removes the cluster.
.venv/Scripts/python.exe scripts/verify-upgrade7.py --postgres-bin .verification/postgres-bin/package/native/bin

# Frontend directory: separate requested checks.
npm.cmd ci
npm.cmd run typecheck
npm.cmd run build
```

`npm ci` is an operator dependency-install step; this review reused installed dependencies and did not need a new install. `--test-path` on the verification runner is a focused diagnostic option and does not represent full matrix/regression acceptance. Reports reject skipped tests, missing/failed matrix references and source changes during a full run. Existing deprecation warnings are recorded, not silently treated as failures or fixed by unreviewed dependency upgrades.

## Configuration and preflight

For public mode, set the exact same trusted HTTPS origin for FRONTEND_ORIGIN and EMAIL_PUBLIC_ORIGIN, COOKIE_SECURE=true and DEMO_LOGIN_ENABLED=false. Keep a separate clearly labelled demo deployment if explicit legacy demo compatibility is required. Do not mix a demonstration's public unverified accounts with real company claims. No browser environment variable contains a database URL, provider credential, Fernet key or session secret.

After private configuration and operator migration, from backend:

```powershell
# Read-only; checks config, current schema and runtime privileges. Sends nothing.
..\.venv\Scripts\python.exe -m app.preflight --profile public --database
# Use --profile demo only for local/clearly labelled demonstration deployment.
```

The preflight prints check codes/statuses, not settings or secrets. It blocks administrator/CREATE-capable runtime roles, mutable evidence/audit/platform privileges, a stale migration head, demo login in public mode and missing live provider configuration. Without --database, database readiness is explicitly not_checked and the overall result is not_ready. A configuration pass does **not** prove DNS/TLS, provider delivery, company identity, capacity, restore, external security or submission readiness. Those are separate acceptance steps below. No preflight against hosted data was performed by this review.

## Frontend, API and proxy startup

Serve frontend/dist as static files behind HTTPS; never expose Vite's development server as production hosting. deploy/nginx.conf.example is an unexecuted reference with placeholder certificate/domain/root values, CSP, no-referrer, no query access logs and a same-origin /api proxy. Validate it with the chosen edge/server, real TLS and the deployed browser before use. The template was not run through nginx here.

A supervised API process can use, from backend:

```powershell
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips=127.0.0.1 --no-access-log
```

This example assumes a same-host trusted reverse proxy. For another topology, specify only actual trusted proxy peers, never `*`; overwrite incoming forwarded headers at the edge. Bind/firewall the API so clients cannot bypass that edge. Do not log request bodies, full verification URLs, cookies, Authorization/CSRF headers, SMTP debug output or SQL parameters. Keep third-party scripts/session replay off identity, authenticator and confirmation screens. Database exceptions hide bound parameters, but private infrastructure logs still need access control and review.

Check `/api/v1/health/live`, then `/api/v1/health/ready` through the real proxy. Readiness checks database/head only, not complete public readiness. Restart API/workers after private setting changes; cached settings are intentional. Check secure/HttpOnly/SameSite cookies, no-store/no-referrer, CSP, Origin/CSRF, expired step-up and revocation through the deployed HTTPS browser.

## Email worker startup and acceptance boundary

EMAIL_MODE=disabled disables registration. EMAIL_MODE=development is explicitly labelled, suppresses delivery, exposes no token and never verifies a mailbox. For SMTP, privately configure EMAIL_SMTP_HOST/PORT, EMAIL_FROM, required username/password, sender/domain authentication and verified STARTTLS service. Preserve the encryption key for encrypted queued links.

```powershell
# Development only: no email is sent.
..\.venv\Scripts\python.exe -m app.email_worker --once

# LIVE EMAIL: run only after separate operator authorization; not run by this task.
..\.venv\Scripts\python.exe -m app.email_worker --once --allow-live-email
```

The SMTP mode refuses to run without --allow-live-email. Supervise repeated one-shot jobs with a bounded scheduler (for example once each minute), alert on nonzero exit/failed jobs, and size concurrency to the provider budget. User locks serialize delivery/resend/redemption. The SMTP timeout is 15 seconds; verify database/proxy idle-transaction limits and shutdown grace accommodate it. A crash after provider acceptance but before commit can duplicate a message; the token still redeems once. A process supervisor restart is not permission to repeatedly resend unknown transport outcomes outside the documented policy.

Real email acceptance must verify authorized test mailbox receipt/spam handling, sender/TLS configuration, correct trusted-origin fragment link, no token leakage into logs/referrers, no consumption by scanner GET/HEAD, explicit successful redemption, old/resend/reused expiry failures and provider acceptance never changing verification status. Record sanitized outcomes only. Development suppression and SMTP fakes are not proof of those checks.

## SMS worker and callbacks

Start with APPLINK_MODE=disabled or mock. Live setup requires an approved application credential, independently established supported contact, explicit allowed numbers and the organization map; use only controlled operator provisioning described in MODULE_6.md. Example owner command, only after independent contact/support checks:

```powershell
python -m app.sms_setup --organization ORGANIZATION_UUID --confirmed-established-contact --supported
```

This does not create a representative or approve bank details. There is no unrestricted contact replacement. Worker commands from backend:

```powershell
# Connectivity only; does not consume or dispatch.
..\.venv\Scripts\python.exe -m app.worker --check
# One item, or a supervised continuous worker; transport depends on configured mode.
..\.venv\Scripts\python.exe -m app.worker --once
..\.venv\Scripts\python.exe -m app.worker
```

**The latter two can send real SMS in live mode; do not start them without separate operator authorization.** Stop/quiesce workers during migrations. On startup, expired PROCESSING claims become UNKNOWN and are not automatically resent. Ambiguous responses remain UNKNOWN for controlled provider reconciliation. Disabled/mock records retain their original mode and are never promoted into live backlog. Retries for known safe failures/throttling are bounded; no exactly-once delivery promise exists. A revoked contact/unsupported recipient is portal-only, and already in-flight alerts cannot be recalled. No SMS status or reply creates company confirmation, fallback authority or payment approval.

Callbacks stay disabled until the provider confirms source networks, exact per-destination reference correlation and supported authentication. Trust only the actual peer, or verified forwarded peer from a private trusted edge; do not trust arbitrary X-Forwarded-For. Configure APPLINK_CALLBACK_CIDRS and supported shared-token/edge authentication as appropriate, preserving the selected message_id/request_id contract. Duplicate/out-of-order delivery receipts are deduplicated and cannot override portal denial or generate evidence. Real provider contract, timing, duplicate/retry and handset receipt checks remain unperformed here.

## Before public submission

A controlled operator must still: apply/review hosted migration and runtime grants; verify backup/restore with the matching key; provision genuine verified identities, approved organizations/roles and independently established representatives/contacts; complete separately authorized real email and supported-handset SMS/callback acceptance; deploy/validate HTTPS/headers/proxy/secure cookies; exercise the multi-role demonstration; review monitoring, queue reconciliation, retention and capacity; and obtain an external security review appropriate to public use.

See DEMONSTRATION.md for the complete role sequence and UPGRADE_7.md for implemented/verified/blocked/required status. This review neither performs nor marks those external checks passed.
