# Multi-role demonstration script

This is an operator-led script, not an automatically executed send/deploy script. Use separate browser profiles per identity, synthetic bank/invoice values and authorized test mailboxes/handsets only. Do not record passwords, verification links, invitation tokens, cookies, MFA setup keys or provider credentials. Pause recording during enrollment. Never claim simulated email/SMS or legacy demo identities are genuinely verified real users.

## Choose the demonstration track

**Offline acceptance track:** from the repository root run `scripts/verify-upgrade7.py` with the documented isolated PostgreSQL binaries. The suite builds fresh synthetic accounts, encrypted tokens, roles, designations, relationships/shares, exact confirmations and transactions with fake transports; it exercises the steps and negative cases below without real messages. See REQUIREMENTS_MATRIX.md for concrete test names. This is reproducible automated behavior evidence, not an interactive real-mailbox/handset demonstration. Existing provisioned legacy demo accounts can additionally show their clearly labelled compatibility UI; do not reseed or relabel them.

**Controlled staging track:** only after explicit operator approval for the environment and real email/SMS test recipients, perform the manual steps below. Complete DEPLOYMENT.md first. There is no development token-reveal endpoint or authenticator recovery shortcut. Without actual email delivery, real new users cannot be silently verified for this demonstration; stop and report that branch blocked.

## Roles and prerequisites

Prepare ten independent identities with passwords/authenticators they control. All except U require genuinely verified mailboxes and enrolled MFA. An identity has only one active organization role; do not swap roles to pretend separation.

| Alias | Authority | Purpose |
|---|---|---|
| P | Independently provisioned platform administrator; no active company membership | Organization/representative review and exact-case fallback exception |
| ER | Exporter organization reviewer | Membership invitations/decisions and representative nomination |
| R | Exporter requester | Owner registry proposals/adoption |
| T | Exporter operator, independently designated representative | Exact-detail portal Confirm/Deny |
| V | Exporter verifier, distinct from T/R/A/P | Controlled callback fallback only |
| A | Exporter approver | Separate exact-evidence approval and activation |
| E | Exporter operator, distinct browser profile | Transaction creation/revisions and exporter attestation |
| BR | Buyer organization reviewer | Buyer membership approval |
| B | Buyer operator | Buyer report and buyer transaction attestation |
| U | Unverified or pending account | Isolation demonstration; no company permissions |

Choose ER's exporter and BR's buyer as independently reviewed, active organizations. A controlled operator must already have established their accepted relationship and, for buyer/transaction steps, the exact explicit instruction share. **There is no public relationship-acceptance or real instruction-share management screen/API.** The automated test fixture supplies these prerequisites. For staging, obtain an operator-reviewed pre-established relationship/share with documented bilateral consent and sharing authorization; retain its case in scoped administrative history. If that operational prerequisite is unavailable, stop the buyer/transaction branch and report it blocked. Do not use the demo-only grant helper or broad SQL grants to fake real acceptance. A reviewed relationship/share administration procedure remains required before public counterparties are onboarded.

Independently establish the exporter's existing contact (and a supported recipient only if SMS is authorized). With private owner credentials, the controlled operator can bootstrap a contact only when none exists:

```powershell
python -m app.trusted_contact_admin provision --organization EXPORTER_UUID --label "Independently established demonstration contact" --reference "Approved offline contact case"
```

This stores a controlled reference, not a telephone number or bank verification. It cannot replace an existing contact. Actual supported recipient provisioning is separate (DEPLOYMENT.md / MODULE_6.md). Record only sanitized organization/request/version/reference identifiers in the demonstration notes.

## 1. Registration, verification and pending isolation

1. U signs up. Show the generic accepted response, mailbox-pending screen and unavailable payment features. Repeating registration must not reset the password or expose account existence.
2. For an authorized real user, run the email worker only under the separately approved SMTP procedure. Open the received fragment link. Merely viewing/scanning it must not verify the mailbox; explicitly press Verify email. Show success, then a second redemption refusal. Do not display/copy the token into logs or recordings.
3. Request a resend on a separate pending case; the old link must fail and the new link succeed. Repeated sends are limited; unknown/known eligible addresses receive the same public response.
4. After mailbox verification, sign in. Show pending organization status, not company access. Enroll an authenticator with the password, confirm a valid code, then wait for a fresh timestep before step-up. An invalid/reused code must fail. MFA alone still exposes no payment APIs.

