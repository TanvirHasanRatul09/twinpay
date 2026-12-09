# Module 6: AppLink SMS communication gateway

Implemented 7 December 2026. Module 7 is described separately in `MODULE_7.md`. The full backend suite, including all eight Module 6 PostgreSQL acceptance cases, passed locally on 9 December 2026 before Module 7 changes. Hosted migration, browser walkthrough, and live provider acceptance remain pending; mock acceptance is never evidence of real delivery.

## Implemented

- AppLink SMS adapter uses the official HTTPS endpoint, JSON applicationId/password credentials, a single explicitly allowlisted destination, single-part ASCII templates and per-destination acceptance checks. No bank instructions, amounts, passwords or authenticator secrets enter messages.
- Mandatory change-requested, rejected, activated and revalidation alerts use the existing transactional outbox. Suspension alerts are included. Routine transaction creation/revision/attestation remains portal-only.
- Every new outbox event captures disabled/mock/live mode, organization, business context and the provisioned established recipient. Changing mode never sends historical disabled or simulated events. Recipient replacement is deliberately unavailable until an independent contact-change review exists.
- Separate worker commits a durable claim before contacting the provider, uses SKIP LOCKED for competing workers, and records immutable attempt identity and final results. Retries are bounded with backoff for connection failures and documented throttling. Ambiguous responses, read/write failures and interrupted claims become UNKNOWN with no automatic resend. Exactly-once provider delivery is not claimed.
- Worker checks organization eligibility, ownership and current relationship/instruction grants. Unsupported/unprovisioned recipients become PORTAL_ONLY. Notification delivery never approves, activates, suspends or validates a payment instruction.
- Organization-scoped history and attempt/provider reference detail are available in the responsive portal. Reviewer-only tests require CSRF, current membership and fresh authenticator step-up; one test per organization per five minutes.
- Optional delivery callbacks are off by default. They require confirmed peer networks and exact configured reference correlation, compare a shared header token if configured, deduplicate receipts and retain append-only evidence. DELIVERED cannot regress to a delayed failure/acceptance. API_ACCEPTED means provider acceptance only.
- Migration 0007_notifications creates recipient/attempt/delivery ledgers, dispatch indexes, identity/history triggers and runtime column grants. Existing outbox entries retain disabled mode and cannot be promoted by configuration.

## Start with mock mode

Docker is not required to run the application against Supabase. It is currently used by the disposable local database verification runner.

1. In your own terminal, apply the new migration from backend:

```powershell
..\.venv\Scripts\python.exe -m alembic upgrade head
```

2. Set APPLINK_MODE=mock privately in backend/.env.local (which overrides .env). Restart the API and worker. No API credentials or recipient phone number is needed for mock mode.
3. Sign in as your provisioned reviewer, verify a fresh authenticator code, open Communication history, refresh, and queue a mock test. Alternatively, perform a new supported instruction action.
4. From backend, process one queued event:

```powershell
..\.venv\Scripts\python.exe -m app.worker --once
```

5. Refresh Communication history. Expect MOCK_ACCEPTED / SIMULATED_NO_SMS, one attempt, and no real SMS. Running --once again cannot resend that completed entry. Without --once the worker polls continuously. --check remains connectivity-only.

## Live integration prerequisites

Use backend/.env.example for names; do not paste secrets into chat or screenshots.

- Obtain an approved application ID and API password, provision the worker's actual public egress IP, and confirm supported/test numbers with the host. The API password is not the portal login password.
- Save APPLINK_APPLICATION_ID, APPLINK_PASSWORD, optional provisioned APPLINK_SOURCE_ADDRESS, APPLINK_ALLOWED_NUMBERS and APPLINK_RECIPIENT_MAP privately. The map is JSON from an organization UUID to its existing independently verified trusted contact's supported Bangladesh number. No arbitrary recipient input is exposed by the API.
- Provision each recipient from backend using owner credentials only for this controlled setup:

