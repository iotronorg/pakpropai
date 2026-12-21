# Development Status

_Last updated: 2026-12-14 (session 71; git commit subjects number sessions differently: `25b6922` "session 115" = session 69; `2144a87` "session 114" = sessions 67–68; `fdf484e` "session 113" = session 66; `67a7f5c` "session 112" = session 65; `3420327` "session 111" = sessions 63–64; `301e141` "session 110" = sessions 61–62; `087a76a` "session 109" = session 60; `7914eb9` "session 108" = session 59; `6652817` "session 107" = session 58; `bca94e7` "session 106" = session 57; `a040960` "session 105" = session 56; `a474dbc` "session 104" holds sessions up to 55; `8b42965` "session 103" = sessions 53–54; `fe48c25` "session 102" = session 52)_

| Item | Value |
|---|---|
| Branch | `development` @ `25b6922` ("session 115"): **everything up to session 69 is committed**. **Uncommitted:** session 70 (KI‑160, KI‑161 ADR‑114, KI‑162, KI‑123 part) and session 71 (KI‑123 readers done, KI‑163, KI‑164, KI‑165) |
| Current milestone | **M5 — Marketplace expansion** ([MILESTONE_05](milestones/MILESTONE_05_EXPANSION.md)), started session 43 (UAE track first). M6 is code complete (owner items remain); M0–M4 are done apart from owner-gated and release-gated tasks |
| M0 progress | All 17 tasks complete. Remaining exit criterion: CI green on GitHub Actions (owner pushes) |
| M1 progress | 16 of 18 tasks done; T‑1032b‑2 and T‑1070g‑2 staged (release‑gated) |
| M2 progress | 16 of 17 tasks done. Open: T‑2072 (owner data and paid runs) |
| M3 progress | 8 of 11 tasks done + T‑3100a/b; T‑3100c waits for the production backfill; T‑3080, T‑3110 owner-blocked |
| M4 progress | 9 of 10 tasks done + T‑4051 and T‑4040d (T‑4070, T‑4080, T‑4100 in session 44). T‑4090 needs volume |
| M5 progress | **Global launch backlog implemented** (session 44, ADR‑089): T‑5101…T‑5108, T‑5014, T‑5016; Session 45 (ADR‑090): non-owner backlog done; packs and Arabic sheet reviewed by the owner-authorised AI specialist review; T‑5013b closed. Markets: PK, AE, GB, US, CA. Remaining: owner launch inputs (T‑5109) |
| M6 progress | **5 of 5** (T‑6010 ADR‑071, T‑6040 ADR‑072, T‑6030 ADR‑073, T‑6020 ADR‑074, T‑6050 ADR‑075 + [capacity runbook](../runbooks/capacity.md)). Owner: off-host backups and first drill (§71), `ENVIRONMENT` + `check_release` per server (§72), pentest vendor (§73), **proxy `/ws/` rule before the next deploy (§75)**, Postgres sizing, staging load test |
| Test suite | Session 71: **3497 passed, 1 skipped, 0 failed** (1165 subtests, 1167 s); new `test_ki163_security_events_on_trail` (6), new `test_ki123_privacy_log_on_trail` (8). Session 70: **3483 passed, 1 skipped, 0 failed** (1165 subtests, 1348 s); new `test_ki160_system_admin_views` (5), `test_ki161_outbound_addresses` (8), `test_audit_trail` +4. Session 69 after KI‑159: full run **3463 passed, 2 failed, 1 skipped** (1081 subtests, 994 s); both failures were test fixtures (an admin without a platform role; a missing required field), corrected, and the two files rerun: **25 passed, 0 failed**. The full suite was not run again after that test-only change. Session 69 before KI‑159: **3449 passed, 1 skipped, 0 failed** (691 subtests, 934 s); new `test_ki158_platform_role_scope` (9), `test_search_duplicates` +4. Session 68: **3436 passed, 1 skipped, 0 failed** (529 subtests, 876 s); new `test_ki157_payment_webhooks` (7). Session 67: **3429 passed, 1 skipped, 0 failed** (518 subtests, 894 s); `test_audit_trail` +1, `test_preferences` +4. Session 66: **3424 passed, 1 skipped, 0 failed** (512 subtests, 860 s); new `test_ki152_voice_context` (4; all fail on the old code). Session 65: **3420 passed, 1 skipped, 0 failed** (512 subtests, 895 s); new `test_ki019_redelivery_guard` (11; 8 fail on the old code), `test_slo` +1. Session 64: **3408 passed, 1 skipped, 0 failed** (512 subtests, 924 s); new `test_sec_adm_001_role_less_admins` (5), `test_backup_upload_cloudinary` (8). Session 63: **3395 passed, 1 skipped, 0 failed** (509 subtests, 918 s); new `test_ki149_portal_errors` (19; fails on the old code). Session 62: **3376 passed, 1 skipped, 0 failed** (484 subtests, 876 s); new `test_fbg175_agent_applications` (11; 9 of the first 10 fail on the old code). Session 60: **3365 passed, 1 skipped, 0 failed** (484 subtests, 963 s); new `test_fbg_session60` (13; 9 fail on the old code). Session 59: suite **3352 passed, 1 skipped, 0 failed** (484 subtests, 934 s); new `test_fbg172_org_settings_scope` (18; 11 fail on the old code). Session 58: suite **3334 passed, 1 skipped, 0 failed** (484 subtests, 992 s); new `test_fbg171_campaigns_workspace` (10; 5 fail on the old code). Session 57: suite **3324 passed, 1 skipped, 0 failed** (484 subtests, 1021 s); new `test_fbg170_billing_workspace` (9; 8 fail on the old code); schema validates with no warnings. Session 56: suite **3315 passed, 1 skipped, 0 failed** (484 subtests, 1146 s); new `test_agent_identity_privacy` (8), `test_ki146_session_scope` (5). Session 55: suite **3302 passed, 1 skipped, 0 failed** (484 subtests, 865 s). Session 54: full suite **3285 passed, 1 skipped, 0 failed** (484 subtests, 978 s). New: `test_fbg_session54`; `listing_copy` eval suite extended. Session 53: full suite **3265 passed, 1 skipped, 0 failed** (484 subtests, 863 s). `test_lead_merge` +6, `test_openapi_schema` +1. Session 52: **3256 passed, 1 skipped, 2 failed** (856 s); both were out‑of‑date expectations, fixed and re‑run (39 passed) → 3258 passed, 1 skipped. Migrations clean; `manage.py check` clean; schema validates without warnings |
| Last completed task | Session 71: the privacy log, the erasure list and security events are read from the audit trail (KI‑123); erasure empties a person's security events (KI‑163, owner decision); the log no longer holds a reversible hash of erased people's phone numbers (KI‑164); sanction IDs added in the console match in screening (KI‑165). Session 70: organization‑supplied addresses cannot reach internal services (KI‑161, ADR‑114); erasure empties the older admin log (KI‑162); audits and portal connections check the platform role (KI‑160); the admin log is part of the audit trail (KI‑123 part). Session 69: platform roles for leads, chats, viewings and deals (KI‑159, ADR‑113); platform roles enforced on views shared with organizations, including erasure (KI‑158, ADR‑112); the public listing lists its other copies (KI‑126). Session 68 (ADR‑111): a paid Safepay / bSecure plan is no longer lost when activation fails (KI‑157); every provider callback is counted, with alerts (KI‑110). Session 67 (ADR‑110): the audit chain check now reports correctly from several processes and has alerts (KI‑156); saved searches no longer announce price increases (KI‑079). Session 66: KI‑152 resolved, KI‑056 erasure path audited. Session 65 (ADR‑109): a WhatsApp message re‑delivered after a worker crash is not answered twice (KI‑019 residual); KI‑155 fixed. Session 64: SEC‑ADM‑001 (ADR‑107: role‑less admins → super admin by migration, fallback removed) and Cloudinary off‑host backups (ADR‑108). Session 63 (ADR‑106): portal adapters report why a feed can't be read; key no longer in logs or `error_detail` (KI‑149, FBG‑176). Session 62 (ADR‑105): agent applications by membership for the Team page (FBG‑175); unapproved applicants no longer listed as members (KI‑154). Session 61: KI‑153 (e2e journey's WhatsApp leg on the organization's own number; journey 94 checks passed) and a live socket cookie check for frontend KI‑FE‑096. Session 60 (ADR‑104): notifications per organization (FBG‑174); failed‑payment webhook (KI‑150) and Property Analysis reports (KI‑151) fixed. Session 59 (ADR‑103): FBG‑172 (payment settings and API keys by membership, coded refusals, gateway values validated), FBG‑173 (integration action schema), KI‑148 resolved (organizations erase only their own customers); frontend session 73 built SCR‑ORG‑106…108, 903. Session 58 (ADR‑102): FBG‑171 closed — every campaign endpoint scoped by membership (owner/org admin, `campaigns.forbidden` for others), coded `campaigns.*` refusals, schema for the actions corrected (frontend session 72 built SCR‑ORG‑096…098). Session 57 (ADR‑101): FBG‑170 closed — billing checkout/portal/invoices scoped by membership, Stripe returns to `/w/{org}/billing…`, manual (PK) payments in `invoices/`, coded 502 `billing.provider_error` (frontend session 71 built SCR‑ORG‑110…112). Session 56 (ADR‑100, owner approval 2026‑12‑11 after the master audit): KI‑145 (agent national/tax ids out of non‑admin responses; `agents/available/` scoped) and KI‑146 (WhatsApp sessions on the organization's own number only) resolved. Session 55: FBG‑169 closed (frontend session 68); KI‑147 fixed (owner decision 2026‑12‑11). Session 54 (ADR‑099): FBG‑164…168 closed (frontend session 67). Session 53 (ADR‑098): FBG‑162, 163 closed (frontend session 66). Session 52 (ADR‑097): FBG‑157…161 closed (frontend sessions 64–65; FBG‑158 by owner decision 2026‑12‑11). Session 51 (ADR‑096): FBG‑136…156 closed (frontend sessions 52–63; FBG‑152 partly: texts stay English). Session 50 (ADR‑095): FBG‑126…133, 135 closed (frontend sessions 45–51). Session 49 (ADR‑094): FBG‑110…124 closed (owner decisions 2026‑12‑08). Session 48 (ADR‑093): FBG‑086…109 closed (owner decisions 2026‑12‑08). Session 47 (ADR‑092): FBG‑063…085 closed. Before that: Session 46 (ADR‑091): frontend backend gaps FBG‑001…061 closed except the Future items (003, 019, 029, 031–033): session bootstrap, membership scoping, lead filters, unified inbox, realtime events, WhatsApp control/templates/statuses/opt‑out, plans, personal orgs, market API, exports, admin depth, deploy config |
| Next task | **Dev:** nothing approved is free of owner inputs. **Owner:** commit sessions 70 and 71; release plan inputs (server and domains, Cloudinary backups key, credentials); then the chaos re‑run on staging (QA‑REL‑001). Master tracker: workspace `docs/project-management/` |