For safe automated evidence instead of real sends, these cases are in test_email_postgres.py and test_mfa_postgres.py. No browser token-reading shortcut is part of the application.

## 2. Independent organization review and role assignment

1. P first completes genuine registration/verification/MFA without joining a company. A controlled owner separately provisions platform authority, only after administrative approval:

   ```powershell
   python -m app.platform_admin grant --email PLATFORM_TEST_EMAIL --reason "Approved independent demonstration administrator"
   ```

   This command was not run against hosted data by this task. P signs in again, performs fresh step-up, and sees platform administration with no company/payment role.
2. ER applies to create an exporter organization with a justification. Show pending status. P independently reviews and approves; ER becomes its initial reviewer only after this decision and a new session. Repeat separately for BR's buyer organization. Domain matching grants nothing.
3. ER issues email-bound private invitations for R/T/V/A/E. Each signs in as the intended verified MFA user, applies with a requested role, and waits. ER independently chooses the allowed assignment and approves with fresh MFA. R requests requester, T/E operator, V verifier and A approver. Requested roles do not grant permission by themselves.
4. BR invites and independently approves B as operator. U stays pending. Demonstrate a wrong-email invitation, a self-approval or cross-organization decision failing. Do not reveal invitation tokens in the recording; they are shown once and grant no access alone.

## 3. Reviewed representative and initial bank instruction

1. ER opens Reviewed trusted representative, loads eligible members and nominates T with an independent evidence reference. The server selects the existing contact; R cannot choose a recipient.
2. P performs fresh MFA and independently approves that nomination. Nomination alone must not designate T. Neither ER nor T can self-approve the designation; a verifier role by itself is not a designation.
3. R performs fresh MFA and proposes a new structured USD instruction. Use only synthetic details. Example account string `0000048210`, bank/beneficiary `Example Bank` / `Example Exporter`, BIC `DEMOBDDHXXX`, country `BD`, currency `USD`. Preserve the leading zeros. Show immutable version, fingerprint and PROPOSED state, with no current active instruction on an initial case.
4. The new request is visible only in T's confirmation inbox. Its AppLink alert, if configured/supported, is advisory; no receipt is required to continue. A disabled/mock/unsupported delivery is not disguised as real delivery.
5. T opens current/proposed details, requesting party, owner authorizer, reference, base/version/fingerprint, designation revision and expiry. GET/viewing does not decide. T performs fresh MFA and explicitly Confirms the exact proposal. Show committed confirmation, while the instruction is still proposed and has no separate approval yet.
6. A performs fresh MFA, opens the exact version and enters an independent decision reason. Approve exact proposal references its eligible confirmation. Show APPROVED with no activation yet. R/T cannot substitute as approver.
7. A separately activates with fresh MFA. Show the new current ACTIVE version only after server success, immutable historical records and queued scoped notifications. A second activation fails. If a provider/worker is stopped, this registry transaction still commits correctly.

## 4. Transactions, buyer report and owner adoption

Run this branch only with the pre-established accepted relationship and explicit instruction share described above. A database operator must verify the current instruction is shared to this exact buyer; knowing an organization name/domain is insufficient.

