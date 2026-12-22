# Backend Remediation Log — QA engagement

Root cause and evidence per item: BUG_TRACKER.md. Every fix has a regression test in `tests/test_qa_auth_hardening.py` that fails on the old code (QA‑BE‑002: weaker evidence, see tracker).

| Date | ID | Files | Change |
|---|---|---|---|
| 2026‑12‑15 | QA‑BE‑001 | `apps/core/throttles.py` | OTP throttle keys use the serializers' phone normalisation; body fields read only from a mapping |
| 2026‑12‑15 | QA‑BE‑002 | `apps/users/services.py`, `apps/users/models.py` | OTP attempt spent and single use claimed in conditional UPDATEs; `OTPCode.MAX_ATTEMPTS` |
| 2026‑12‑15 | QA‑BE‑003 | `apps/users/views.py` | Reset‑confirm refuses deactivated accounts (403, no password change, no session) |
| 2026‑12‑15 | QA‑BE‑004 | `apps/whatsapp/views.py` | Webhook: malformed payload shape → 400 before the signature check |
| 2026‑12‑15 | QA‑BE‑005 | `apps/core/parsers.py` (new), `config/settings/base.py`, `apps/organizations/views.py` | `ObjectJSONParser`: non‑object JSON body → 400 |
| 2026‑12‑15 | QA‑BE‑006 | `requirements/base.txt` | Django 5.2.17 → 5.2.20 (9 CVEs) |
| 2026‑12‑15 | QA‑BE‑007 | `apps/core/query_params.py` | Integer params bounded to bigint; `offset` ≤ 10⁹ |
| 2026‑12‑15 | QA‑BE‑008 | `apps/core/middleware.py`, `apps/security/exception_handler.py`, `config/settings/base.py` | `NulByteMiddleware`; Django `ValidationError` → 400 |
| 2026‑12‑15 | QA‑BE‑009 | `apps/core/body.py` (new); agents, billing, campaigns, compliance, notifications, verification views; `apps/users/mfa.py` | Typed body reads (`text()`, `uuid_list()`) |
| 2026‑12‑15 | (tooling) | `scripts/qa/api_fuzz.sh`, `api_fuzz.py`, `fuzz_mint.py`, `fuzz_settings.py` | Repeatable API fuzz on a throw‑away stack |
| 2026‑12‑15 | QA‑BE‑010 | `apps/billing/stripe_service.py` | Subscription status decides the plan: active/trialing grant; canceled/unpaid/incomplete_expired/paused → trial; incomplete/past_due recorded only |
| 2026‑12‑15 | QA‑BE‑011 | `apps/billing/stripe_service.py`, `apps/billing/views.py` | Checkout activates only paid sessions; `checkout.session.async_payment_succeeded` handled |
| 2026‑12‑15 | QA‑BE‑012 | `apps/billing/gateway.py` | Safepay / bSecure payment sets a one‑month end (extends from the current end); existing expiry task lapses it |
| 2026‑12‑15 | QA‑BE‑013 | `apps/billing/stripe_service.py` | Plan from the subscription's price; an ended non‑current subscription leaves the org's plan |
| 2026‑12‑15 | QA‑BE‑014 | `apps/escrow/models.py`, `apps/payments/views.py`, `apps/payments/services.py` | `EscrowDeal.claim_lock()`: one conditional write; duplicate deliveries send nothing |
| 2026‑12‑15 | (test) | `tests/test_qa_billing.py` (new, 12 tests); `tests/test_form_masking.py` | Stripe fixture now carries `payment_status: paid`, as real sessions do |
| 2026‑12‑15 | QA‑BE‑015 | `apps/reports/exports.py` | Export right checked again at download, for the report's organization |
| 2026‑12‑15 | QA‑BE‑016 | `apps/compliance/views.py` | Compliance CSVs neutralise formulas; `no-store` |
| 2026‑12‑15 | QA‑BE‑017 | `apps/reports/tasks.py` | Monthly report PDF path gets a random part |
| 2026‑12‑15 | (CI) | `.github/workflows/e2e.yml`, `scripts/qa/api_fuzz.py` | Manual e2e workflow also runs the API fuzz; the one designed 502 is excused by name |
| 2026‑12‑15 | QA‑BE‑018 | `apps/core/private_files.py` (new); reports tasks / views; audit gateway / tasks; `apps/compliance/cloud_files.py` | Confidential PDFs private; signed links 1 h / 5 min / 30 days; no file link in "report ready"; erasure deletes private files (owner decision) |
| 2026‑12‑15 | QA‑BE‑019 | `apps/ai/tools.py`, `apps/audit/views.py`, `apps/audit/openapi.py` (+ web `openapi/openapi.yaml`, generated `audit.ts`) | AI audit PDF stored privately with a 30‑day signed link; download answers the file |
| 2026‑12‑15 | QA‑BE‑020 | `apps/whatsapp/media_services.py`, `apps/whatsapp/views.py`, `apps/core/private_files.py` | Client media private; 1 h signed links in the thread API (owner decision) |
| 2026‑12‑15 | QA‑BE‑021 | `apps/verification/certificate.py` | Unnamed reviewer shown by role, not phone, on the public certificate |
| 2026‑12‑15 | QA‑BE‑022 | `apps/verification/views.py` | Document scans: admins need the verification desk role, as for the queue |
| 2026‑12‑15 | QA‑BE‑023 | `apps/core/permissions.py`, `apps/properties/views.py` | Listing delete/create/photos: listing staff only, was any admin |
| 2026‑12‑15 | QA‑BE‑024 | `apps/organizations/views.py`, `apps/organizations/membership.py` | Ownership transfer: super/ops only; `actor_role` counts only them as platform admins |
| 2026‑12‑15 | QA‑BE‑025 | `apps/properties/serializers.py` | Listing private fields: listing staff, owner, the listing's organization |
| 2026‑12‑15 | QA‑BE‑026 | `apps/agents/views.py`, `apps/properties/views.py`, `apps/marketplace/views.py` | Agent figures, verification requests, marketplace by sub‑role |
| 2026‑12‑16 | QA‑BE‑027 | `apps/core/scope.py`, `apps/escrow/views.py`, `apps/properties/views.py`, `apps/whatsapp/control.py` | Developer accounts act with their membership role; escrow and verification requests by owner/org admin |
| 2026‑12‑16 | QA‑BE‑028 | `apps/core/log_filters.py`, `config/settings/base.py`, `apps/whatsapp/router.py` | Phone numbers and emails masked in every log line and Sentry event; no message text in logs |

