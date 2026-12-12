# Upgrade 2: TOTP enrollment for real users

Upgrade 2 adds authenticated enrollment, confirmation and account-only authenticator step-up. Company provisioning, role assignment and payment access remain outside this upgrade. No Upgrade 3 work, recovery codes, reset, replacement or disable shortcut is included. Existing demo authenticators are preserved.

## Account and MFA behavior

A real user must verify their mailbox through Upgrade 1 and sign in before enrollment. POST `/api/v1/auth/mfa/enroll` requires the current password (bounded to 256 characters), the current session cookie, an exact trusted Origin and its CSRF token. Only this deliberate setup response returns the newly generated secret and standard otpauth URI, with its expiry. Ordinary login, account-status and MFA-status responses expose only status flags and CSRF information, never session tokens, authenticator secrets or password hashes. Secure/HttpOnly/SameSite=Strict cookies and API no-store/no-referrer headers remain in effect.

Setup generates a random 160-bit base32 TOTP secret. The pending payload is encrypted with the existing private ENCRYPTION_KEY and bound to the user and initiating session hash. Never regenerate that key. Pending setup does not enable MFA. It expires after MFA_ENROLLMENT_MINUTES (default 10, allowed 5-15). Expired setup cannot be confirmed or redisplayed; a new password-authorized enrollment replaces the expired ciphertext. Unexpired pending setup cannot be overwritten, including by concurrent starts. Logging out or rotating/deleting the initiating session deletes its pending setup through a database foreign key. Expired ciphertext can remain in storage until a subsequent enrollment or session deletion, but is unusable for confirmation. It is encrypted throughout its lifetime.

POST `/api/v1/auth/mfa/confirm` accepts only a six-digit ASCII code. It requires the original authenticated session, Origin and CSRF token, a still-active verified user, a current authorization revision, and an unexpired pending enrollment. The user row is locked, and all authorization is rechecked after persistent rate-limit commits. Only a valid code copies an encrypted secret to the established credential. The confirmation timestep is consumed, the pending enrollment is deleted, auth_revision is incremented, and all previous user sessions are revoked. The response sets a fresh cookie and returns an account-only identity with a new CSRF token. The original absolute session expiry is preserved; enrollment does not extend session life or establish step-up.

A successfully enrolled user can POST `/api/v1/auth/step-up` using a fresh code. Acceptance consumes a global per-user timestep under the same user lock, rotates that session cookie/CSRF pair and records a bounded server-side step-up timestamp. The existing 30-second period, six-digit HMAC-SHA1 codes and one-step tolerance in either direction are retained. An already accepted timestep cannot be reused for confirmation or step-up, across sessions or concurrent requests. STEP_UP_SECONDS remains capped at 300 seconds. Status flags recompute expiry on the backend; a client display cannot extend it. A password login starts a new account session with no step-up. This upgrade retains the existing password-session plus sensitive-action step-up model; it does not claim to implement a separate two-stage login challenge.

Rate limits are durable PostgreSQL counters shared across processes: three enrollment starts per account per five-minute window, five confirmation/step-up attempts combined per account per window, plus per-operation IP limits. Failed passwords/codes consume attempts. New clients and sessions do not reset the account budget. Public input cannot set a user ID, role, membership, verification status, shared secret or MFA-enabled flag.

Established authenticators cannot be replaced through enrollment or confirmation, even with a correct password. Demo identities are denied these enrollment endpoints and continue using their privately provisioned authenticators and existing company step-up controls. No existing authenticator ciphertext or replay counter is migrated or reset.

MFA does not change demo_compat, create a membership or assign a role. Every real identity still receives pending_account status and is denied all company/payment APIs, even after successful step-up or an accidentally inserted membership. GET `/auth/mfa/status` returns enabled, enrollment_pending (only for the initiating session) and step_up_valid flags. GET requests cannot enroll, confirm or step up.

## UI

Verified real accounts see an authenticator panel on the pending-account screen. It collects the current password, shows the setup key for manual entry in an authenticator, then asks for a confirmation code. Invalid-code errors retain setup for retry. The password is cleared after submission. Setup is held only in component memory and cleared on expiry, confirmation or component removal; it is never written to browser storage. After confirmation, the secret is absent from the UI, and the panel offers account-only step-up. Wait for a new code after confirmation because that code has already been consumed. Unverified accounts must finish mailbox verification first.