## Organization AI providers (2026-12-19, ADR‑115)
- Each organization can use its own AI provider. Built and tested, **not committed**. Full suite on the final code: **3778 passed, 1 skipped, 0 failed** (1215 subtests, 1025 s). Bandit clean; migration `ai 0015` rehearsed forward, back and forward.
- Open: AI‑PRV‑9, a check with a real key of each provider (owner). Tasks: DEVELOPMENT_TASKS "AI‑PRV".

## Owner decisions (2026-12-14, master session 16)
- **KI‑163:** erasing a person removes the address and request details from their security events; no retention period.

## Owner decisions (2026-12-12, master session 10)
- Both apps in Docker, deployed by the owner; role‑less admins → `super_admin` by migration, then the fallback goes (ADR‑107); no provider credentials yet; off‑host backups to Cloudinary (ADR‑108).

## Owner decisions (2026-12-11, master audit)
- **KI‑145, KI‑146** fixed as proposed (ADR‑100); legacy frontend pages retired where `/w` replaces them; master tracking stays in the workspace root `docs/` (unversioned).

## Owner decisions (2026-12-02, session 46)
- Close all P0–P2 frontend gaps that need no owner input (skip Future items); personal orgs for solo agents with a backfill; plans from env until prices are set; `auth/me/` extended; membership‑first scoping with `X-Organization-ID`; send‑message 409/502 with Idempotency‑Key; WhatsApp config owner/admin only (overrides s5); schema public on staging only; managers edit agent routing fields; verification requests de‑duplicated (ADR‑091).