| 2026‑12‑16 | QA‑BE‑029 | `apps/whatsapp/middleware.py`, `apps/whatsapp/consumers.py`, `tests/test_owner_decisions.py` | Socket handshake applies the HTTP sign‑in rules (active, not signed out, second factor, no link token); agent‑room chat events and connect list by `visible_sessions` for the room's organization; open sockets re‑checked every 30 s (4003) |
| 2026‑12‑16 | QA‑BE‑030 | `apps/agents/views.py` | `AgentOrgSerializer` for organization staff on `agents/` and `agents/{id}/`: no identity numbers; organization, employment, rating, verification and registration status read only (schema unchanged) |
| 2026‑12‑16 | QA‑BE‑031 | `apps/properties/views.py`, `apps/organizations/external_api.py` | `save_new_listing()` / `_check_trial_limit()` shared by the listing API and the API‑key inventory push (review markets, publication and expiry, trial cap under a row lock, location link, scoring) |
| 2026‑12‑16 | QA‑BE‑032 | `config/settings/base.py` | Test, e2e and fuzz settings no longer read `.env` |
| 2026‑12‑16 | QA‑BE‑033 | `apps/campaigns/tasks.py`, `apps/campaigns/campaign_manager.py`, `apps/campaigns/views.py` | Scheduled dispatch moves SCHEDULED → SENDING in one conditional write; each recipient claimed PENDING → SENT before sending (429 returns it to PENDING); cancel conditional |
| 2026‑12‑16 | QA‑BE‑034 | `apps/verification/certificate.py`, `apps/reports/tasks.py`, `apps/audit/pdf.py` | Stored and computed text escaped before reportlab `Paragraph` |
| 2026‑12‑16 | QA‑BE‑035 | `apps/core/log_filters.py`, `config/settings/base.py`, `apps/whatsapp/tasks.py`, `apps/whatsapp/router.py` | `sentry_privacy_options()`: no frame locals, every event string masked, breadcrumbs masked; no message text in two log lines |
| 2026‑12‑16 | QA‑BE‑036 | `apps/core/client_ip.py` (new), `config/settings/base.py`, `config/settings/prod.py`, `apps/security/throttles.py`, `apps/security/middleware.py`, `apps/security/exception_handler.py`, `apps/core/models.py` | `NUM_PROXIES` (0 default, 1 in production); one client‑address helper for throttles, IP block, audit and sessions |
| 2026‑12‑16 | (hardening) | `apps/inventory/webhook_pipeline.py` | Inbound inventory webhook (no route) refuses a connection without a secret |
| 2026‑12‑16 | (test) | `tests/test_qa_background_jobs.py` (new, 18 tests) | Regression tests for QA‑BE‑033…036 and the webhook hardening |
| 2026‑12‑16 | QA‑BE‑037 | `apps/users/views.py` (+ web `src/lib/api/interceptors.ts`) | Refresh token replaced by a concurrent rotation of a live session within 60 s → 401 `auth.refresh_superseded`, no cookie change, nothing issued; the web client replays |
| 2026‑12‑16 | QA‑BE‑038 | `apps/security/exception_handler.py` | Address block fed only by forged / tampered JWTs (signature re‑checked with expiry ignored) and wrong API keys; no longer by lapsed cookies, expired genuine tokens, session states or permission / CSRF refusals |
| 2026‑12‑16 | QA‑BE‑039 | `apps/users/admin_mfa.py` | Django admin sign‑in: 10 failures per account, 30 per address in 15 min; at the limit refused before the password check |
| 2026‑12‑16 | (test) | `tests/test_qa_session_refresh.py` (7), `tests/test_qa_auth_block.py` (9), `tests/test_qa_admin_login.py` (5) | Regression tests for QA‑BE‑037…039 |
| 2026‑12‑16 | QA‑BE‑040 | `apps/security/threat_detection.py`, `tests/test_mfa.py` | SQL patterns replaced by high‑confidence signatures (UNION SELECT, quoted tautology, quote + stacked statement / trailing comment, time delays incl. `pg_sleep`, catalogue names); password / secret fields not scanned |
| 2026‑12‑16 | QA‑BE‑041 | `apps/core/middleware.py`, `config/settings/base.py` | `ApiNoStoreMiddleware`: `private, no-store` on `/api/` answers without their own policy |
| 2026‑12‑16 | (test) | `tests/test_qa_threat_detection.py` (7), `tests/test_qa_cache_headers.py` (3) | Regression tests for QA‑BE‑040 / 041 |
| 2026‑12‑16 | QA‑BE‑042 | `apps/properties/migrations/0053_arabic_search_fold.py` | `# nosec B608` with reason on the backfill query (constants only); CI Bandit gate passes |
| 2026‑12‑16 | (drill) | isolated `pakpropai-e2e` stack | Redis and Postgres each stopped and restarted: API, workers recover with no manual step; journey 94/94 after each; lost report reproduced (stays pending) |
| 2026‑12‑16 | QA‑BE‑043 | `apps/reports/tasks.py`, `apps/campaigns/tasks.py`, `apps/campaigns/views.py`, `apps/verification/tasks.py`, `config/settings/base.py` | Beat sweeps `redrive_stalled_reports`, `redrive_stalled_campaigns`, `redrive_missing_certificates`; report task claims `pending → generating`; campaign `updated_at` heartbeat |
| 2026‑12‑16 | QA‑BE‑044 | `apps/core/throttles.py`, `apps/core/views.py`, `config/settings/base.py` | `/health/`: own `health` limit (600/min, `HEALTH_RATE`), fails open without Redis → 503 naming Redis |
| 2026‑12‑16 | (test) | `tests/test_qa_redrive.py` (13), `tests/test_qa_health.py` (4) | Regression tests for QA‑BE‑043 / 044 |
| 2026‑12‑16 | (runbook) | `docs/runbooks/redis-postgres-outage.md` (new), `docs/runbooks/README.md` | Redis / Postgres outage: confirm, mitigate, what comes back by itself, what to ask people to repeat |
| 2026‑12‑22 | QA‑BE‑045 | `apps/core/outbound.py`, `apps/ai/backends/wire.py`, `errors.py`, `apps/ai/providers.py`, `apps/ai/llm.py`, `config/settings/base.py`, `.env.example`; web: OpenAPI, client, `ai-provider-api.ts`, messages | Wall‑clock limit, operation limit, slots in web processes, `busy` code |
| 2026‑12‑22 | QA‑BE‑046, 047 | `apps/billing/manual.py`, `apps/organizations/membership.py` | Organization lock around first invoice request and seat count |
| 2026‑12‑22 | QA‑BE‑048 | `config/settings/base.py` | Only named settings read `.env` |
| 2026‑12‑22 | QA‑BE‑050 | `apps/properties/serializers.py` | One lookup per person in the listing history |
| 2026‑12‑22 | (test) | `tests/test_qa_own_provider_limits.py` (10), `tests/test_qa_dotenv_guard.py` (2) | Regression tests |
| 2026‑12‑22 | QA‑BE‑051 | `apps/ai/worker_room.py` (new), `apps/ai/providers.py`, `apps/whatsapp/tasks.py`, `config/settings/base.py`, `.env.example` | Worker slots; messages wait in the queue |
| 2026‑12‑22 | QA‑BE‑052 | `apps/agents/views.py`, `openapi.py`; web: OpenAPI, client, `src/lib/api.ts` | `POST agents/team/` retired (410) |
| 2026‑12‑22 | QA‑BE‑053 | `apps/properties/views.py`, `apps/organizations/external_api.py`, `membership.py`, `apps/agents/applications.py` | Organization lock around the trial cap and approval |
| 2026‑12‑22 | QA‑BE‑054, 055 | `apps/leads/list_filters.py`, `serializers.py`, `apps/marketplace/views.py` | Constant queries; fixed order |
| 2026‑12‑22 | (test) | `tests/test_qa_worker_room.py` (10), `tests/test_qa_list_queries.py` (2), `test_membership_consolidation.py` (now expects 410) | Regression tests |
| 2026‑12‑22 | QA‑BE‑056 | `apps/billing/views.py`, `stripe_service.py` | Stripe event and its effects in one transaction |
| 2026‑12‑22 | QA‑BE‑057 | `apps/whatsapp/tasks.py`, `provisioning_views.py`, `config/settings/base.py` | Saved request, sweep every 15 min, "failed" after the last try |
| 2026‑12‑22 | QA‑BE‑058 | `apps/verification/views.py` | Decision and notice saved together; bulk reject row by row under a lock |
| 2026‑12‑22 | QA‑BE‑059 | `config/settings/base.py`, `apps/whatsapp/`, `apps/campaigns/campaign_manager.py` | One Meta address, v25.0 |
| 2026‑12‑22 | QA‑BE‑060 | `apps/leads/privacy.py`, `scope.py`, `views.py`; `apps/organizations/`; `apps/marketplace/views.py`; `apps/voice/views.py`; `apps/verification/serializers.py`; `apps/whatsapp/control.py`, `views.py`; `apps/properties/serializers.py` | Constant queries; photo without a file |
| 2026‑12‑22 | (test) | `tests/test_qa_paid_and_queued.py` (9), `tests/test_qa_list_queries.py` (10); four existing tests adapted to queueing after the save | Regression tests |
| 2026‑12‑22 | QA‑BE‑061 | `apps/leads/` (`scope.py`, `assignment.py`, `pipeline.py`, `signals.py`), `apps/enquiries/services.py`, `apps/viewings/services.py`, `apps/organizations/membership.py`, `apps/compliance/erasure.py` | Membership decides without the header too; leads, tasks, viewings and listings handed over when someone leaves |
| 2026‑12‑22 | QA‑BE‑062, 063 | `apps/whatsapp/media_services.py`, `tasks.py`, `inbound_resilience.py` | Organization's own token, normalised type; retries, late acknowledgement, dead‑letter list |
| 2026‑12‑22 | QA‑BE‑064, 065 | `apps/whatsapp/router.py`, `apps/leads/views.py` | Refused text logged to the conversation; viewing status re‑read under a lock |
| 2026‑12‑22 | QA‑BE‑066, 067 | `apps/whatsapp/resend.py`, `apps/leads/messaging.py` | Number before buffer, one failure does not stop the rest; key claimed before the send |
| 2026‑12‑22 | (test) | `tests/test_qa_former_members.py` (15), `tests/test_qa_whatsapp_media.py` (10), `tests/test_qa_message_sends.py` (5) | Regression tests |