```powershell
..\.venv\Scripts\python.exe -m app.sms_setup --organization ORGANIZATION_UUID --confirmed-established-contact --supported
```

The flags assert that you actually confirmed the existing contact independently and checked host support. Provisioning encrypts the address with organization/contact binding and prints no phone number. It refuses replacement.

- Set APPLINK_MODE=live, restart services and queue a NEW test explicitly. Starting a live worker can send queued live messages. Disabled/mock backlog remains in its original mode. A recipient must exist before the event is queued.
- Confirm real receipt on the supported handset and retain the provider request/message reference, timestamp and application event. An API_ACCEPTED row alone is not a handset delivery claim. No live send was performed during implementation.
- International/unsupported buyer numbers retain scoped portal notifications. Never invent a delivered status for them.

## Optional delivery reports

Leave APPLINK_CALLBACK_ENABLED=false until the host confirms callbacks. Endpoint: POST /api/v1/applink/delivery. Confirm actual reference semantics before choosing APPLINK_DELIVERY_CORRELATION=message_id or request_id: published prose/body names are inconsistent. No loose fallback matching is used. Unknown or early references return 503; confirm provider retry behavior.

APPLINK_CALLBACK_CIDRS must contain verified provider peer networks, not all internet addresses. The app uses request.client, never reads X-Forwarded-For itself. Run the callback ingress with proxy-header rewriting disabled (for Uvicorn, --no-proxy-headers), or use a trusted edge that authenticates provider traffic and controls peer identity. If a proxy masks all clients behind its own address, allowing that address alone is not provider authentication. Use APPLINK_CALLBACK_TOKEN only when the provider supports the header or an authenticated edge injects it. The public docs do not establish a cryptographic signature contract. Keep callbacks off if these requirements cannot be established.

## Verification and remaining work

The pre-Module 7 full local backend run passed 119 tests, 0 skipped, 0 failed against disposable PostgreSQL (run `twinpay-verify-bb671fcceb06`). At that time Alembic head was `0007_notifications` and the migration ran in the disposable test database. Module 7 adds `0008_security_audit`; see `MODULE_7.md` and the latest verification report. None of this proves a hosted migration.

Local unit/contract tests cover request fields, address restrictions, provider error bodies, partial/ambiguous responses, connection versus read/write timeouts, single-part templates, callback peer/token guards and delivery precedence. TypeScript and in-memory frontend bundling pass.

Eight PostgreSQL acceptance tests cover migrations, mock worker processing, competing claims, mode separation, interrupted attempts, revocation, retry exhaustion/history immutability, scoped APIs/MFA/rate limiting and receipt deduplication/correlation. These are skipped without an isolated TEST_DATABASE_URL; skipped cases are not verified. The existing scripts/verify-module5.ps1 runner executes the whole current suite, including these new cases, once Docker works. Its legacy name/report scope remains Module 5.

On 9 December 2026, Docker Desktop's Linux engine and disposable PostgreSQL worked. The first database run exposed duplicate unique-constraint names in migrations 0003 and 0005; both were corrected, and model names aligned. All eight Module 6 PostgreSQL cases then passed. TypeScript checking and the production Vite build passed. An earlier whole-suite run reached 89 passes before a TOTP setup 401, and a separate Module 4/5 run reached 17 passes before a concurrent confirmation 403. Both cases passed individually and a subsequent full suite passed 119/119; the earlier transient failures' root cause remains unproven. Two migration lines had trailing whitespace removed after the full run, with no behavioral change.

Pending: apply the hosted migration using private hosted database credentials, perform the mock browser workflow with provisioned demo accounts, provision the real API/egress/recipient, and capture actual SMS receipt. No hosted database URL or private demo account credentials were available in this workspace during this audit. Module 6 source implementation and its isolated database acceptance are verified locally; competition-ready live integration is not yet complete.

Official contract references: https://dev.applink.com.bd/docs/sms, https://dev.applink.com.bd/docs/authentication, https://dev.applink.com.bd/docs/quickstart.
