# SMS Integration Module 3: deployment preparation

Status: configuration only. No controlled public deployment or configured public domain is established in this repository. Public reachability and provider acceptance are **unverified**. The existing deployment reference is an HTTPS Nginx edge serving the frontend and proxying a loopback FastAPI process; Supabase is the database, not the web host. The target must be confirmed before using the reference.

## Routing and source authentication

Set the Nginx `server_name`, certificate paths, and static root in `deploy/nginx.conf.example` to actual operator-controlled values. With a configured public origin `https://DOMAIN`, the receiving URL is exactly `https://DOMAIN/api/v1/applink/sms/receive`; the separate delivery-report URL is `https://DOMAIN/api/v1/applink/delivery`. `DOMAIN` is a configuration variable here, **not a deployed host**. Register the receiving URL with AppLink only after public HTTPS and POST verification. Do not use a GET health response as proof of either callback.

The reference redirects HTTP to HTTPS and gives each callback an exact POST-only location, a 4 KB edge body limit, request buffering and bounded client, connect, send and read timeouts. The API receiver also has its own 4096-byte body limit. Bind Uvicorn to `127.0.0.1:8000`, block direct network access to it, and use `--proxy-headers --forwarded-allow-ips=127.0.0.1 --no-access-log`. Nginx must overwrite `X-Forwarded-For` with its **direct client source IP**, clear other forwarded identity headers, and avoid body and secret logging. Uvicorn may then recover that source IP only from the trusted loopback edge. Keep `APPLINK_RECEIVE_CIDRS` and `APPLINK_CALLBACK_CIDRS` as separately verified provider ingress networks. Do not put the proxy's shared IP or `0.0.0.0/0` in either list. If a CDN, load balancer, or remote proxy is added, this single-hop reference is insufficient: establish the exact trusted chain and source-IP validation at the edge before enabling callbacks. Never accept arbitrary client-supplied forwarding headers.

Receive remains disabled by default. For a controlled staging test, set `APPLINK_RECEIVE_ENABLED=true`, `APPLINK_APPLICATION_ID`, `APPLINK_RECEIVE_CIDRS`, and the preserved `ENCRYPTION_KEY` privately. Delivery reports have a separate `APPLINK_CALLBACK_ENABLED`, CIDR list, and correlation configuration. AppLink's inbound reference does not specify a callback password or signature; do not substitute the outbound API password or claim a custom header is provider authentication. The delivery callback's optional token requires a separately supported provider or authenticated edge arrangement. Keep `APPLINK_MODE=disabled` or `mock` while testing the receiver. No callback must enqueue a send or change an instruction.

## Private setup

Back up the database and the **existing** Fernet `ENCRYPTION_KEY` together. Do not rotate the key casually: encrypted contacts and SMS evidence require it. In a reviewed maintenance window, stop API and workers, then use the migration owner (never runtime credentials) to apply Alembic head `0016_inbound_history`. Migration `0015` creates restricted inbound evidence and grants runtime `SELECT, INSERT` only; `0016` adds the keyed sender lookup index. Review the existing runtime role for schema `USAGE`, these grants, and the absence of inbound `UPDATE`, `DELETE`, `TRUNCATE` or migration privileges. Restart API and workers with the same key after checking readiness. Older inbound rows without a keyed sender hash remain outside reviewer history; there is no automatic sensitive-data backfill.

Keep `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `ENCRYPTION_KEY`, `APPLINK_PASSWORD`, recipient maps and callback settings in backend-only secret storage. The frontend bundle receives none of them. Run the outbound worker as a separate supervised process (`python -m app.worker --check` for read-only connectivity; `python -m app.worker --once` or continuous mode only under the chosen disabled/mock/live policy). **Live worker startup can send real SMS** and needs separate authorization. Preserve queued mode on deployment; no old mock or disabled item is promoted to live.

For outbound live sending, AppLink may require the **actual public egress IP** of the API/worker host to be provisioned. Determine it from the worker's outbound NAT path and confirm it with the hosting operator and AppLink. A DNS name, inbound provider IP, Nginx source IP, or load balancer address does not establish outbound egress. Do not enable live sending until that address and its stability are confirmed.

## Synthetic POST smoke checks

The local `scripts/test_sms_module2_local.ps1` runs migration, receiver, duplicate, concurrent, no-mutation and mock worker checks against an explicitly isolated loopback PostgreSQL database. It never calls AppLink.

For a controlled **staging** HTTPS endpoint with receive enabled and verified ingress CIDRs, use `scripts/smoke_sms_receive.ps1`. Set `APPLINK_APPLICATION_ID` in the shell from private configuration. From an **untrusted** source, run:

```powershell
.\scripts\smoke_sms_receive.ps1 -BaseUrl 'https://DOMAIN'
```

It requires HTTP 403. From a **verified allowlisted provider-test ingress** or controlled equivalent direct peer, run:

```powershell
.\scripts\smoke_sms_receive.ps1 -BaseUrl 'https://DOMAIN' -TrustedIngress -AllowSyntheticPersistence
```

It sends one synthetic inert POST, repeats the same request ID, then sends malformed JSON. It requires two documented `S1000` responses and HTTP 422 for malformed JSON. It prints statuses only, never payloads or credentials. The trusted check stores a synthetic inbound evidence row; use a disposable staging database and verify one row by request ID through a restricted operator query. The script sends **no outbound SMS**, does not call payment or identity endpoints, and cannot activate instructions. A trusted test is impossible from an arbitrary public client if peer CIDR enforcement is working; do not weaken ingress to make it pass. A GET health check verifies neither POST persistence nor provider authentication.

No hosted migration, deployment, external-service change, or real message is part of this module. Stop before Module 4.