## Owner decision (2026-12-01, session 45)
- Finish all non-owner backend work; Claude acts as the domain reviewer for packs, Arabic sheet and eval cases, recorded as an AI specialist review (not a legal sign-off).

## Owner decisions (2026-11-30, round 6, used in session 44)
- Launch PK, AE, GB, US, CA; Gemini OCR; OSM POIs; FCM + .ics; ECB FX; Stripe (PK by invoice); manual KYC; Google Maps; resend ≤ 1 h; consented personalisation; static market facts removed; market moderators (ADR‑089).

## Owner decisions (2026-11-30, session 43, round 5)
- **T‑5014:** permit + BRN + ORN required for AE publish (format-checked, per-market flag, off until launch). **T‑5015:** AE rents per year with cheques and a cheque filter. **T‑5013b:** Arabic reviewer and paid eval runs approved. **UAE:** aim at staging readiness, no launch date.

## Owner decisions (2026-11-30, session 42→43)
- **Sizing:** Postgres and gunicorn from `.env`, no default size. **KI‑140:** agent and org developers must send the seller code. **KI‑141:** pypdf for PDF knowledge. **KI‑142:** org FAQ contacts stay unmasked. **KI‑101:** blacklist detail for staff and the listing's org only. **M5:** started.

## Owner decisions (2026-11-30, session 40)
- **KI‑136:** org **owners and admins** manage all organization listings. **KI‑112:** self-service deletion in **every market**. **KI‑127:** off-host backups to an **S3-compatible bucket**. **T‑4040:** **Gemini embeddings + pgvector**.
- **KI‑058:** malware scanning with a **self-hosted ClamAV container**. **KI‑134:** an empty search shows **newest first**. **KI‑055:** listing edits follow **`can_manage`** (org admins: KI‑136, still open).