Do not log request/response bodies, enable SQL parameter tracing, record setup-screen contents, or send otpauth URIs to third-party QR services. The UI uses manual setup without a third-party QR endpoint. Keep frontend HTTPS, no-referrer and CSP protections in place. The setup endpoint is the necessary privileged exception to ordinary response secrecy; only the enrolling user should see its response.

## Migration and setup

New additive migration `0010_mfa_enrollment` follows `0009_email_identity`; earlier migrations and historical evidence are unchanged. Readiness requires the new head. The operator must manually review/apply it to the hosted database using the existing Alembic process; no hosted migration was applied by this task.

The new private table stores user ID, initiating session hash, encrypted pending payload and expiry. If twinpay_runtime already exists, the migration grants SELECT/INSERT/DELETE on that table and column-specific UPDATE on users.totp_encrypted and users.auth_revision. Existing last_totp_step and session privileges are retained. New runtime provisioning grants the same additional permissions. PUBLIC, anon and authenticated receive no table access. Keep the private twinpay schema and existing restricted runtime role; never expose owner credentials to the API/browser.

Optional backend setting: `MFA_ENROLLMENT_MINUTES=10`. Existing ENCRYPTION_KEY, cookie policy, trusted frontend origin, session lifetime and step-up settings remain in force. No additional email provider, recovery secret or authenticator-reset admin endpoint is needed or added. Keep Upgrade 1 registration disabled until its documented operator setup is complete. A lost established authenticator has no self-service recovery in this upgrade.

## Verification

Observed on 12 December 2026: **176 passed, 0 failed, 0 errors, 0 skipped** on isolated PostgreSQL 17.7. All 74 database cases ran, including 23 new MFA cases. The additive migration preservation/runtime-permission test passed. There were 76 existing deprecation warnings from Starlette/httpx and Alembic path_separator handling. The temporary cluster was stopped and removed.

TypeScript and `npm run build` passed (38 modules), outside the Windows sandbox for generated dist cleanup. The mocked browser flow passed initial setup, invalid-code retry, confirmation, secret removal, step-up and pending-account isolation checks. Alembic reports 0010_mfa_enrollment as the sole head. No required local verification checks remain failed, skipped or blocked. Hosted migration and real-device acceptance are not claimed.

Full isolated PostgreSQL verification and frontend results are recorded separately in `verification/upgrade2-results.json` and `verification/upgrade2-frontend-results.json`. The verification runner is:

```powershell
.venv/Scripts/python.exe scripts/verify-upgrade2.py --postgres-bin <directory-containing-initdb-pg_ctl-postgres>
```

It creates a fresh random-port SCRAM-authenticated loopback PostgreSQL cluster, runs all real migrations and backend tests, fails on skipped cases, saves counters/source hashes, stops the server and removes the cluster. Windows requires running outside the Codex restricted sandbox for pg_ctl's child-process startup. The existing portable PostgreSQL 17.7 test binaries in ignored .verification were reused; no system database service was installed. Providers are disabled/mocked, and no real messages are sent. Upgrade 1 reports remain historical and unchanged.

Tests cover encrypted pending/established credentials, initial confirmation, invalid/reused codes, abandoned expiry, password/Origin/CSRF/bounded-field checks, unverified denial, session binding, rotation, revocation, absolute expiry, Secure cookies, concurrent start/confirmation/step-up, durable attempt budgets, reauthorization after rate-limit commits, denial of replacement, demo preservation, bounded clock tolerance, backend step-up expiry and pending-company isolation. The migration test upgrades from 0009 with existing demo users and checks preserved credentials and narrow runtime permissions.

Browser acceptance uses Playwright CLI/headless Chrome against development React StrictMode with all APIs mocked and a deliberately invalid synthetic setup marker. It checks initial password setup, retained enrollment after an invalid code, removal of the key after confirmation, step-up status, and continued pending-account/replacement-unavailable messaging. This verifies UI behavior, not an end-to-end real authenticator or hosted deployment.

No real email/SMS, private configuration changes, deployment or hosted migration occurred. Operator-hosted migration and authorized real-device acceptance remain external setup. Upgrade 3 is unstarted.
