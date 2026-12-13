# SMS Integration Module 4: operator runbook and readiness

**Current state:** local implementation and reference configuration only. No public TWINPAY domain or hosting target has been established, so there is no actual receiving URL to give AppLink yet. `APP_019199` is the application ID, not a password or hosting address. Keep provider credentials private. Subscription is outside this task.

## Operator sequence

1. **Review and migrate.** Back up the hosted database and preserve its existing `ENCRYPTION_KEY` in controlled backup storage. Stop API and workers. In a maintenance window, use the migration-owner connection from `backend` to run `python -m alembic upgrade head`; expected head is `0016_inbound_history`. Do not give migration credentials to API or workers. With the runtime login, run `python -m app.preflight --profile public --database` and independently check `USAGE` on schema `twinpay`, `SELECT, INSERT` on `twinpay.inbound_sms`, and no `UPDATE, DELETE, TRUNCATE` or schema `CREATE` privilege. The public preflight also expects live outbound configuration; a deliberate disabled/mock staging setup will show that check as blocked without implying receiver failure. Do not apply migrations as part of this runbook authoring.

   Run this read-only SQL as the runtime login and require `true, true, true, false, false, false, false` in that order:

   ```sql
   SELECT has_schema_privilege(current_user,'twinpay','USAGE'),
          has_table_privilege(current_user,'twinpay.inbound_sms','SELECT'),
          has_table_privilege(current_user,'twinpay.inbound_sms','INSERT'),
          has_table_privilege(current_user,'twinpay.inbound_sms','UPDATE'),
          has_table_privilege(current_user,'twinpay.inbound_sms','DELETE'),
          has_table_privilege(current_user,'twinpay.inbound_sms','TRUNCATE'),
          has_schema_privilege(current_user,'twinpay','CREATE');
   ```
2. **Deploy and test POST.** Choose an actual HTTPS domain and hosting target. Configure the Nginx reference and loopback API as described in [Module 3](SMS_INTEGRATION_MODULE_3.md), or review an equivalent edge. The exact receiving URL is `https://<configured-domain>/api/v1/applink/sms/receive`; the delivery-report URL is separately `https://<configured-domain>/api/v1/applink/delivery`. Replace `<configured-domain>` only with the actual deployed name. Verify `nginx -t`, TLS, body limits, proxy source-IP handling, and that the API cannot be reached around the edge. With `APPLINK_MODE=disabled` or `mock`, run the synthetic untrusted and trusted POST checks in Module 3 from their respective network origins and confirm one durable inbound record for a duplicate request ID. A GET health response is insufficient. Do not widen CIDRs to make a test pass.
3. **Coordinate with AppLink.** After the public receiving POST has been tested, send support the **actual tested** HTTPS URL, application ID `APP_019199`, the independently authorized supported test number, and the worker's confirmed public **egress** IP if AppLink requires it. Ask them to replace `abc.com`, confirm the effective destination and source whitelist restrictions, exact inbound MO authentication/payload/acknowledgement contract, delivery-report authentication and correlation fields, and MO/MT charges. Never send the API password, Fernet key, database URL, or test OTP. Do not assume the domain, inbound peer IP, and outbound egress IP are the same.
4. **One intentional live outbound test.** Wait for AppLink's configuration to be effective, verify the approved test number is provisioned and allowlisted, and record operator authorization. Set `APPLINK_MODE=live` only for the controlled test. Queue exactly one `SMS_INTEGRATION_TEST` through the existing reviewer-only app action; run the existing worker for one item. Do not fabricate a public simulation route or invoke the send API outside the app. Record separately: the app queue/attempt and audit entry, outbound API status and provider request/message references, handset receipt observed by the authorized tester, and applicable MT charge evidence. `API_ACCEPTED` is not handset delivery. If the attempt becomes `UNKNOWN`, stop: do not repeatedly resend. Reconcile the provider reference, timestamps, worker/audit history and provider portal/support response before deciding whether any new test is safe.
5. **Optional authorized inbound MO test.** Only if needed, ask AppLink to confirm the assigned shortcode, permitted keyword, authorized handset and any MO charge first. The tester sends exactly the approved text from the approved handset after consenting to the charge. Expect one inbound `S1000` persistence record; the reviewer history shows a masked source only when that sender uniquely matches an active confirmed contact. An unmatched sender stays outside organization views. Capture sanitized request ID and timestamps, never the raw message or phone number in logs. Incoming SMS does not confirm, approve, activate, suspend or change a payment instruction.
6. **Delivery reports stay separate.** Keep `APPLINK_CALLBACK_ENABLED=false` until AppLink confirms authenticating ingress and whether `requestId` correlates to the outbound message ID or request ID. Only then test `/api/v1/applink/delivery` separately. A delivery report is neither an inbound MO message nor authorization to change a payment. Return `APPLINK_MODE=disabled` after the one live test unless the operator explicitly authorizes ongoing service; stop or reconfigure the worker accordingly. Leave Subscription unconfigured.

## Support email template — do not send automatically

**Subject:** TWINPAY AppLink SMS configuration confirmation — APP_019199

Hello AppLink Support,

Please replace the currently listed `abc.com` receive URL with our tested HTTPS SMS receiving URL: **[ACTUAL_TESTED_HTTPS_RECEIVING_URL]**. Our application ID is **APP_019199**. Our authorized supported test handset is **[AUTHORIZED_TEST_NUMBER]**. The worker's confirmed public outbound egress IP is **[CONFIRMED_EGRESS_IP, IF REQUIRED]**; please confirm whether you require it to be provisioned.

Before we enable a controlled live test, please confirm:

- When the URL replacement and all whitelist restrictions are effective, including permitted source and destination numbers and any keyword or shortcode restrictions.
- The exact MO callback body, request-ID uniqueness scope, response acknowledgement, authenticated ingress networks or other supported callback authentication, and retry behavior.
- The separate delivery-report callback authentication and whether its `requestId` maps to the outbound request ID or message ID.
- The applicable charges for one outbound MT test, an inbound MO handset test, and any delivery report; please confirm whether a reply or subscription would incur additional charges. We are **not** enabling Subscription.
- The approved shortcode and keyword for an optional authorized MO test.

Please do not treat this request as authorization to send messages, enable a subscription, or alter billing. We will schedule one controlled test after your confirmation.

Regards,
[OPERATOR NAME / TEAM]

## Readiness matrix

| Evidence | Current result | What it proves | Remaining gate |
| --- | --- | --- | --- |
| Automated policy/adapter tests | Passed locally | Configuration and outbound adapter behavior without real traffic | Repeat after deployment changes |
| Isolated PostgreSQL receiver/mock-worker tests | Passed locally on 2026-12-14: 40 focused tests passed against fresh loopback PostgreSQL; disposable container removed | Atomic persistence, duplicate handling, reviewer scoping, no payment mutations, and mock attempt/audit history in the test environment | Repeat after deployment changes; hosted/provider behavior remains unverified |
| Synthetic public POST | Not run: no configured public host/domain | HTTPS routing, ingress rejection, valid/duplicate acknowledgement and malformed-body rejection at the selected edge | Deploy controlled host and run `scripts/smoke_sms_receive.ps1` from trusted and untrusted origins |
| Real AppLink MO/MT and delivery traffic | Not run; provider configuration unconfirmed | Provider contract, whitelists, egress and callback interoperability | AppLink confirmation and separate operator authorization |
| Handset receipt and charging | Not observed | Actual MT receipt and applicable MT/MO cost | One authorized supported-handset test and billing evidence |

No support email, real SMS, inbound handset test, hosted migration, deployment or Subscription action was performed. Stop here.