## Owner decisions (2026-11-30)
- **KI‑132:** option **A**: gunicorn gthread for HTTP, a daphne container for `/ws/`, routed by the proxy.
- **T‑6050:** **RPO 24 h, RTO 4 h.** WAL archiving is documented only.

## Owner decisions (2026-11-25, deploys)
- **Deploys:** Docker over SSH for staging and production. **Approval:** required reviewers on the GitHub `production` environment.

## Owner decisions (2026-11-25)
- **KI‑108:** alerts by **email**. **KI‑109:** **self-hosted Docker** monitoring stack, deployable anywhere. **KI‑085:** **any signed-in person** may export. **KI‑105:** 30-day SLA kept; **delete Cloudinary PDFs** on erasure.

## Owner decisions (2026-11-23)
- **T‑1032b:** staged like T‑1070g (b‑1 now, drops in a later release behind the reconcile gate); `Agent.organization` kept as a derived primary‑org pointer.
- **T‑1070g approved.** It ships one release after the current changes: drop `area_marla`/`area_unit`/`area_sqm`, the `property_type` column and `prop_fts_gin`.
- **Money stays in major units;** no minor‑unit conversion.
- **Geo infrastructure:** neither PostGIS nor a Google key exists yet. Build and test against a local PostGIS container with the Google client mocked; geocoding stays behind a flag that defaults to off.
- **Branding:** user‑facing text says **RealTron**.
- **T‑1060:** geocoding vendor **Google Maps Geocoding**; PostGIS required in every environment.
- **T‑1033 / KI‑032:** PII masking becomes a **per‑endpoint allow‑list**. Structured contact fields are allowed on lead/agent create, profile PATCH and member invite. Free‑text fields stay masked everywhere.
- **KI‑050:** `save()` **re‑derives `market` when `country` changes**.

## Owner decisions (2026-11-21)
- **No commits by the agent.**
- **Approved:** encryption (T‑0010), artifact removal (T‑0011), CI deploy‑job fixes (KI‑008).

## Open questions (non‑blocking)
- GitHub Actions has not run the updated workflow (no push).
- T‑1060a (location tree) is done and needs no new infrastructure. Before T‑1060b/c are deployed, the operator must provide PostGIS in every DB and `GOOGLE_MAPS_API_KEY`.
- Meta: re‑submit the OTP template body with the RealTron name.