1. E creates a synthetic invoice transaction bound to the current active instruction, with a bounded amount/currency/reference. E and B independently attest the exact current transaction revision. Show PENDING_CONFIRMATION until both, then a fresh VALID check; clarify that the receipt is a point-in-time check, not payment execution or settlement.
2. B sees only explicitly shared active instruction details, not the owner's pending versions. B reports suspicious structured bank details using a changed synthetic account `0000048211` and a short plain-text observation. Do not paste live bank information, fetch a suspicious URL or render email HTML/attachments.
3. Show that the report alone changes neither active instruction nor registry version. R separately reviews and adopts it as an owner proposal. Show both the original initiating identity B and owner authorizer R; neither may independently approve their proposal.
4. T Confirms the exact adopted proposal with fresh MFA. A separately approves, then activates. Keep the SMS worker stopped during this demonstration to prove revalidation is synchronous.
5. Show the old version SUPERSEDED, exactly one ACTIVE version, and the existing open transaction flagged for revalidation. Its old attestations/old validation receipt cannot validate the new instruction. E revises it to the new instruction version; neither old attestation carries forward. E and B both attest the new exact revision, then run a fresh validation check.

## 5. Denial, expiry, scope, revocation and suspension

Use separate synthetic proposals so that terminal decisions do not corrupt the successful branch.

- **Denial:** T Denies a pending exact proposal. Version/change become REJECTED. Approval, activation, callback fallback and replay must fail; the current active version stays unchanged. A DELIVERED receipt or SMS reply cannot change this.
- **Expiry:** leave a proposal unanswered until its configured deadline; an expired confirmation/approval attempt fails and the current version stays unchanged. Do not shorten production stored deadlines by editing records. Use the isolated short-deadline tests for a quick recording.
- **Scope:** B/U or a non-designated company member cannot read/decide T's private confirmation; requester-selected recipient and role/verification overrides fail. P has no payment approval action.
- **Revocation:** on a disposable case, ER revokes T's designation. The stale page/evidence cannot approve or activate. Reapproving the same identity under a new revision cannot revive the old proposal. Role/organization revocation requires a new session and new evidence after restoration.
- **Suspension:** A or ER explicitly suspends the current version with its expected ID and reason. Show that replacement is blocked. There is no unsafe restore/reset shortcut; do this last on a dedicated case.

Concurrency, rollback and expired-at-commit evidence are shown by the isolated acceptance results rather than pretending sequential UI clicks prove all races.

## 6. Controlled callback fallback (separate exception case)

1. Start a fresh undecided, unexpired proposal with a current reviewed representative/contact. Do not generate an exception merely by waiting or failing SMS. R has no fallback selector.
2. P independently reviews the offline exception case, performs fresh MFA and uses Controlled callback exception with the exact request ID and reason. This creates only a scoped expiring grant, not a confirmation/approval/payment role.
3. V performs fresh MFA and records a new ESTABLISHED_CONTACT_CALLBACK against the exact details and server-selected established contact, referencing that grant and an independent case. Simulated contact/method, missing grant, stale authority and original/requesting/representative identities must fail.
4. A separately approves the exact callback/grant evidence, then activates. The evidence remains labelled manual fallback, not direct company confirmation. The current designation, grant authorizer, verifier, approver, fingerprint/base and expiry are rechecked at activation.
5. On another case, T explicitly Denies after a callback grant/approval; activation must fail. On a third, a direct Confirm invalidates the old fallback approval and requires fresh direct-evidence approval. Show immutable old manual history, not a relabelled record.

## 7. Transport and audit evidence

Only after separate live-send authorization may an operator demonstrate actual supported handset receipt and callback correlation. Otherwise show disabled/mock labels and automated fake-adapter acceptance, not a staged DELIVERED claim. In both modes:

- View scoped Communication history and its attempt/result records. UNKNOWN/interrupted/ambiguous sends are not automatically retried; stale disabled/mock entries never become live.
- Show duplicate/out-of-order delivery callbacks in the isolated test results leaving confirmation absent or Denied. Provider API_ACCEPTED is not mailbox/handset/company confirmation.
- ER views append-only organization payment audit; governance/platform history is scoped to its proper role. Other organizations/pending users cannot inspect it. Demonstrate errors without passwords, tokens, MFA secrets or provider response bodies.

Finish by presenting UPGRADE_7.md: implemented and locally verified features, deliberately unrun real-provider/hosted checks, unsupported recovery/contact-change/relationship onboarding, and remaining public-submission blockers. Do not call the system publicly ready solely because the local test suite passed.