## Operator actions before deploying these changes
- **Session 41** (checklist §80): migration **`escrow 0009`** (rolling-safe; needs a stable `FIELD_HASH_KEY`). New org knowledge API `/api/v1/ai/knowledge/` (Gemini embedding calls per upload, rate-limited). The legacy listing API hides contacts in private sellers' text. Deal locks refuse sandbox, expired and inactive-market listings. `check_release` warns on an empty `CLAMAV_HOST`.
- **Session 40** (checklist §76, §77, §78): org admins gain listing rights; deletion opens everywhere; set up the S3 backup bucket (§78). migration **`properties 0052`** (concurrent index; run it on a direct DB connection). Empty searches are now newest first, and both search responses gain `sort`. The staged contract migrations are renamed 0053/0054. §76: A new `clamav` container (up to 2 GB RAM) starts with web and the workers. Do not set `CLAMAV_HOST` in `.env`. PDFs are refused while clamd is down (fail closed). WhatsApp images are re-encoded before OCR. Listing photos sent over WhatsApp are sanitised (`sanitize_images` for older rows). The listing agent may now PATCH their listings.
- **Session 39** (checklist §75): no migration. **Add the proxy rule `/ws/` → `WS_PORT` (8001) before deploying**, or WebSockets break. `web` becomes gunicorn 2×8, and a new `ws` service is added. Reload Prometheus (`ws:8000` target). Redis is recreated with `volatile-lru`. API (additive): `platform_only_keys`; `true` for `feature_deal_lock` on org config → 400.
- **Session 37** (checklist §73): no migration. CI's bandit step fails on medium findings; audit PDFs read the logo from storage; run `scan_plaintext` once per server.
- **Session 36** (checklist §72): no migration. **The deploy now runs `check_release` and stops on a FAIL.** Set `ENVIRONMENT=production`/`staging` and run the check once on each server first.
- **Session 35** (checklist §69, §70): no migration; alerts skip copies of announced properties; ~35 refusals gain `detail` and specific `error_info.code`; `SEARCH_COLLAPSE_DUPLICATES` (default on); search hits gain `also_listed`/`also_listed_count`, `total` counts properties.
- **Session 34** (checklist §61–§68): migrations `leads 0026`, `0027`, `0028` `ai 0011`, `ai 0012`, `leads 0029` and `properties 0051` (then `manage.py backfill_contact_messages` until `--check` prints `pending=0`) (additive; `0027` creates the view `unified_messages` and links old contact rows); bulk/manual assign now refuse agents outside the lead's organization; later migrations touching the viewed columns must re-create the view.
- **Session 33** (checklist §56, §57): migrations `properties 0050` (additive) and `ai 0009` (choices only); staged contract migrations are now `0051`/`0052`; new prompts `listing.describe`/`listing.extract` (paid calls, `LISTING_ASSISTANT_RATE`); migration `core 0004` (audit trail, §58), fixed `AUDIT_CHAIN_KEY`, beat `verify-audit-chain`; migration `ai 0010` and model prices entered (§59); migration `leads 0025` (§60).
- **Session 32** (checklist §55): migration `leads 0024` (additive); restart celery beat for `lead-task-reminders`.
- **Session 31:** no migration. **Image rebuild:** `sentence-transformers` and `numpy` removed (torch no longer installed). Prompt `agent.system` is v10 (new viewing tools). Visit reminders now say "reply here" while `feature_talk_to_agent` is on. Run the staging E2E with the new move/cancel steps.
- **Session 30** (checklist §54): no migration. Set up servers and GitHub environments; add `localhost` to `ALLOWED_HOSTS`; check uploads and PDFs on staging after the dependency upgrades.
- **Session 29** (checklist §53): no migration. Reload the Prometheus rules; set a fixed `FIELD_HASH_KEY`; name the on-call, privacy owner and AI-stop roles in the runbooks.
- **Session 28** (checklist §52): no migration. Deploy `docker/docker-compose.monitoring.yml` with `.env.monitoring` and `ops/secrets/`; set `PROMETHEUS_METRICS_TOKEN` on the app; Cloudinary credentials on the erasure worker.
- **Session 27** (checklist §51): migrations `notifications 0005` (additive) and `0006` (concurrent index; direct DB connection). Scrape the workers on :9808, keep 35 days, choose an alert receiver.
- **Session 26** (checklist §50): **migrations that encrypt data; back up first.**
- **Session 25** (checklist §49): no migration; some API answers hide more.
- **Session 24** (checklist §48): no migration; provider callbacks behave differently.
- **Session 23** (checklist §47): no migration; the worker command now names every queue.
- **Session 22** (checklist §46): migration `enquiries 0002` (additive).
- **Session 21** (checklist §45): no migration. Prompt versions changed; review organization listings flagged `assistant_instructions`.
- **Session 20** (checklist §44): migration `ai 0008` (additive). Name who may stop the assistant.

See **[GO_LIVE_CHECKLIST](GO_LIVE_CHECKLIST.md)**: DB backup, `FIELD_ENCRYPTION_KEYS`, config‑row check. Summary:
- **Session 10** (checklist §32–§43): migrations `ai 0004`–`0007`, `conversations 0001`–`0002` (additive). Enter `ModelPrice` rows. Behaviour: agent hand‑off and audit requests now always ask for YES.
- **Session 9, continued** (checklist §18–§20): `properties 0035`–`0037` (stored search document; run before new pods serve), `organizations 0027` (invites). **API change:** member invites are now pending until accepted, so the frontend needs an accept flow. PII masking now uses per‑field rules on agent registration and member invites.
- **Session 9** (checklist §16, §17): migrations `properties 0031`–`0034` (taxonomy and amenities; `0034` builds its index concurrently, so run it on a direct DB connection) and `markets 0003`/`0004` (attribute schemas). Run `sync_listing_taxonomy` after rollout. **Behaviour change:** PK/AE/GB listing writes that send `attributes` now reject unknown keys and invalid values. Check the existing non‑empty `attributes` first (§17).
- **Session 8** (checklist §11 and **§12 UTC switch**): no migrations. Restart celery beat after deploy and review the periodic‑task rows (§12). **New: migrations `properties.0025`–`0028` (§13, §14), additive, rolling‑safe; run `sync_listing_size` after rollout (§14); `0029`/`0030` price history (§15).**
  - New member role‑change and ownership‑transfer endpoints; every member change is audited.
  - Alerts, reminders, escrow notices and the audit companion text now go through the outbox, so the `relay-outbox` beat job and an outbox worker must be running.
  - Listing prices are shown in the listing's own currency (KI‑044), and the seller deal‑lock code is sent only after AML screening (KI‑043).
- **Session 7** adds `markets 0001/0002` (seed), `properties 0023/0024` and `organizations 0025/0026` (`market` column + backfill). Run `market_backfill_report` afterwards. `DEFAULT_MARKET` (default `PK`) now drives model defaults. Org‑admin checks are now membership‑based and the members API refuses owner grants; run `reconcile_memberships` first. See checklist §10.
- **Session 6** adds `properties 0021` (`CREATE EXTENSION pg_trgm`) and `properties 0022` (non‑atomic, 4 × `CREATE INDEX CONCURRENTLY`; run off‑peak on a direct DB connection). `?search=` semantics changed (prefix match, no stemming); see checklist §9. New dependency `drf-spectacular` (image rebuild) and optional `OPENAPI_SCHEMA_PUBLIC`. Every response now has an `X-Request-ID` header, and `/api/` JSON errors gain `error_info` + `request_id` (additive). Session 6 also adds `core 0003` (idempotency table) and the beat job `purge-idempotency-records`.
- Session 4 adds `users 0013` (OTP hashing) and the worker command `replay_whatsapp_dead_letters`; see checklist §6.
- **Session 5 makes outbound WhatsApp actually work (KI‑033).** OTPs, notifications and alerts were never delivered before. Expect a jump in outbound volume; see checklist §8. Session 5 also adds `core 0002` (outbox) and the beat jobs `relay-outbox`/`purge-outbox`.
- Session 5 adds `organizations 0024` (membership backfill) and `reconcile_memberships`. Review `orphan_agent` rows by hand: ex‑team agents may still have org access. See checklist §7.
- Run migrations: `properties 0020`, `leads 0019` and `whatsapp 0011` are data backfills of `is_sandbox` only. Rows are not created or deleted, and the reverse is a no‑op.
- Check the `system_config` table. Any existing row overrides the new safe defaults: `scraper_search_enabled`, `feature_deal_lock`, `semantic_cache_enabled`.
- Expect platform demo listings and other orgs' sandbox listings to disappear from consumer search (intended, ADR‑002).
- WhatsApp listing and agent hand‑off now ask the user to reply **YES** before acting (ADR‑005).
