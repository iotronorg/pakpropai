# Implementation Log

## 2026-11-21 — Session 2

### T‑0002 Test environment + baseline
- Added `scripts/dev/test.sh` (Docker, throwaway PG/Redis; ADR‑001).
- Added root `conftest.py` that clears the cache before each test (ADR‑007).
- `tests/test_compliance.py::test_export_endpoint_queues_task` now asserts the task is enqueued instead of calling Cloudinary.

### T‑0003 CI (partial)
- `.github/workflows/ci.yml` `security`/`test` jobs:
  - removed `working-directory: pakpropai`;
  - fixed the pip cache path;
  - branches `main` + `development` (was `develop`).
- `apps/inventory/sync_engine.py`: `md5(..., usedforsecurity=False)` clears Bandit B324 HIGH.
- Build/deploy jobs untouched.

### T‑0004 Sandbox integrity (ADR‑002)
- New `apps/organizations/sandbox.py` (`org_is_sandbox`).
- `Property`: `PropertyQuerySet.visible_to()` manager; `derive_is_sandbox()`; the flag is derived on insert.
- `Lead`/`WhatsAppSession.save()` derive on insert when an org is set.
- Migrations: `properties/0020`, `leads/0019`, `whatsapp/0011` backfill the flag (data only, reverse no‑op).
- `visible_to()` is applied in `PropertySearchService._from_db` (`viewer_org` parameter, `SearchParams.viewer_org_id`), the AI `search_properties` tool (`_ctx_org`), `similar_to`/`recommend_for_lead`, and the client `PropertyViewSet` list (client sees live + own).

### T‑0005 Semantic cache (ADR‑003)
- `apps/ai/service.py`: `semantic_cache_scope()`. The lookup now runs after classification. Nothing is stored on guard failure or canned fallback.
- SystemConfig default `semantic_cache_enabled=false`.

### T‑0006 Token accounting (ADR‑004)
- New `apps/ai/usage.py`.
- Recording added in the `gemini.py` (3 calls), `ollama.py` (chat + vision) and `client.py` (`GeminiClient.generate`) backends.
- `service.process` writes real totals to `record_token_usage`, `SlidingWindowTokenBudget` and the agent `AIInteraction` prompt/response tokens.

### T‑0007 Side‑effect guards (ADR‑005/006)
- New `apps/ai/confirmation.py`.
- `_tools_context.set_context(..., message=)` adds a turn id, the current message and an explicit‑request flag.
- Guarded `list_property` and `connect_to_agent`; `agent._handle_agent_request` marks an explicit request.
- **Bug fix:** `list_property` now sets `listing_owner_type='client'` and refuses when there is no user (KI‑021).
- Deal lock:
  - `feature_deal_lock` default `false`;
  - the tool refuses when off;
  - `DealLockInitiateView` returns 403 `feature_disabled`.
- Tests that create deals opt in via `tests/factories.enable_feature()`.

### T‑0008 Scrapers
- `scraper_search_enabled` default `false` (model DEFAULTS + service fallback).
- `live_search_pending` is true only when scraping is on. Removed user‑facing "Zameen/Graana" claims from the search messages, greeting menu and PK prompt.

### T‑0012 Routes/params
- `apps/properties/urls.py`: explicit paths before the router.
- `views._int_param` validation (400); compare `ids` UUID validation.

## 2026-11-21 — Session 3 (owner approved decisions; no commits)

- **T‑0010 encryption (ADR‑008):**
  - New `apps/core/crypto.py`, `apps/core/checks.py` and `apps/core/apps.py` (registers the check).
  - Settings: `FIELD_ENCRYPTION_KEYS`, `FIELD_HASH_KEY`, `FIELD_ENCRYPTION_ALLOW_DERIVED_KEY` (dev).
  - `requirements/base.txt` now declares `cryptography` (already installed transitively).
  - Model fields switched; `OrgWhatsAppConfig.verify_token_hash` + `find_by_verify_token`; webhook uses it plus `compare_digest`.
  - `SystemConfigService` keeps sensitive keys encrypted in the cache.
  - 7 migrations (schema + reversible data).
- **T‑0011:** removed `media/audits/*.pdf`, `ruvector.db`, `agentdb.rvf*` and `.claude-flow/*` from the working tree; `.gitignore` rules added.
- **CI (KI‑008):**
  - Build/deploy contexts set to `.` with `docker/Dockerfile.*`.
  - Smoke‑test working‑dir removed; frontend ECR build and ECS `frontend` service update removed.
  - New `infra/scripts/health_check.py`.
- **T‑0009:** `_tools_search._register_compliance_context`; `service.process` step 5b.
- **T‑0013:**
  - `AUDIT_DISCLAIMER`, `provenance_label()` and benchmark `_tag()` provenance in `apps/audit/services.py`.
  - PDF page‑1 notice and corrected final disclaimer; WhatsApp summary relabelled.
- **T‑0017:** audit tool confirmation guard; the direct route marks an explicit request. **Bug fix:** `PropertyAudit` field names (KI‑026).
- **T‑0015:** `FeatureEnabled` permission; `feature_voice_calls` / `feature_syndication` default off; voice and marketplace views gated.
- **T‑0014/16:** README corrected; `.env.example` keys; `GO_LIVE_CHECKLIST.md`.

## 2026-11-21 — Session 4 (M1 start; no commits)

- **M1 milestone file** `milestones/MILESTONE_01_CORE_FOUNDATION.md` created from PRD Phase 1 (tasks T‑1010…T‑1120, order, dependencies).
- **T‑1010 OTP hashing (ADR‑011):**
  - `apps/users/models.py`: `code` → `code_hash`; `hash_code`, `set_code`, `check_code`.
  - `apps/users/services.py`: `issue()` stores only the hash; `verify()` uses `check_code`.
  - `apps/users/admin.py`: list shows `purpose` instead of the code.
  - Migration `users 0013_otp_code_hash` (hash existing rows → drop column; reverse invalidates).
  - All existing `otp.code` callers (views, agent/org registration) unchanged — they use the instance returned by `issue()`.
- **T‑1020 inbound resilience (ADR‑012):**
  - New `apps/whatsapp/inbound_resilience.py` and `management/commands/replay_whatsapp_dead_letters.py`.
  - `apps/whatsapp/tasks.py`: task is bound, `acks_late`, `max_retries=6`; `_retry_inbound`.
  - `apps/whatsapp/client.py`, `router.py`: side‑effect markers.
  - `apps/whatsapp/views.py`: idempotency key released on dispatch failure.

## 2026-11-21 — Session 5 (M1; no commits)

- **T‑1030 membership consolidation (ADR‑013 phase A):**
  - New `apps/organizations/membership.py`:
    - `ensure_membership`, `deactivate_membership`;
    - `sync_agent_membership`, `sync_owner_membership`;
    - `remove_member`, `primary_membership`;
    - `find_drift`, `repair_drift`.
  - `apps/organizations/signals.py`: `post_init` snapshot plus `post_save` sync for `agents.Agent` (organization/user) and `organizations.Organization` (admin_user). It honours `update_fields` and `raw`, and reads `__dict__` so deferred fields cause no query.
  - `apps/organizations/views.py`:
    - org registration no longer creates the owner row itself (it would duplicate‑key against the hook);
    - members delete → `remove_member()`.
  - `apps/core/permissions.get_user_org` and `apps/whatsapp/middleware._get_org_id` → `primary_membership()`.
  - Migration `organizations 0024_backfill_missing_memberships` (create‑only, reverse no‑op).
  - Command `organizations/management/commands/reconcile_memberships.py` (`--apply`, `--show`, `--fail-on-drift`).
- **KI‑032:** `config/settings/base.py` `PRIVACY_MASK_EXEMPT_PATHS` += `/api/v1/organizations/me/members/`, `/api/v1/agents/register/`.
- **Tests:** new `tests/test_membership_consolidation.py` (25). `tests/test_org_membership.py` and `tests/test_lead_scoring.py` now seed owner rows with `get_or_create`.
- **T‑1021 transactional outbox (ADR‑014):**
  - `apps/core/models.py`: `OutboxMessage`; migration `core 0002_outbox_message`.
  - New `apps/core/outbox.py` (`enqueue`, `dispatch`, `relay_due`, `purge`, `HANDLERS`, `PermanentDeliveryError`) and `apps/core/tasks.py` (`dispatch_outbox_message`, `relay_outbox`, `purge_outbox`).
  - New `apps/notifications/delivery.py`: `enqueue_otp`, `deliver_otp`, `enqueue_notification`, `deliver_notification`.
  - OTP issue sites (`users/views.py` ×2, `organizations/views.py`, `agents/serializers.py`) → `enqueue_otp(otp)`.
  - `notifications/services.notify_user`: the Notification row and outbox row are written in one transaction.
  - `notifications/tasks.py`: `retry_failed_notifications` goes through the outbox; `send_otp_async`/`send_whatsapp_async` are kept as legacy shims.
  - Settings: `OUTBOX_CELERY_QUEUE` (default `default`), routes, beat `relay-outbox` (30 s) and `purge-outbox` (daily). `.env.example` documents it; the prod compose worker consumes `default,outbound`; the dev compose worker adds `outbound`.
- **KI‑033:** `WhatsAppClient.<method>(…)` → `get_wa_client(org).<method>(…)` in:
  - `leads/views.py`, `leads/signals.py`;
  - `verification/signals.py`;
  - `properties/tasks.py` (×2);
  - `escrow/tasks.py` (×3, via the `_wa(deal)` helper), `escrow/views.py`;
  - `notifications/services.py` (×2), `notifications/tasks.py` (×2).

  The `[OTP FALLBACK]` code logging was removed.
- **Tests:**
  - New `tests/test_outbox.py` (26).
  - Updated to outbox semantics: `test_celery_tasks.py` (2), `test_otp_hashing.py` (1), `test_service_layer.py` (1), `test_org_registration.py` (1).
  - Flaky `test_api_key_security.py::test_raw_token_not_stored` fixed (KI‑034).

## 2026-11-21 — Session 6 (M1; no commits)

- **T‑1100 search indexes (ADR‑015):**
  - New `apps/properties/text_search.py`: `SEARCH_CONFIG`, `SEARCH_FIELDS`, `search_vector()`, `build_prefix_tsquery()`, `apply_text_search()` (ref‑number exact path, sanitised prefix tsquery, `@@` filter + `ts_rank` ordering).
  - `apps/properties/models.py`: 4 new `Meta.indexes` (`prop_fts_gin`, `prop_city_trgm`, `prop_location_trgm`, `prop_active_rank_idx`).
  - Migrations `properties 0021_pg_trgm_extension` (extension kept on reverse) and `0022_search_indexes` (non‑atomic, `AddIndexConcurrently` ×4).
  - `apps/properties/views.py`: `?search=` → `apply_text_search` (was an unindexable `rank >= 0.01` filter).
  - `config/settings/base.py`: `django.contrib.postgres` in `INSTALLED_APPS`.
  - `GO_LIVE_CHECKLIST.md` §9.
- **Tests:** new `tests/test_search_indexes.py` (28).
- **T‑1090a OpenAPI (ADR‑016):**
  - `requirements/base.txt`: `drf-spectacular==0.29.0`.
  - `config/settings/base.py`: `drf_spectacular` app, `DEFAULT_SCHEMA_CLASS`, `SPECTACULAR_SETTINGS`, `OPENAPI_SCHEMA_PUBLIC`.
  - New `apps/core/openapi.py` (auth extensions, `SchemaAccessPermission`), imported in `CoreConfig.ready()`.
  - `config/urls.py`: `api/v1/schema/`.
  - `.github/workflows/ci.yml`: generate + validate + upload `openapi-schema` artefact.
  - `.env.example`: `OPENAPI_SCHEMA_PUBLIC`; `.gitignore`: `/openapi.yaml`.
- **Tests:** new `tests/test_openapi_schema.py` (11).
- **T‑1090b request id + error envelope (ADR‑017):**
  - `apps/core/middleware.py`: `RequestIdMiddleware`.
  - `apps/core/context.py`: `set_request_id`/`get_request_id`.
  - `apps/core/log_filters.py`: `record.request_id`.
  - New `apps/core/errors.py`: `attach_envelope`, `ErrorEnvelopeMiddleware`, `page_not_found`, `server_error`, `status_code_name`.
  - `apps/security/exception_handler.py`: auth‑failure logic moved to `_record_auth_failure`; the envelope is attached for every handled exception.
  - `config/settings/base.py`: both middlewares at the top of `MIDDLEWARE`, `request_id` in both log formats, `CORS_ALLOW_HEADERS`/`CORS_EXPOSE_HEADERS`, `ErrorEnvelope` schema component.
  - `config/urls.py`: `handler404`/`handler500`.
- **Tests:** new `tests/test_error_envelope.py` (20); `tests/test_openapi_schema.py` +1.
- **T‑1090c query‑param validation:**
  - New `apps/core/query_params.py`.
  - Replaced casts in `core/views.py` (audit log), `security/views.py` (chain verify, capped at 10 000), `observability/views.py` (hours 1–720), `verification/views.py` (fraud alerts), `notifications/views.py`, `whatsapp/views.py` ×2, `reports/bi_views.py` (top_n).
  - `properties/views.py`: `_int_param` removed in favour of the shared helpers; enum validation; price‑range check; `min_score` ≤ 100; `ref_no` exact (KI‑036); `@extend_schema_view` documents the list params.
- **Tests:** new `tests/test_query_param_validation.py` (18). `tests/test_verification_input.py::test_bad_limit_returns_400` now asserts the standard field error.
- **T‑1090d Idempotency‑Key (ADR‑018):**
  - `apps/core/models.py`: `IdempotencyRecord`; migration `core 0003_idempotency_record`.
  - New `apps/core/idempotency.py` (`idempotent`, `IDEMPOTENCY_PARAMETER`, `purge_expired`).
  - `apps/core/tasks.py`: `purge_idempotency_records`.
  - `@idempotent` + OpenAPI header on `leads/views.py` (`LeadViewSet.create`, `AppointmentViewSet.create`, both new thin overrides), `payments/views.py` (`CreateCheckoutView.post`, `SEPAPaymentView.post`) and `escrow/views.py` (`DealLockInitiateView.post`).
  - Settings: beat `purge-idempotency-records`, `IDEMPOTENCY_TTL_HOURS`, CORS header `idempotency-key`, exposed `Idempotent-Replayed`.
- **Tests:** new `tests/test_idempotency.py` (15).

## 2026-11-21 — Session 7 (M1; no commits)

- **T‑1050a Market entity (ADR‑019):**
  - New `apps/markets/models.py` (`Market`), `services.py` (`get_market`, `registry_info`, `market_code_for_country`, `invalidate`, `default_country/currency/area_unit`), `admin.py`, cache‑invalidation signals in `apps.py`.
  - New migrations: `markets 0001_market`, `0002_seed_markets`.
  - New command `markets/management/commands/market_backfill_report.py`.
  - `registry.py`: `MarketConfig.timezone`, `name`.
  - Literal defaults → callables: `properties`, `organizations`, `leads`, `payments`, `escrow`, `audit` models (state‑only migrations `audit 0012`, `escrow 0008`, `leads 0020`, `payments 0005`).
  - `Property.market` + `Organization.market` (`properties 0023/0024`, `organizations 0025/0026`), derived on create.
  - Settings: `DEFAULT_MARKET`.
- **Tests:** new `tests/test_markets.py` (24).
- **T‑1031a RBAC on memberships (ADR‑020):**
  - `apps/core/permissions.py`: `get_active_membership`, `get_user_org` (membership‑only), `active_org_role`, `_membership_role_by_id`, `_record_foreign_org_selector`; `IsAdminOrOrgAdmin`/`IsOrgAdmin`/`IsOrgMember` rewritten.
  - `apps/core/context.py`: requested‑org context var.
  - `apps/core/middleware.py`: `ActiveOrganizationMiddleware`; `TenantIsolationMiddleware` → `get_user_org`.
  - `apps/security/threat_detection.py`: `X-Organization-ID` removed from the override list.
  - `apps/organizations/views.py` `OrgMembershipView`: grant/removal policy.
  - `apps/users/views.py` `SendOTPView`: purpose whitelist (KI‑030).
  - Settings: middleware entry; CORS `x-organization-id`.
- **Tests:** new `tests/test_permission_matrix.py` (22).
- **T‑1031b legacy readers (ADR‑020 addendum):**
  - `apps/core/permissions.py`: `get_admin_org`, `primary_org`.
  - Switched: organizations (external_api, views), security/middleware, leads (serializers, admin_views), agents/views, compliance (utils, views, tasks, erasure), verification/views, inventory/views, billing (views, permissions), whatsapp (provisioning_views, views), reports/tasks.
  - `config/models.py`: `use_membership_rbac` default removed.
- **Tests:** `tests/test_permission_matrix.py` +4 (`MigratedReadersTest`). `tests/test_report_tasks.py::test_falls_back_to_user_org_when_no_property` modified: it now patches `primary_org` instead of mocking `owned_organization`.

## Session 8 — 2026-11-22
- **T‑1032a membership contract (ADR‑021):**
  - `apps/organizations/membership.py`: `actor_role`, `check_invite`, `invite_member`, `change_role`, `transfer_ownership`; `remove_member(actor=…, request=…)` enforces the owner/org‑admin rules itself. Each operation is atomic together with its `AuditLog` row. New exceptions `MembershipInvalid` (400), `MembershipForbidden` (403), `MembershipConflict` (409). A concurrent duplicate invite returns 409, not 500 (savepoint + `IntegrityError`).
  - `apps/organizations/views.py`: `OrgMembershipView` (GET/POST) + new `OrgMembershipDetailView` (PATCH/DELETE), thin wrappers over the service; new `OrgOwnershipTransferView`.
  - `urls.py`: `me/ownership/transfer/`, `<uuid:pk>/ownership/transfer/`.
  - `serializers.py`: schema‑only serializers for members and transfer; `@extend_schema` on every method.
  - `config/settings/base.py`: `ENUM_NAME_OVERRIDES` for the two `employment_type` choice sets.
  - `tests/test_openapi_schema.py`: budgets lowered 154/32 → 153/28.
- **KI‑040:** `apps/escrow/views.py::_check_high_risk_deal` now uses `AuditLog.log` with real fields; the buyer phone was dropped from the payload.
- **T‑1022a outbox `whatsapp.text` (ADR‑014 addendum):**
  - `apps/notifications/delivery.py`: `enqueue_whatsapp_text`, `deliver_whatsapp_text`.
  - `apps/core/outbox.py`: kind registered; payload is wiped after delivery.
  - Sites switched: `leads/signals.py` (hot lead), `verification/signals.py` (KI‑042), `properties/tasks.py` (listing alerts), `leads/tasks.py` (re‑engagement, stale reminders, appointment reminders; each in one transaction with its marker).
- **Tests:** new `tests/test_membership_contract.py` (37) and `tests/test_outbox_adoption.py` (11). Updated `tests/test_follow_up_automation.py` (13 tests) and `tests/test_celery_tasks.py` (1): they now assert the queued outbox row (key, recipient, org, expiry) instead of a mocked `get_wa_client`. Delivery through the real client is covered in `test_outbox_adoption.py`.
- **T‑1022b:**
  - `apps/escrow/tasks.py` (`_send`; status change and notices in one transaction);
  - `apps/escrow/views.py` (seller notice via the outbox, moved after AML screening — KI‑043; the exception log no longer includes message details);
  - `apps/audit/tasks.py` (companion text);
  - `apps/properties/tasks.py` (scraped follow‑up with `cache_key`; phone removed from the log);
  - `apps/notifications/services.py`: unused `send_whatsapp_message` removed.
  - Tests: `tests/test_outbox_adoption.py` +5.
- **T‑1050b‑1:**
  - `apps/markets/services.py`: helpers.
  - `PropertyResult.currency`; `properties/search.py` (`only('currency')`, `price_formatted` + `currency` in result dicts).
  - Formatting: `ai/_tools_search.py`, `ai/tools.py`, `ai/scoring.py`.
  - Fallbacks: `compliance/compliance_service.py`, `verification/views.py`, `properties/scoring.py`, `ai/service.py`, `ai/_tools_deals.py`, `ai/knowledge.py`, `ai/context.py`, `ai/agent.py`, `escrow/views.py`, `audit/views.py`.
  - Tests: `tests/test_markets.py` +5 and ratchet lowered.
- **T‑1050b‑2:**
  - `apps/markets/pk/__init__.py`: constants.
  - `apps/audit/services.py`: `cur`/`bench_cur`, `market_analysis.benchmark_currency`.
  - `apps/audit/pdf.py`: `_pkr` → `_money` with a `_REPORT_CURRENCY` context var set and reset by both entry points; KI‑046.
  - `apps/ai/tools.py`: PK constants and real currencies in the audit summary.
  - PK constants in `ai/schemas.py`, `properties/financial.py`, `payments/services.py`, `billing/gateway.py`.
  - Market‑neutral defaults in `ai/context.py` and `audit/views.py`.
  - Tests: `tests/test_markets.py` +5; ratchet 27 → 5.
- **T‑1050c (ADR‑022):**
  - `config/settings/base.py`: UTC, 3 crontabs.
  - `apps/markets/services.py`: time‑zone helpers.
  - Messages: `leads/tasks.py` (reminder), `leads/views.py` (appointment notice), `escrow/views.py` (expiry ×2), `verification/certificate.py` (date).
  - Buckets: `reports/views.py` (`_get_trend(tz)`, bot daily trend), `agents/stats.py`, `properties/views.py`, `leads/views.py` + `campaigns/public_views.py` (local day bounds).
  - `reports/tasks.py`: per‑org local month; `now` parameter; local PDF date.
  - Tests: new `tests/test_timezones.py` (10).
- **T‑1070a (ADR‑023):**
  - `apps/properties/models.py`: v2 fields, `Purpose`/`PriceType`, `v2_errors`, purpose index.
  - Migrations `0025_listing_schema_v2_expand` and `0026_property_purpose_index`.
  - `serializers.py`: `ListingV2ValidationMixin`; fields on list/detail/create.
  - `views.py`: filters and OpenAPI params.
  - `search.py`: `purpose_values`, `_scrapers_apply`, purpose/room filters, result fields.
  - `scrapers/base.py`: `PropertyResult` v2 fields; WhatsApp line shows beds, period, rent tag, price on request.
  - `ai/_tools_search.py`: `purpose`/`bedrooms` args, honest live‑pending.
  - `ai/schemas.py`: `bedrooms`, passed to the tool.
  - `ai/service.py`: bedroom regex.
  - Tests: `tests/test_listing_schema_v2.py` (16).
- **T‑1070b (ADR‑023 addendum):**
  - `apps/properties/models.py`: size v2 fields, `from_db` snapshot, `_sync_size`, `size_in`, `size_display`, `update_fields` extension.
  - Migrations 0027 and 0028.
  - New `apps/properties/size_sync.py` and `management/commands/sync_listing_size.py`.
  - `serializers.py`: size fields, deprecated alias help text, conflict check, `size_m2` read‑only.
  - `search.py`: m² band, result `size_value`/`size_unit`.
  - `scrapers/base.py`: DTO size fields + unit display.
  - Other readers: `scoring.py` (marla‑equivalent), `tasks.py` (alert size text), `ai/scoring.py` (prompt area), `whatsapp/copilot_stream.py` (`size_m2`, bedrooms), `seed_data.py`.
  - `config/settings/base.py`: `AreaUnitEnum` override.
  - Tests: `tests/test_size_v2.py` (16).
- **T‑1070c (ADR‑023 addendum):**
  - `apps/properties/models.py`: `PriceHistory`, price snapshot in `from_db`, `_record_price_change`, atomic `save()`, snapshot refresh only for written fields (also for size).
  - New `apps/properties/price_history.py` (context).
  - Migrations 0029 and 0030.
  - `serializers.py`: `PriceHistorySerializer`.
  - `views.py`: `perform_update`, context in `perform_create`, `price_history` action.
  - `admin.py`: `save_model` context.
  - `ai/tools.py`: listing creation context.
  - Tests: new `tests/test_price_history.py` (10); `tests/test_size_v2.py` gained 1 test (17).

## Session 9 — 2026-11-23
- **T‑1070d (ADR‑023 addendum):**
  - New `apps/properties/taxonomy.py`: categories, subtypes, `property_type` ↔ `category` mapping, `subtype_errors`, drift SQL (`count_drift`, `sync_property_type_to_category`), and the amenity helpers (`parse_amenity_keys`, `active_amenity_keys`, `filter_all_amenities`).
  - `apps/properties/models.py`: `Category`, `SUBTYPE_CHOICES`, `category`/`subtype`/`amenities` fields, `(category, is_active)` index, taxonomy snapshot in `from_db`, `_sync_taxonomy`, `update_fields` extension, subtype rule in `v2_errors`. New models `Amenity` and `ListingAmenity`.
  - Migrations `properties.0031` (expand), `0032` (batched backfill), `0033` (seed, 35 amenities, en+ur), `0034` (concurrent index).
  - New command `sync_listing_taxonomy`.
  - `serializers.py`: `AmenityKeysField`, `_merge_taxonomy` (deprecated alias and conflict → 400), `_validate_amenities` (active, market, ≤60), atomic create/update, `AmenitySerializer`.
  - `views.py`: `category`/`subtype`/`amenities` filters (`amenity_keys_param`, ≤10), amenity prefetch (list, mine, recommend, similar), `PropertyTaxonomyView` (`GET properties/taxonomy/`, inline OpenAPI schema). `urls.py`: route added.
  - `search.py`: `SearchParams.amenities`, `resolve_amenities` (unknown keys dropped), `_scrapers_apply(purpose, amenities)`, DB amenity filter + prefetch, `amenities` in results. `scrapers/base.py`: `PropertyResult.amenities`.
  - `ai/_tools_search.py`: `amenities` tool argument; `ai/schemas.py`: `PropertySearchFilter.amenities`.
  - `admin.py`: `AmenityAdmin`, `ListingAmenityInline`, category/subtype columns.
  - Tests: new `tests/test_taxonomy_amenities.py` (23). `tests/test_markets.py`: the query count is now 2 (one constant amenity prefetch).
- **T‑1070e (ADR‑023 addendum):**
  - New `apps/markets/listing_schema.py` (`schema_errors`, `attribute_errors`).
  - `apps/markets/models.py`: `listing_schema` field, schema check in `clean()`.
  - `apps/markets/services.py`: `MarketInfo.listing_schema`, cache prefix `market:v2:`.
  - Migrations `markets.0003` and `0004`.
  - `apps/properties/models.py`: `attribute_schema_for`, `attribute_errors`, check in `clean()`.
  - `serializers.py`: `_target_market`, `_validate_attributes` (only when `attributes`/`country` is written).
  - Tests: new `tests/test_listing_schema.py` (9). `tests/test_listing_schema_v2.py`: its fixture `possession: 'ready'` is now `'available'`, because the PK schema rejects `'ready'`, as intended.
- **Owner decisions (2026‑11‑23)** recorded in DEVELOPMENT_STATUS and memory. They were then implemented:
- **KI‑050:**
  - `Property.from_db` snapshots `country`, and `save()` re‑derives `market` when it changes (`update_fields` extended).
  - `tests/test_markets.py`: the old "not recomputed" test now asserts the new rule.
  - New tests in `tests/test_listing_schema.py` (3).
- **T‑1033:**
  - `apps/compliance/middleware.py`: `_compile_allowlist` and `allowed_fields`; allow‑listed top‑level keys bypass masking, and the rest of the body is masked.
  - `config/settings/base.py`: `PRIVACY_MASK_FIELD_ALLOWLIST`; two path exemptions removed.
  - New `tests/test_pii_field_allowlist.py` (7).
- **T‑1070f:**
  - Migrations `properties.0035` (column + trigger), `0036` (backfill) and `0037` (concurrent GIN).
  - `models.py`: `search_tsv` and its index.
  - `text_search.py`: queries the column.
  - `tests/test_search_indexes.py`: new index name, plus the 0037 shape.
  - New `tests/test_search_tsv.py` (5).
  - 200k‑row EXPLAIN ANALYZE benchmark (scratch script, not kept).
- **T‑1032c:**
  - `apps/organizations/models.py`: `OrganizationInvite`; migration `organizations.0027`.
  - `membership.py`: `create_invite`, `respond_to_invite`/`_respond`, `revoke_invite`, `_lock_open_invite`, `_closed`, `_notify_invitee`.
  - `serializers.py`: `OrgInviteSerializer`, `OrgInviteResponseSerializer`.
  - `views.py`: members POST → invite; `OrgInviteListView`, `OrgInviteRevokeView`, `MyInvitesView`, `InviteRespondView`. `urls.py`: 5 routes.
  - Settings: `ORG_INVITE_TTL_DAYS`.
  - Tests: new `tests/test_org_invites.py` (12). `test_org_membership`, `test_membership_contract` (2) and `test_membership_consolidation` were updated for the accept step.

### 2026-11-23 — session 9 (third part): owner decisions, branding, T‑1060a
- **Decisions recorded:** T‑1070g approved for the next release; money stays in major units; no PostGIS or Google key yet; branding is RealTron.
- **Branding:** README, seed data and the settings comment now say RealTron AI. The PDF already did. The Meta OTP template must be re‑submitted by the operator.
- **T‑1060a (ADR‑024):**
  - new app `apps/locations`: `models.py` (`Location`), `services.py` (`normalise`, `match_location`, `merge`), `matching.py` (`link_listing`, `link_unmatched`, `report`), `admin.py` (review queue with verify/merge actions, `templates/admin/locations/merge.html`), `views.py`/`urls.py` (`GET /api/v1/locations/`), `serializers.py`, `tasks.py`, and the `match_listing_locations` command;
  - migrations: `locations 0001/0002` (seed), `properties 0038` (`location_ref`, `location_precision`) and `0039` (concurrent index);
  - properties: `LocationRefField` (write `location_id`), `LocationRefOut` (read `location_ref`), a market check, `?location_id=` with descendants, matching on create and on update when the text changes;
  - settings: the `apps.locations` app and the hourly beat `link-unmatched-listings`;
  - tests: `tests/test_locations.py` (19).

### 2026-11-23 — session 9 (fourth part): T‑1070g‑1 contract and staged g‑2
- **Added:**
  - `apps/properties/listing_contract.py` (trigger SQL, drift and invalid‑category repair, `status`/`problems` gate);
  - migrations `0040_listing_v1_state_removal` (state‑only removal + trigger) and `0041_repair_v1_drift` (non‑atomic);
  - the command `check_listing_contract`;
  - `apps/properties/contract_migrations/` (staged `0042`, `0043` (renumbered to `0045`/`0046` in T‑1060b), README);
  - `tests/test_listing_contract.py` (16).
- **Removed:**
  - the `Property` fields `area_marla`/`area_unit`/`area_sqm`/`property_type`, their index, `prop_fts_gin` and the dual‑write `_sync_size`/`_sync_taxonomy` (the model now has `_normalise_size_and_taxonomy`, `_compute_size_m2` as a Decimal, and a derived `property_type`);
  - `size_sync.py` and the `sync_listing_size`/`sync_listing_taxonomy` commands, with their tests.
- **Changed:**
  - serializers: `LegacyReadAliases`/`LegacyWriteAliases`, with alias mapping and conflict checks in `ListingV2ValidationMixin`;
  - taxonomy: `categories_for_property_type`, `property_type_expression`, `classify_type_text`; the drift SQL is gone;
  - views (`?type=`, market report), `reports/generator.py`, `reports/views.py`, `organizations/views.py`, `recommendations.py`, `search.py`, `ai/tools.py` (list_property create), `ai/context.py`, `seed_data`;
  - tests: factories (legacy kwargs translated), `test_size_v2`, `test_taxonomy_amenities`, `test_markets`, `test_discovery_engine`, `test_compliance_filters`, `test_payment_webhooks_deal_lock`, `test_copilot_stream`;
  - `apps/properties/tests.py`: an order‑dependent search test now sets the scraper flag explicitly.

### 2026-11-23 — session 9 (fifth part): T‑1060b geo search
- **Added:**
  - `apps/geo/` (`sql.py` trigger and GiST SQL, `search.py` with `within_radius`/`within_bbox`/`postgis_ready`/`bbox_for_radius`, the `geo_setup` command);
  - migrations `properties 0042_geo_point_expand`, `0043_backfill_geo_point`, `0044_geo_point_index`;
  - settings `GEO_POSTGIS_ENABLED` and `GEO_MAX_RADIUS_KM`;
  - `tests/test_geo.py` (12).
- **Changed:**
  - `Property`: `geo_lat`/`geo_lng` and `_public_point()`, set in `save()`;
  - serializers: `GeoPointMixin` (masked coordinates, `distance_km`, coordinate validation), `viewer_sees_exact_point`;
  - views: `apply_geo_filters`, `distance_km` ordering, and no early `return qs.none()` (that caused a 500 with `ordering=distance_km`);
  - `whatsapp/discovery_engine.py`: tier 2 now uses SQL;
  - `scripts/dev/test.sh`, `.github/workflows/ci.yml` and `docker-compose.yml` now use the PostGIS image;
  - the staged contract migrations were renumbered to 0045/0046.

### 2026-11-23 — session 9 (sixth part): T‑1060c geocoding
- **Added:**
  - `apps/geo/geocoding.py`, `apps/geo/tasks.py`, the `geocode_locations` command, `apps/geo/migrations/0001_centroid_fallback.py`;
  - `CREATE_TRIGGER_SQL_V2` in `apps/geo/sql.py` (v1 stays frozen for `properties 0042`);
  - `locations 0003_location_geocode`;
  - settings `GEOCODING_*` and `GOOGLE_MAPS_API_KEY`, and the beat job `geocode-locations`;
  - `tests/test_geocoding.py` (10).
- **Changed:**
  - `Property._public_point()` now has the centroid fallback, and `location_ref` is among the geo inputs;
  - `locations/matching.link_listing` refreshes the in‑memory point;
  - `LocationAdmin`: geocode columns and filter, manual coordinates, re‑geocode action.
- **Fixed during tests:** the coarse‑result check ignored nothing, so `{administrative_area_level_1, political}` passed. It now ignores the generic `political` tag.

### 2026-11-23 — session 9 (seventh part): T‑1080 listing lifecycle
- **Verified:** the owner committed T‑1060b/c (`52bd8bb`, `d991ee7`); the tree was clean.
- **Added:**
  - `apps/properties/lifecycle.py` (service, rules, expiry, reminders);
  - `apps/properties/lifecycle_sql.py` (frozen trigger/CHECK SQL);
  - `ListingTransition` model;
  - migrations `0045_listing_status_expand`, `0046_backfill_listing_status`, `0047_listing_status_index`;
  - task `expire_listings` with hourly beat;
  - setting `LISTING_EXPIRY_REMINDER_DAYS`;
  - `tests/test_listing_lifecycle.py` (15).
- **Changed:**
  - `Property`: `status`, `status_changed_at`, `published_at`, `expires_at`, `expiry_reminded_at`, `_sync_status`, `_record_transition`;
  - serializers: `status` in list/detail (read‑only) and create; `ListingTransitionSerializer`, `TransitionRequestSerializer`;
  - `PropertyViewSet`: status visibility, `?status=`, the `transitions` action, the create/patch lifecycle hooks;
  - property admin: lifecycle actions and a transitions inline;
  - OpenAPI type hints on `get_primary_image`/`get_url`.
- **Renumbered:** staged contract migrations to 0048/0049, depending on 0047; README and test updated.

### 2026-11-23 — session 9 (eighth part): T‑1011 MFA
- **Verified:** the owner committed T‑1080 (`4ec3d94`); the tree was clean.
- **Added:**
  - `apps/users/mfa.py`, `apps/users/mfa_views.py`, `apps/users/admin_mfa.py`, `templates/admin/login.html`;
  - models `MFADevice`, `MFARecoveryCode` and `User.mfa_enabled` (`users 0014_mfa`);
  - settings `MFA_ENFORCE`, `MFA_ISSUER`, throttle `mfa_verify`;
  - `tests/test_mfa.py` (14).
- **Changed:**
  - `JWTCookieOrHeaderAuthentication` checks the `mfa` claim, plus `MfaLenientAuthentication`;
  - the OTP, password, password‑reset and org‑registration logins go through `mfa.login_response`;
  - the token refresh refuses non‑MFA sessions for enrolled or required users, and inactive users;
  - user admin: `mfa_enabled` column and filter, *Reset MFA* action;
  - `UsersConfig.ready` installs the admin login form.
- **Found:** KI‑057 (cookie‑path CSRF failures are swallowed).

### 2026-11-23 — session 9 (ninth part): T‑1110 image upload hardening
- **Verified:** the owner committed T‑1011 (`1a1ed64`); the tree was clean.
- **Added:**
  - `apps/core/images.py` (`sanitize_image`, `safe_upload_name`, `SanitizedImageField`);
  - the `sanitize_images` command;
  - settings `IMAGE_*` and `MAX_IMAGES_PER_LISTING`;
  - `PropertyImage.thumbnail/alt_text/width/height/size_bytes/sha256` (`properties 0048`);
  - agent photo `upload_to` callable (`agents 0014`);
  - `tests/test_image_uploads.py` (11).
- **Changed:**
  - `upload_images` rewritten (all‑or‑nothing, duplicates, row lock, `can_manage`);
  - the `images/{id}` action gains PATCH; new `images/reorder`;
  - `PropertyImageSerializer` fields;
  - org logo and agent photo serializers;
  - `_property_image_path` and `_logo_upload_path` use `safe_upload_name`;
  - the agent photo content‑type‑only validator is removed.
- **Renumbered:** staged contract migrations to 0049/0050; the test now requires them to sit on the latest real migration.

### 2026-11-23 — session 9 (tenth part): T‑1120 LLM router and prompt registry
- **Verified:** the owner committed T‑1110 (`a215499`); the tree was clean.
- **Added:**
  - `apps/ai/llm.py`: router with provider order, circuit breaker, timeout, response cache, `AIInteraction` provenance, and no failover after a tool ran;
  - `apps/ai/prompts.py`: registry, market variables, market‑pack fragments, and the prompt library;
  - `apps/ai/backends/openai_compat.py`;
  - `complete()` on every backend, plus `Completion`;
  - settings `AI_PROVIDER_ORDER`, `AI_TIMEOUT_S`, `AI_BREAKER_*`, `AI_OPENAI_*`;
  - `AIInteraction.provider/prompt_name/prompt_version/prompt_digest` and new interaction types (`ai 0003`);
  - `tests/test_llm.py` (10 tests).
- **Changed:**
  - `apps/ai/scoring.py` (registered prompts; same signatures, optional `country`);
  - `apps/ai/agent.py` (chat and image analysis through the router; the agent's log row carries provenance);
  - `apps/ai/knowledge.py` (`agent.system`/`agent.image` registered; `get_market_knowledge` reads the registry);
  - `apps/leads/views.py` (summary and suggestions; the lead's phone is no longer sent);
  - `apps/campaigns/re_engagement.py`;
  - `backends.get_backend`/`generate` now delegate to the router.
- **Removed:** `apps/ai/client.py` (`GeminiClient`). Its breaker and cache are replaced by the router's.
- **Note:** `manage.py test` (no root `conftest`) leaks cached feature flags between tests, so `test_ai_side_effect_guards` fails there, also at HEAD. Use `scripts/dev/test.sh` (pytest).
- **New issue:** KI‑059 (OCR, STT and intent classifier not yet routed).

### 2026-11-23 — session 9 (eleventh part): T‑1032b‑1 membership phase C, expand
- **Verified:** the owner committed T‑1120 (`2bd9b9b`); the tree was clean.
- **Owner decision (asked):** stage it like T‑1070g, and keep `Agent.organization`.
- **Added:**
  - `membership.owner_of`, `owned_organization_ids`, `sync_admin_projection`, `set_owner`, `CONTRACT_BLOCKERS`;
  - `Organization.owner`;
  - `AgentOrgMembership.membership` plus `link_membership()` and save‑time derivation;
  - migrations `organizations 0028` (help text) and `agents 0015` (link FK and backfill; legacy model removed from the state; legacy table FKs dropped);
  - staged `organizations/contract_migrations/0029_drop_admin_user.py` and `agents/contract_migrations/0016_drop_agent_organization_memberships.py`, with a README;
  - `tests/test_membership_phase_c.py` (14).
- **Changed:**
  - Readers: org list/detail/me views, the org serializers (the `admin_user`/`admin_phone`/`admin_name` output shows the owner; input goes through `set_owner`), registration, external API key auth, notifications (broker network, agent application, compliance ×2, token governor, inventory conflicts, Stripe past‑due), `primary_membership`.
  - `transfer_ownership` no longer refuses a target who owns another org.
  - `find_drift`/`repair_drift`: new categories; `missing_owner` only for ownerless orgs.
  - Lead routing skips terms whose membership is inactive.
- **Tests updated:** the transfer conflict test now asserts that the transfer succeeds; the report‑only drift test gives the org a real owner; the two `AgentOrganizationMembership` model tests were removed.
- **Fixed during testing:** TRUNCATE failures from the unmanaged legacy table's FKs.

### 2026-11-23 — session 9 (twelfth part): T‑1040 lead/session sandbox flag
- **Verified:** the owner committed T‑1032b‑1 (`4ccd24f`); the tree was clean.
- **Added:**
  - `apps/organizations/sandbox.py`: `contact_is_sandbox` and the `SandboxFollowsOrg` mixin;
  - migrations `leads 0021_unscoped_leads_live` and `whatsapp 0013_unscoped_sessions_live`;
  - `tests/test_sandbox_contacts.py` (8).
- **Changed:**
  - `Lead` and `WhatsAppSession` use the mixin; their insert‑only `save()` overrides are removed.
  - `test_sandbox_visibility.test_unscoped_lead_keeps_default` became `test_unscoped_lead_is_live`.
- **Decision note:** treating unscoped contacts as live follows ADR‑002 ("records without an org are decided by the caller"; private‑client listings are live). There is no platform sandbox, so this was not escalated.

### 2026-11-23 — session 9 (thirteenth part): M2 start; T‑2010 explicit tool loop
- **Verified:** the owner committed T‑1040 (`46c2ae4`); the tree was clean.
- **M2 milestone file** `milestones/MILESTONE_02_AI_AGENT_MVP.md` created from PRD Phase 2 and the AI spec: 15 tasks, order, exit criteria = MVP acceptance 1–9. DEVELOPMENT_TASKS M2 section rewritten.
- **Added:**
  - `apps/ai/runtime.py` (`run_turn`, `TurnResult`, `TurnCommitted`);
  - `apps/ai/tool_registry.py` (`ToolSpec`, `REGISTRY`, `enabled_tools`, `validate_args`);
  - `Step`/`ToolCall` and `AIBackend.step`; `GeminiBackend.step` (AFC disabled) and `OllamaBackend.step` (also used by the OpenAI‑compatible provider);
  - setting `AI_MAX_TOOL_STEPS`;
  - `tests/test_runtime.py` (13).
- **Changed:**
  - `llm.chat` runs the runtime, with the refined failover rule; `LLMResult.tool_calls/steps`.
  - The agent offers registry specs (`_get_specs`); `_get_tools` is kept as a compatibility view.
  - Tool calls are stored in `AIInteraction.output_data`.
  - `tests/test_llm.py` fakes moved to `step()`.
- **Removed:** `GeminiBackend.chat` (AFC) and its history helper; the Ollama chat loop, `_run_tool`, `_TERMINAL_TOOLS`, `MAX_TOOL_ROUNDS`; the abstract `chat()`.

### 2026-11-24 — session 10: T‑2012 durable confirmations; T‑2011 AI traces and cost
- **Verified:** the owner committed T‑2010 (`9aa6cd8`); the tree was clean; baseline subset 68 passed.
- **T‑2012 added:** `PendingAction` (`ai 0004`), `apps/ai/proposals.py`, `pending_views.py`, `pending_urls.py`, `tests/test_pending_actions.py`; `confirmation.py` rewritten.
- **T‑2012 changed:** runtime gate; `@guarded` tools; `process`/`chat` `interactive` flag; router closes or withdraws proposals; `agent.system` prompt v2; erasure deletes pending actions.
- **T‑2012 removed:** `RealTronAgent._is_agent_request`/`_handle_agent_request`, `confirmation.mark_explicit_request`/`check`.
- **T‑2011 added:** `AITrace`, `ModelPrice` (`ai 0005`), `apps/ai/tracing.py`, `cost_views.py`, `tests/test_ai_traces.py`; per‑call usage records.
- **T‑2011 changed:** `views.py` (org scope, real prices); thinking/cached token capture; failover marked in `llm._run`; erasure unlinks traces.
- **Tests updated:** side‑effect guards and the deal‑lock AI tool tests confirm through `PendingAction`.

### 2026-11-24 — session 10, continued: T‑2013 grounding checker v2; KI‑060
- **Verified:** the owner committed T‑2011/T‑2012 (`25b2b5f`); the tree was clean.
- **Added:** `apps/ai/grounding.py`; `AITrace.grounding_codes`/`citations` (`ai 0006`); `tests/test_grounding.py`.
- **Changed:** `runtime.run_turn` (evidence, `_ground`), `LLMResult`/trace fields, service step 5b, `search_properties` rows carry `currency`, inventory sample without prices and limited to visible listings, cost report counts fallbacks.
- **Fixed:** KI‑060 AML session block.

### 2026-11-24 — session 11: T‑2020 durable conversations; KI‑062, KI‑064
- **Verified:** the owner committed T‑2013/KI‑060 (`7cc4269`); the tree was clean.
- **Added:** `apps/conversations` (models, store, API, purge task, admin metadata), migrations `conversations 0001` and `ai 0007`, `tests/test_conversations.py`.
- **Changed:** `AIServiceManager.process` stores turns; `RealTronAgent` history reads the store; `conversation_key` follows the current conversation; `PendingAction.conversation`; search results and criteria recorded per turn; web chats do not trigger WhatsApp side effects; listing summary text says "phone number".
- **Fixed:** KI‑062, KI‑063 residual, KI‑064. **Found:** KI‑065, KI‑066.

### 2026-11-24 — session 12: T‑2030 search criteria, search v2, tools; KI‑067
- **Verified:** the owner committed T‑2020 (`bcd33b6`); the tree was clean.
- **Added:** `properties/criteria.py`, `properties/listing_search.py`, `properties/search_views.py`, `ai/_tools_listings.py`, migration `conversations 0002`, `tests/test_listing_search.py`.
- **Changed:** tool registry and system prompt v3; runtime records criteria, results and matches; chat cards carry score, reasons and trade‑offs; the classifier no longer sends `purpose=buy` or `city=Unknown` when the user did not say; grounding accepts recorded deposits and service charges.
- **Tests edited:** names and prompt version in `test_runtime`, `test_ai_side_effect_guards`, `test_llm`, `test_ai_traces`; the web follow‑up test in `test_conversations` now checks the new tool.
- **Fixed:** KI‑067. **Found:** KI‑068, KI‑069, KI‑070.

### 2026-11-24 — session 13: T‑2031 public listing read API; KI‑070
- **Verified:** the owner committed T‑2030 (`1ae9c4d`); the tree was clean.
- **Added:** `properties/public_listings.py`, `public_views.py`, `public_urls.py`, `tests/test_public_listings.py`.
- **Changed:** `listing_search.summary` and `get_listing` redact private contacts; `execute(with_relaxations=)`; settings rate; URLs.
- **Fixed:** KI‑070 (`scripts/dev/test.sh`), and its earlier wrong diagnosis. **Found:** KI‑071.

### 2026-11-24 — session 14: T‑2050 enquiries, threads, email
- **Verified:** the owner committed T‑2031 (`74c959e`); the tree was clean.
- **Added:** `apps/enquiries` (models, services, views, URLs, migration), `apps/ai/_tools_enquiries.py`, `leads/0022`, outbox kind `notification.email`, `tests/test_enquiries.py`.
- **Fixed:** WhatsApp messages filed under another organization's lead (KI‑073); `upsert_lead` and `connect_to_agent` failing or crossing organizations when a person has several leads; `FRONTEND_URL` missing from settings; lead merge keeps threads.
- **Privacy:** erasure deletes enquiries and redacts replies; export lists enquiry facts and consents, not message text (KI‑066).

### 2026-11-24 — session 15: T‑2060 viewings
- **Verified:** the owner committed T‑2050 (`c17784e`); the tree was clean.
- **Added:** `apps/viewings`, `apps/ai/_tools_viewings.py`, `leads/0023`, `viewings/0001`, `tests/test_viewings.py`; appointment `no-show` and `feedback` actions.
- **Fixed (security):** an agent without an organization could create an appointment on **any** lead id and read that lead's phone number; an agent who changed organization took the old organization's visits along.
- **Fixed:** dashboard double booking; rescheduled visits were never reminded and could not be confirmed, completed or moved again; reminders ignored preferences; reschedule accepted past times and treated local times as UTC; the reminder promised CONFIRM/CANCEL replies nothing handled (KI‑076).
- **Privacy:** erasure cancels upcoming visits and removes notes, names and feedback; export lists visits.

### 2026-11-24 — session 16: T‑2040 favourites, saved searches, preferences
- **Verified:** the owner committed T‑2060 (`b2407db`); the tree was clean at the start.
- **Added:** `apps/preferences`, `apps/ai/_tools_preferences.py`, migrations `preferences/0001`, `notifications/0004`, `compliance/0004`, `tests/test_preferences.py`.
- **Changed:** search tools use stated preferences; `notify_user` returns a bool; `agent.system` 6; erasure and export.
- **Fixed during review:** `notify_user` swallows errors, so a failed alert would have marked listings as announced; a failed `remember_preferences` would have left the consent on.

### 2026-11-24 — session 17: T‑2041 comparison
- **Verified:** the owner committed T‑2040 (`65c6fe6`); the tree was clean.
- **Added:** `apps/properties/comparison.py`, `comparison_views.py`, `apps/markets/fx.py`, `FxRate` (`markets/0005`), `import_fx_rates`, tool `compare_listings`, `tests/test_comparison.py`.
- **Changed:** `agent.system` 7; grounding knows per‑listing derived amounts.
- **Fixed:** grounding read "10,000,000, PKR 150,000" as one amount, so the second was never checked (older bug).

### 2026-11-24 — session 18: T‑2014 moderation and owner decisions
- **Verified:** the owner committed T‑2041 (`5486a0e`); the tree was clean.
- **Added:** `apps/moderation` (two migrations), `apps/ai/_tools_moderation.py`, `apps/leads/privacy.py`, `DataExportFile` with status and download endpoints, `tests/test_moderation.py`, `tests/test_owner_decisions.py`.
- **Changed:** `list_property` saves a draft; WhatsApp photo texts; `agent.system` 8; `Procfile`; lead, message, appointment, activity and voice serializers.
- **Fixed:** a lister could archive a suspended listing and publish it again; merged leads kept the other lead's phone in the notes.

### 2026-11-24 — session 19: T‑2016 context‑free FAQ answers
- **Added:** `apps/ai/faq.py`, `tests/test_faq.py`. **Changed:** `apps/ai/service.py` no longer caches assistant replies.
- **Fixed:** city names matched inside words ("transfer" → San Francisco, "plan" → Los Angeles), so such messages became searches; the request filter refused sign‑in tokens containing `--` (KI‑089).

### 2026-11-25 — session 20: T‑2070 kill switch and eval gate
- **Verified:** the owner committed T‑2016 (`a33c7fa`); the tree was clean.
- **Added:** `AIKillSwitch` (`ai 0008`), `apps/ai/kill_switch.py`, `kill_switch_views.py`, `lang.py`, `apps/ai/evals/` (offline and live suites, data), commands `ai_kill_switch` and `run_ai_evals`, `.github/workflows/ai-evals-live.yml`, two test files.
- **Changed:** `service.py`, `llm.py`, `confirmation.py`, `agent.py`, WhatsApp router and speech-to-text check the switch; `GuardrailEngine.inspect` (pure) split out of `check_input`; CI runs the eval gate.
- **Fixed:** Urdu and Roman Urdu gaps in `guardrails.py`, `criteria.py` and `grounding.py` (see SESSION_HISTORY).

### 2026-11-25 — session 21: T‑2071 indirect prompt injection
- **Added:** `apps/ai/untrusted.py`, `apps/ai/evals/data/indirect.jsonl` and its suite, `tests/test_indirect_injection.py`.
- **Changed:** `runtime.py` (model's copy of tool results), `llm.render`, `context.py`, `grounding.py` (contact rule), `moderation/checks.py` (flag `assistant_instructions`); prompts `agent.system` 9, `agent.image` 2, `property.score` 3, `fraud.check` 3, `search.verdicts` 3, `document.ocr` 3, `lead.summary` 2, `lead.suggest_replies` 2, `campaign.reengage.user` 2.
- **Fixed:** `apps/geo/search.py` readiness cache right after boot.

### 2026-11-25 — session 22: T‑2051 thread photos, block, report, warnings
- **Added:** `apps/enquiries/safety.py`, models `MessageAttachment`, `EnquiryBlock`, `ThreadReport` (migration `enquiries 0002`), `apps/moderation/thread_views.py`, `tests/test_thread_safety.py`.
- **Endpoints:** multipart `POST threads/{id}/messages/`, `GET threads/{id}/attachments/{id}/`, `POST threads/{id}/report/`, `POST|DELETE threads/{id}/block/`; moderators: `moderation/threads/…`.
- **Changed:** enquiry creation and viewing reschedule respect blocks; overdue notice, erasure and export cover the new data.
- **Fixed:** `PIIMaskingMiddleware` and UUIDs; `core/idempotency.py` hashes uploaded files.

### 2026-11-25 — session 23: end-to-end journey (MVP criterion 1)
- **Added:** `scripts/e2e/{consumer_journey,seed,stub_server}.py`, `scripts/dev/e2e.sh`, `config/settings/e2e.py`, `.github/workflows/e2e.yml` (manual start; not yet run on GitHub), `tests/test_worker_queues.py`.
- **Changed:** `WA_API_URL` is a setting (same default); `Procfile` and `docker/entrypoint.worker.sh` name every queue.

### 2026-11-25 — session 24: form masking and provider callbacks
- **Added:** `apps/compliance/parsers.py` (default form parsers), `tests/test_form_masking.py`.
- **Changed:** masking helpers in `apps/compliance/middleware.py`; callback paths exempt from masking; stored payment callbacks masked (`masked_payload`); admin organization creation keeps `phone` and `email` (allow-list).
- **Fixed:** Jumio result read from Jumio; Stripe billing verification, event reading and retry.

### 2026-11-25 — session 25: MVP criteria 3 and 5
- **Added:** `tests/test_mvp_listings_alerts.py`.
- **Changed:** `Property.objects.visible_to()` also requires not expired and a market that is not inactive (`public_q` removed); consumer listing API, compare, trends and the WhatsApp location pin use it; listing detail hides owner data; reports check access; going live stamps `published_at`; alert backlog warning.
- **Fixed:** `GET /external/inventory/`.

### 2026-11-25 — session 26: data protection (MVP criteria 10 and 11)
- **Added:** `EncryptedJSONField`, `manage.py scan_plaintext`, `process_data_requests` (hourly), `DATA_REQUEST_SLA_DAYS` (30), `tests/test_mvp_data_protection.py`.
- **Migrations:** agents 0016, compliance 0006, inventory 0003, properties 0049, users 0015, verification 0009. The staged contract migrations depend on the new ones.
- **Changed:** one erasure for all requests, step by step; wider export; refresh tokens not stored; blacklist looked up by keyed hash; organizations may erase only their own customers.
- **Fixed:** the fraud-check report.

### 2026-11-25 — session 27: delivery measured and SLOs (MVP criteria 4 and 14)
- **Added:** `apps/core/slo.py` (objectives, outbox backlog collector, delivery report), `manage.py notification_delivery_report`, `Notification.event` (`notifications 0005`, `0006` concurrent index), metrics `realtron_notification_delivery_seconds`, `…_delivery_failures_total`, `realtron_outbox_deliveries_total`, `realtron_webhook_processed_total`, `realtron_webhook_queue_delay_seconds`; worker metrics server (`WORKER_METRICS_PORT`, `config/celery.py`); multiprocess export (`metrics_registry`); SLO recording rules and burn-rate alerts; `ops/tests/slo-rules.test.yaml` (promtool, CI step); `ops/alertmanager.yml`; Grafana provisioning and `ops/grafana/dashboards/realtron-slo.json`; `tests/test_slo.py` (30 tests).
- **Changed:** enquiry notifications carry `enquiry.new|message|reply`; the WhatsApp webhook counts every edge outcome and passes `received_at`; the inbound task records pickup delay and outcome; request-latency buckets include 0.3 s and 0.4 s, AI buckets 8 s; `ops/grafana-dashboard.json` moved to `ops/grafana/dashboards/realtron-overview.json` with a fixed data-source uid; worker image, entrypoints, `Procfile` and both compose files prepare the multiprocess directory; dev compose adds Alertmanager and keeps 35 days.
- **Fixed:** KI‑106 (worker and multi-worker metrics never exported; invalid webhook signatures never counted), KI‑107 (CIDR allow-list).

### 2026-11-25 — session 28: owner decisions on monitoring, alerts, export and file deletion
- **Added:** `docker/docker-compose.monitoring.yml`, `.env.monitoring.example`, `ops/alertmanager/{start.sh,alertmanager.email.yml.tmpl,alertmanager.yml}`, `ops/targets/` (dev) and `ops/targets.prod/`, `ops/dev-secrets/metrics_token` (dev only), `apps/compliance/cloud_files.py`, erasure step `cloud_files_deleted`, settings `PROMETHEUS_METRICS_TOKEN`, `WORKER_METRICS_ADDR`, `tests/test_owner_decisions_s28.py` (13 tests); CI renders and checks the email config.
- **Changed:** `ops/prometheus.yml` uses file discovery and a bearer token; `POST /compliance/export/` for every signed-in person (GET kept); `/metrics/` and `/health/` skip tenant resolution; a failed external-file step stops the erasure run; `ops/alertmanager.yml` moved to `ops/alertmanager/alertmanager.yml`; `.gitignore` ignores `ops/secrets/` and keeps `.env.monitoring.example`.
- **Fixed:** KI‑111 (internal host names got 404 from the tenant middleware). **Resolved:** KI‑085, KI‑108 and KI‑109 in the repository; KI‑105 in part.

### 2026-11-25 — session 29: runbooks (MVP criterion 15)
- **Added:** `docs/runbooks/` (README, llm-outage, whatsapp-token-expiry, data-incident, harmful-ai-output); `manage.py rotate_field_keys`, `manage.py revoke_sessions`; metrics for LLM provider failures, no provider answering, WhatsApp API errors by status and token checks; alerts `LLMUnavailable`, `LLMProviderFailing`, `WhatsAppTokenInvalid`, `WhatsAppAuthErrors`, `AIGuardrailBlocksSpike`, with promtool tests (60 rules).
- **Changed:** every alert has a `runbook` annotation; the token check covers organization tokens, treats 403 as invalid and emails admins; guardrail blocks are counted.
- **Fixed:** KI‑113 (outbox WhatsApp sends counted as sent when only buffered), KI‑115 (guardrail metric never counted). **Recorded:** KI‑114.
- **Tests:** `tests/test_runbooks.py` (14 tests).

### 2026-11-26 — session 30: deploys (MVP criterion 13)
- **Owner decisions:** Docker over SSH for staging and production; production approved by required reviewers of the GitHub `production` environment.
- **Added:** `.github/workflows/deploy.yml` (reusable, per-environment secrets, pinned host key), `scripts/deploy/remote_deploy.sh` (pull, migrate, start, wait for the new version on `/health/`, roll back), `docs/runbooks/deploy.md`, `APP_VERSION` in images and `/health/`.
- **Changed:** `ci.yml`: one build per commit → staging → production gate → production with the same tag; ECS jobs removed (`infra/scripts/health_check.py` deleted); `main` never cancelled; `pip-audit` gate; TruffleHog pinned by commit; the fake migration-rollback step removed. Smoke test requires `ok`, the deployed version and a refused unsigned webhook.
- **Fixed:** KI‑116 (health leaked error text), KI‑117 (HTTPS redirect broke internal probes and scraping), KI‑118 (14 vulnerable packages; DRF 3.18 needed `validators = []` on the kill-switch serializer), KI‑119 (prod entrypoint ignored commands; unwritable static directory), KI‑120 (compose read the wrong `.env`).
- **Tests:** `tests/test_deploy_pipeline.py` (17 tests); local rehearsal with a registry and the real images.

### 2026-11-26 — session 31: visitors change or cancel viewings in the chat (KI‑076), deal-lock error cause (KI‑088)
- **Added:** tools `my_viewings`, `cancel_viewing`, `reschedule_viewing` (`apps/ai/_tools_viewings.py`; registry side effect `booking`, both changes confirmation-gated); confirmation summaries `_cancel_viewing`, `_reschedule_viewing` (`apps/ai/proposals.py`) that fix the viewing id and the new UTC start; `V.CHANGE_TEXT` and `V.change_text()` (`apps/viewings/services.py`).
- **Changed:** system prompt `agent.system` v10 (tool guide and confirmation list); visit reminders and the booking reply say "reply here" while `feature_talk_to_agent` is on; the E2E journey (`scripts/e2e/`) moves and cancels the viewing after booking, on the web assistant and WhatsApp.
- **Fixed:** KI‑088: the deal-lock view reports "already locked" only for `unique_active_deal_lock_per_property`; any other `IntegrityError` is logged with its constraint name and raised.
- **Verified:** KI‑092's web verification path does not run (`run_verification_task` has no caller); recorded on the KI.
- **Tests:** `tests/test_viewings.py::ChangeToolTest` (6 tests), `tests/test_deal_lock.py::…::test_only_the_active_lock_constraint_means_already_locked`; prompt pins in `tests/test_llm.py`, `tests/test_ai_traces.py`.
- **Continued (same session):** KI‑083 (ADR‑055): `apps.leads.privacy.hidden_session_phones` / `session_phone`; the agent room's `connected` list and `inbound_message` events hide withdrawn numbers and drop the raw `from`. KI‑121: copilot tax sheet uses the person's lead in this organization and its budget (fields that exist); document links left off. KI‑087: `SemanticResponseCache` and embedding helpers deleted with `tests/test_semantic_cache.py`; `sentence-transformers`, `numpy` removed from `requirements/base.txt`. Tests: `test_owner_decisions.py::WithheldTest::test_live_chat_streams_hide_the_number`, `test_copilot_stream.py::…::test_tax_sheet_uses_the_persons_lead_here`.

### 2026-11-26 — session 32: M3 started; agent performance (T‑3010), tasks and follow-ups (T‑3020)
- **Added:** `milestones/MILESTONE_03_PROFESSIONAL_WORKSPACE.md`; `apps/reports/performance.py` and `GET /api/v1/reports/agent-performance/` (ADR‑056); `LeadTask` (`leads 0024`), `apps/leads/follow_ups.py`, `apps/leads/task_views.py` (`/api/v1/leads/tasks/`), task `send_lead_task_reminders` and beat `lead-task-reminders`, erasure step `lead_tasks_redacted` (ADR‑057); enum overrides `LeadTaskKindEnum`, `LeadTaskStatusEnum`.
- **Tests:** `tests/test_agent_performance.py` (7), `tests/test_lead_tasks.py` (9); `tests/test_mvp_data_protection.py` covers `LeadTask`.

### 2026-11-26 — session 33: listing analytics (T‑3060)
- **Added:** `ListingDailyStat` (`properties 0050`); `apps/properties/analytics.py` (`record`, `record_on_commit`, `shown`, `detail_viewed`, `detail_viewed_in_chat`, bot filter, once-a-day keyed-hash cache key); `apps/reports/listing_performance.py` and `ListingPerformanceView` (`GET /api/v1/reports/listing-performance/`) (ADR‑058).
- **Changed:** counting hooks in `apps/properties/public_views.py` (search, detail), `apps/properties/search_views.py`, `apps/properties/views.py` (`PropertyViewSet.retrieve`), `apps/ai/_tools_listings.py` (`search_listings`, `get_listing`), `apps/preferences/services.keep` (new saves), `apps/enquiries/services.create` (new threads). Staged contract migrations renamed `0051_drop_listing_v1_columns`, `0052_drop_prop_fts_gin` (dependency on 0050); README and `tests/test_listing_contract.py` follow.
- **Tests:** `tests/test_listing_analytics.py` (19).

### 2026-11-26 — session 33 (continued): AI listing assistant (T‑3050)
- **Added:** `apps/ai/listing_assistant.py` (`missing_info`, `describe`, `extract`, `check_sentence`, prompts `listing.describe` / `listing.extract` v1); `apps/properties/assistant_views.py` and routes `/api/v1/properties/{id}/ai/missing-info|describe|extract/`; config flag `feature_listing_assistant`; throttle scope `listing_assistant` (`LISTING_ASSISTANT_RATE`); `AIInteraction.InteractionType.LISTING_ASSIST` (`ai 0009`); eval suite `listing_copy` (`apps/ai/evals/offline.py`, `data/listing_copy.jsonl`) (ADR‑059).
- **Tests:** `tests/test_listing_assistant.py` (15); `tests/test_llm.py` pins the two prompts.

### 2026-11-26 — session 33 (continued): unified audit trail (T‑3070)
- **Added:** `AuditEvent` (`core 0004` with trigger `audit_events_guard`); `apps/core/audit.py` (`record`, `safe_record`, `verify`, `redact_person`, mirrors and `connect_mirrors` from `CoreConfig.ready`); `apps/core/audit_views.py` (`/api/v1/audit-events/`, `/verify/`); `manage.py verify_audit_chain`; task `apps.core.tasks.verify_audit_chain` and beat `verify-audit-chain`; metrics `realtron_audit_write_failures_total`, `realtron_audit_chain_ok`; setting `AUDIT_CHAIN_KEY`; erasure step `audit_events_redacted` (ADR‑060).
- **Changed:** `AuditLog.log` builds and saves the row itself so the mirror knows the target's organization.
- **Tests:** `tests/test_audit_trail.py` (14, including a six-thread writer test and tampering with the trigger disabled).

### 2026-11-26 — session 33 (continued): AI ops console APIs (T‑3090)
- **Added:** `AIEvalRun` (`ai 0010`); `apps/ai/ops.py` (window, prompts, prompt detail, models, tools, eval runs, traces, overview); `apps/ai/ops_views.py` with ten routes under `/api/v1/ai/ops/` in `apps/ai/urls.py` (ADR‑061). Price additions and eval runs go to the audit trail.
- **Tests:** `tests/test_ai_ops.py` (11).

### 2026-11-26 — session 33 (continued): pipeline stages (T‑3030)
- **Added:** `PipelineStage`, `Lead.stage`, `Lead.stage_changed_at`, `LeadActivity.ActionType.STAGE` (`leads 0025`); `apps/leads/pipeline.py` (stages with defaults, current stage, counts, add, update, reorder, archive, move, board); `apps/leads/pipeline_views.py` and routes under `/api/v1/leads/pipeline/`; `LeadViewSet.move_stage`; `stage` on `LeadSerializer` (ADR‑062).
- **Tests:** `tests/test_pipeline_stages.py` (11).

## 2026-11-26 — Session 34

### T‑3040 Team management and assignment rules (ADR‑063)
- **Added:** `AssignmentRules`, `AgentRouting` (`leads 0026`); `apps/leads/assignment.py` (rules with defaults, `update_rules`, `org_agents`, `agent_org_ids`, open-lead counts, `update_routing`, `team`, lead language and areas, `rank`, `auto_assign`); `apps/leads/assignment_views.py` and routes `/api/v1/leads/assignment/rules/`, `team/`, `team/<agent_id>/`.
- **Changed:** `apps/leads/services.py` — `suggest_agents_for_lead` ranks through the rules (signature kept, optional `rules`); `assign_agent_to_lead` sets `routing_state`, counts `total_leads`/`last_active_at`, records the rule, `notify=False` for batches. `apps/leads/tasks.py` job and `LeadViewSet.auto_assign` use `assignment.auto_assign` (locks lead and rules; round-robin cursor). `LeadViewSet.assign` and `BulkAssignLeadsView` take only agents who work for the lead's organization; bulk: ≤200 ids, UUID check, per-lead activity, one notification.
- **Tests:** `tests/test_assignment_rules.py` (14); existing `test_auto_assign.py` and `test_service_layer.py` pass unchanged.

### T‑3100a Unified contact and messages, expand phase (ADR‑064)
- **Added:** `leads 0027` (`CRMContact.user`/`updated_at`, blank `phone`, partial uniques, `link_contacts` data step, view `unified_messages`); unmanaged `UnifiedMessage`; `apps/leads/contacts.py` (sessions by person and organization, lead/contact message querysets, cursor paging, people list with search and tags, detail, `annotate`); `apps/leads/contact_views.py` and routes `/api/v1/leads/contacts/`, `contacts/<user_id>/`, `contacts/<user_id>/messages/`; `LeadViewSet.messages` (`/leads/<id>/messages/`).
- **Changed:** `summarize` and `suggest-replies` read the unified list (`_lead_log`); `/conversations/` documented as deprecated; `ClientProfile` marked deprecated; erasure deletes `CRMContact` by person as well as phone; export gains `agency_contact_notes`; `RELATIONS` in `tests/test_mvp_data_protection.py` gains `leads.CRMContact.user`, and the erasure fixture fills a contact note.
- **Tests:** `tests/test_unified_contacts.py` (9).

### T‑3100b One message log (ADR‑064 addendum)
- **Added:** `leads 0028` (view v2 around `ConversationMessage.session`/`organization`/`msg_type`/`media_id`/`media_url`, optional `lead`, unique `(session, wa_message_id)`); `UnifiedMessage.session` (FK without constraint) and `media_url`; `apps/whatsapp/history.py`; `apps/leads/backfill.py`; `manage.py backfill_contact_messages`.
- **Changed writers:** `MessageRouter._log_inbound`/`_send_and_log` (one row; `_persist_crm_*` removed; `_crm_lead` delegates), `AgentRoomConsumer._send_whatsapp`, `LeadViewSet.send_message`.
- **Changed readers:** `whatsapp/client.is_within_24h_window`, `whatsapp/tasks.process_copilot_recommendations`, `whatsapp/views.NotificationDetailView` (ids are the stored rows' ids), `reports/views` bot report, `campaigns/re_engagement.LeadContextBuilder._wa_transcript` (own organization only), `ml/dataset_curator`, `compliance/tasks` export, `compliance/erasure` (`_cloud_files`, `_whatsapp`), `leads/contacts` (session match for every row).
- **Tests:** `tests/test_message_log.py` (8); `tests/test_enquiries.py::CrmIsolationTest` and `tests/test_unified_contacts.py` updated to the single writer.

### T‑4010 Investment calculator (ADR‑065)
- **Added:** `apps/properties/investment.py` (`calculate`, `comparable_rent`, `numbers`), `apps/properties/investment_views.py`, `apps/properties/investment_urls.py` (`/api/v1/investment/`), `apps/ai/investment_commentary.py` (prompt `investment.commentary` v1, `check`, `commentary`); `AIInteraction.InteractionType.INVESTMENT_COMMENTARY` (`ai 0011`); flag `feature_investment_commentary` (off); throttles `investment`, `investment_commentary`; prompt module registered in `apps/ai/ops.py`.
- **Tests:** `tests/test_investment.py` (9).

### T‑4020 Indicative price context (ADR‑066)
- **Added:** `apps/properties/price_context.py` (`context`, `for_listing`, `disclaimer`), `apps/properties/price_context_views.py` (`/api/v1/price-context/`), throttle `price_context`.
- **Changed:** `apps/audit/services.py` (`_listing_comparables`, report key `listing_comparables`), `apps/audit/pdf.py` (`_comparables_block` on page 1), `config/urls.py`.
- **Tests:** `tests/test_price_context.py` (6).

### T‑4030 Comparison narrative and running costs (ADR‑067)
- **Added:** `apps/ai/comparison_narrative.py` (prompt `comparison.narrative` v1, `cells`, `table`, `unknowns`, `check`, `narrative`), `CompareNarrativeView` (`/api/v1/compare/narrative/`), `AIInteraction` type `comparison_narrative` (`ai 0012`), flag `feature_comparison_narrative`, throttle `comparison_narrative`.
- **Changed:** `apps/properties/comparison.py` (`running_costs`, item key), `comparison_views.py` (serializer field), `apps/ai/ops.py` (prompt module), `config/urls.py`.
- **Tests:** `tests/test_comparison_narrative.py` (6).

### T‑4060 Offers register (ADR‑068)
- **Added:** `LeadOffer`, `LeadActivity.ActionType.OFFER` (`leads 0029`), `apps/leads/offers.py`, `apps/leads/offer_views.py` (`/api/v1/leads/offers/`), task `expire_lead_offers` + beat `lead-offer-expiry`.
- **Changed:** `apps/compliance/erasure.py` (`lead_offers_redacted`), `apps/compliance/tasks.py` (export `offers`), `apps/leads/urls.py`, `tests/test_mvp_data_protection.py` (relation coverage).
- **Tests:** `tests/test_lead_offers.py` (6).

### T‑4050 Duplicate clusters and fraud signals v2 (ADR‑069)
- **Added:** `apps/properties/duplicates.py`, `apps/properties/signals.py` (+ `PropertiesConfig.ready`), `DuplicateCluster`, `Property.duplicate_key/duplicate_cluster/duplicate_distinct`, `PropertyImage.dhash` (`properties 0051`), `apps/core/images.dhash/hamming`, tasks `refresh_duplicate_cluster`, `rebuild_duplicate_clusters` + beat, command `rebuild_duplicate_clusters`, `apps/moderation/duplicate_views.py`.
- **Changed:** `apps/core/images.sanitize_image` (dHash), photo upload stores it, `apps/moderation/checks.run` (signals v2), `apps/moderation/urls.py`.
- **Tests:** `tests/test_duplicates.py` (7); `PLAIN` allow-list entry for `Property.duplicate_key`; staged contract migrations renumbered to 0052/0053 (`tests/test_listing_contract.py`).

### T‑4051 Duplicate clusters collapsed in consumer search (ADR‑070) — session 35
- **Changed:** `apps/properties/listing_search.py` (`collapse_default`, `_group`, `_collapsed` window subquery, `_also_listed`, `copy_summary`; `Hit.also_listed/also_listed_count`; `execute(collapse_duplicates=)`; `_digest` binds cursors to collapsed vs full; `total` counts groups), `apps/properties/search_views.py` (`ListingCopySerializer`, hit fields, `collapse_duplicates` body field), `apps/properties/public_views.py` (hit fields, `collapse_duplicates` query parameter), `apps/ai/_tools_listings.py` (`also_listed_count`, `duplicates_note`), `config/settings/base.py` (`SEARCH_COLLAPSE_DUPLICATES`).
- **Tests:** `tests/test_search_duplicates.py` (11): collapse and copies, hidden prices never order the copies, shown copy by sort vs moderator canonical, invisible/non-matching copies, cursor walk in every sort, cursor binding, setting, cap, REST/public API and validation, private seller without name, AI tool count only.

### KI‑125 fix: slot ids masked as card/account numbers — session 35
- **Root cause:** found from a kept traceback (`Unknown slot.` on a well-formed id) and a 4000-id probe of `PIIMaskingPipeline`: 7 ids altered.
- **Changed:** `apps/compliance/middleware.py` (`_MACHINE_ID`: UUID or `<uuid>@YYYYMMDDTHHMMZ`, full match only; anything longer is still masked).
- **Tests:** `tests/test_viewings.py::BookTest::test_slot_ids_are_never_masked_as_card_or_account_numbers` (the exact masked id; a longer string still masked; an API booking under a masker that flags every string with a digit).

### KI‑126 (alerts half): saved-search alerts skip copies — session 35
- **Changed:** `apps/preferences/alerts.py` (`new_matches` excludes listings whose cluster has a member announced to the search or in the person's favourites/dismissals; `one_per_property` for one run; the "+" marker counts the batch before de-duplication).
- **Tests:** `tests/test_preferences.py::AlertTest` (+4): repost after an announcement, copies found together, copy of a saved or dismissed listing, setting off.

### T‑1092 Refusals raised with specific codes (ADR‑017 addendum) — session 35
- **Added:** `apps/core/errors.ApiError`; `attach_envelope` keeps the legacy `error` key for it; `apps/security/exception_handler.py` skips the auth-failure counter for it.
- **Changed:** `apps/verification/views.py` (14), `apps/users/views.py` (8 + 2 `code` keys; `_require_admin` raises), `apps/leads/admin_views.py` (6), `apps/properties/views.py` (5), `apps/audit/views.py` (2).
- **Tests:** `tests/test_error_envelope.py` (+4 `ApiErrorTest`, 1 expectation updated from `permission_denied` to `listing.admin_only`).

### T‑1091 batch 1: schema descriptions (ADR‑016 addendum) — session 35
- **Added:** `apps/verification/openapi.py`, `apps/users/openapi.py`, `apps/compliance/openapi.py`, `apps/reports/openapi.py`.
- **Changed:** their `views.py` (decorators; compliance export status now a real shape instead of a generic object), `apps/verification/serializers.py` (return type hints), `apps/users/views.py` + `urls.py` (`UserCollectionView`/`UserDetailView`; a `PATCH`/`DELETE` on `/auth/users/` was a 500).
- **Tests:** `tests/test_openapi_schema.py` (budgets 153/28 → 98/22; documented-paths test), `tests/test_user_admin_routes.py` (3).
- **Learned:** the project's `IsAdminUser` already requires role admin, so `UserListView._require_admin` is a second line only.
- **How to list what remains:** in the test image, `SchemaGenerator().get_schema(request=None, public=True)` inside `GENERATOR_STATS.silence()`, then read `GENERATOR_STATS._error_cache` / `_warn_cache` (as `tests/test_openapi_schema._build_schema` does); each "unable to guess serializer … Ignoring view" names the view class.

### T‑1091 batch 2: schema descriptions (ADR‑016 addendum) — session 35, continued
- **Added:** `openapi.py` in `apps/organizations` (views, external API, theme), `apps/agents`, `apps/payments`, `apps/whatsapp` (views + provisioning), `apps/billing`, `apps/escrow`, `apps/voice`.
- **Changed:** their views (decorators; webhooks `exclude=True`), return type hints in `organizations/serializers.py`, `organizations/external_api.py`, `escrow/serializers.py`, `voice/serializers.py`; `apps/organizations/views.py` + `urls.py` (`OrgConfigKeyView`, `AdminOrgConfigKeyView`: the `<key>/` routes shared a view with the collection, so `DELETE` without a key was a 500).
- **Tests:** `tests/test_openapi_schema.py` (budgets 98/22 → 29/11; batch-2 paths, callbacks excluded, idempotency header kept on checkout), `tests/test_org_config_routes.py` (2).
- **Learned:** `external_api.py` has a docstring that quotes `class ExternalLeadsView(APIView):`; anchor source edits on `\nclass ` at line start.

### T‑1091 batch 3: schema complete (ADR‑016 addendum) — session 35, continued
- **Added:** `openapi.py` in `apps/leads` (admin views), `apps/audit`, `apps/notifications`, `apps/properties`, `apps/ai`, `apps/config`, `apps/security`, `apps/resilience`, `apps/campaigns`, `apps/marketplace`, `apps/observability`; core view descriptions appended to `apps/core/openapi.py`; reports BI added to `apps/reports/openapi.py`.
- **Changed:** the matching views (decorators only); `swagger_fake_view` guards in `CampaignViewSet`, `ExternalPlatformConnectionViewSet`, `SyncConflictAlertViewSet`, `LeadViewSet`; return hint in `campaigns/serializers.py`; `SPECTACULAR_SETTINGS['ENUM_NAME_OVERRIDES']` (+5) in `config/settings/base.py`.
- **Tests:** `tests/test_openapi_schema.py` (budgets 29/11 → 0/0; batch-3 paths; stable enum names, no `ToEnum`).
- **Schema renames for clients:** `RoleB53Enum` → `OrgMemberRoleEnum`, `RoleC3bEnum` → `UserRoleEnum`, `StatusDf2Enum` → `AppointmentStatusEnum`, `ToEnum` → `ListingStatusEnum`; `CommissionOverrideTypeEnum` folds into `CommissionTypeEnum`.

### T‑6010 Backups and restore drill (ADR‑071) — session 35, continued
- **Added:** `scripts/ops/common.sh`, `backup.sh`, `restore_drill.sh`; `ops/systemd/realtron-{backup,restore-drill}.{service,timer}`; `apps/core/models.BackupRun` (`core 0005`), `apps/core/admin.py` (read-only), `manage.py record_backup_run`, `apps/core/backups.BackupStatusCollector`; `docs/runbooks/backups.md`; `docs/development/milestones/MILESTONE_06_PRODUCTION_READINESS.md`.
- **Changed:** `apps/core/views.py` (`/metrics/` adds the backup collector), `ops/prometheus-alerts.yaml` (group `realtron_backups`), `.github/workflows/deploy.yml` (ships the scripts and units), `docs/runbooks/README.md`.
- **Tests:** `tests/test_backups.py` (18: command validation, metrics incl. never/cached/DB error, the scripts against stub docker/gpg — encrypted output, checksum, recording, upload, retention, every failure path, drill never targets the live db, cleanup), `ops/tests/slo-rules.test.yaml` (+2 blocks), `tests/test_slo.py` (metric names).
- **Verified for real:** a throwaway compose project (db on `postgres:15-alpine`, web from the test image): migrate, seed, `backup.sh` (OpenPGP output, no `PGDMP` or SQL visible, 600/700 modes), `restore_drill.sh` (4 users / 3 organizations restored in 3–4 s), tampered file, wrong key, open key file, db down, retention and the upload hook; shellcheck clean.
- **Found while testing:** with `set -E` the failure trap also ran in the pipeline's subshells, so one failure was recorded twice; the trap now acts only in the main shell and exits 1.


### T‑6040 Release check (ADR‑072) — session 36
- **Added:** `apps/core/release_checks.py` (`Finding`, `run_checks()` in five groups: settings, frozen flags, dormant modules, migrations, Django deploy checks; a failing group becomes `<group>.error`), `apps/core/management/commands/check_release.py` (`--environment`, `--json`, `--strict`, `--verbose-ok`; `requires_system_checks = []` so every finding is reported).
- **Changed:** `scripts/deploy/remote_deploy.sh` (runs `check_release` in the new image after `migrate-uk`, before switching; builds without the command skip it), `docs/runbooks/deploy.md` (setup step 5, "Release check failed"), `GO_LIVE_CHECKLIST.md` §3 note and §72, M6 milestone, roadmap, tasks.
- **Tests:** `tests/test_release_check.py` (13: a production-like configuration passes; each frozen flag fails in production, warns on staging, fails with `--strict`; odd values count as on; review flags and org overrides warn; partner feeds listed (active, non-custom only); 20 bad settings each fail; optional settings only warn; regional clusters warn; no secret value in the JSON output; JSON shape and `--strict`; pending migrations fail; a crashing group is reported without its message), `tests/test_deploy_pipeline.py` (+2: a failed check switches nothing; the skip path for older builds; order now includes the check).
- **Verified for real:** `check_release` in the test image with `config.settings.prod` and placeholder env: 10 FAIL / 5 WARN listed by setting name, exit 1, no values printed. Before the `requires_system_checks` change Django stopped at `core.E002` and hid the rest.
- **Found while building:** org admins can PATCH `feature_deal_lock=true` on their own org config. It has no effect (escrow, AI tool registry, voice, marketplace and scrapers read the platform value only), so it is reported as a warning, not fixed; see KI‑128.

### T‑6030 Security review pass (ADR‑073) — session 37
- **Added:** `apps/security/permission_matrix.py` (endpoint enumeration incl. schema-hidden views, placeholder paths verified with `resolve()`, audience from declared permission classes), `apps/security/management/commands/permission_matrix.py` (Markdown / `--json` / `--audience`), `tests/test_endpoint_matrix.py` (6; not `tests/test_permission_matrix.py`, which is the T‑1031a membership matrix and is unchanged), `tests/test_security_review.py` (6), `docs/development/SECURITY_REVIEW.md` (scan triage, matrix, data scan, pentest scope).
- **Changed:** `apps/audit/pdf.py` (`OrgBrandContext.logo_bytes`; `logo_url` ignored, no URL fetch), `apps/audit/tasks.py` (`_read_logo` via storage, 2 MB cap; `_download_report` https-only, 20 MB cap), `apps/core/management/commands/seed_data.py` (client owner type), `.github/workflows/ci.yml` (bandit fails on medium), `# nosec <id> - <reason>` on 18 triaged lines (`apps/core/crypto.py`, `apps/core/views.py`, `check_system_health`, `sync_sanctions`, `apps/geo/{search,sql}.py`, `apps/properties/listing_contract.py`, migrations `geo 0001`, `properties 0028`, `0032`; the code is unchanged).
- **Verified:** bandit `-ll` 20 → 0; pip-audit 0 vulns (123 packages); actionlint clean; data scan on a throwaway seeded DB clean, with a positive control found.

### T‑6020 Load test vs NFR targets (ADR‑074) — session 38
- **Added:**
  - `apps/properties/management/commands/seed_load_data.py`:
    - orgs, agents and N listings through `save()`, spread over the seeded PK location tree (approximate city centres because the tree has no coordinates);
    - categories, subtypes, prices, sizes, rooms, statuses and amenities by weight, with ages spread over a year;
    - leads and enquiries, bulk-created so nothing is routed or sent;
    - flags `--skip-listings`, `--remove` and `--seed`;
    - guards: the database name must match, production is refused, and so is any database with other listings.
  - `config/settings/loadtest.py`.
  - `load_tests/nfr.js`.
  - `docs/runbooks/load-test.md`, plus its entry in the runbook index.
  - `tests/test_load_seed.py` (6 tests).
- **Changed:**
  - `apps/properties/listing_search.py`:
    - `_collapsed()` ranks clustered rows only;
    - new `_collapsed_total()`;
    - `_group()` removed.
  - `config/settings/base.py`: `CONN_MAX_AGE` (default and regional databases) reads `DB_CONN_MAX_AGE` (default 60).
  - `tests/test_search_duplicates.py`: `CollapseCostTest` checks that the window is limited to clustered rows and that the totals match on mixed data.
- **Measured:** see the load-test runbook. The root causes came from `EXPLAIN (ANALYZE, BUFFERS)` (external merge sort over 63,286 rows, 501 ms) and from server logs (all 648 daphne 500s were `too many clients already`).
- **Found while building:**
  - The tenant-domain middleware answers 404 to any host other than `REALTRON_PLATFORM_DOMAIN`, localhost or registered org domains, so the load stack sets the platform domain. The runbook notes this.
  - The Docker web server is daphne, not the gthread setup in ADR‑041 (KI‑132, owner decision).

### KI‑132 web servers, T‑6050 capacity and recovery notes, KI‑133, KI‑128 (ADR‑075) — session 39
- **Owner decisions (2026‑11‑30):** KI‑132 option A; RPO 24 h / RTO 4 h.
- **KI‑132:**
  - `docker/entrypoint.web.sh`: `WEB_SERVER` (`gunicorn` default, `daphne`, anything else exits 64, checked before collectstatic). gunicorn `config.wsgi:application`, gthread, `GUNICORN_WORKERS`/`GUNICORN_THREADS`/`GUNICORN_TIMEOUT` (2/8/120), graceful 30 s, keep-alive 5, access log. Prometheus multiprocess directory defaults to `/tmp/prometheus-web` and is emptied on start. Daphne skips collectstatic.
  - `docker/docker-compose.prod.yml`: `web` sets `WEB_SERVER: gunicorn`, 2 × 8 (the unused 4/2 is gone); new `ws` service (same image, `WEB_SERVER: daphne`, `DB_CONN_MAX_AGE: "0"`, `${WS_PORT:-8001}:8000`, media volume, healthcheck).
  - `scripts/deploy/remote_deploy.sh`: `ws` is pulled, started and rolled back with the rest.
  - `ops/targets.prod/api.yml`: `ws:8000` (label `component: ws`).
  - Runbooks: deploy.md step 1 (two upstreams, nginx and Caddy rules), backups.md (stop `ws` during a restore; the targets).
- **KI‑133:** Redis `--maxmemory-policy volatile-lru`.
- **T‑6050:** `docs/runbooks/capacity.md` (targets, RTO budget, WAL archiving path, web servers, sizing table, connection budget, PgBouncer conditions, pre-launch steps); runbook index; checklist §75.
- **KI‑128:** `OrganizationConfig.PLATFORM_ONLY_KEYS`; `OrgConfigService.get` returns the platform value for them and `set` refuses `true`; `_config_values()` in `apps/organizations/views.py` checks a whole PATCH body first (both routes) and raises `ApiError(…, 'organizations.platform_only_key')`; GET adds `platform_only_keys`; OpenAPI text. `tests/test_service_layer.py`'s cache test uses another key.
- **Tests:** `tests/test_org_config_frozen.py` (7); `tests/test_deploy_pipeline.py` gains `EntrypointTest` (4 new, stubbed `python`/`gunicorn`/`daphne`) and `WebServerComposeTest` (4), and the deploy-order checks now include `ws`.
- **Verified in a real image** (`docker build -f docker/Dockerfile.web`) on the load-test network: `web` logs `WSGIRequest` (gunicorn), `ws` logs `ASGIRequest`. An agent JWT on `/ws/agent/org/<id>/` gets 101 on `ws` and stays open; with no token it gets 403. The same upgrade request to `web` is not served as a WebSocket. Each gunicorn worker uses about 130 MB RSS. Dump and restore of the 100k-listing database (358 MB): `pg_dump -Fc` 2.3 s to 38 MB, `pg_restore` 6.2 s.

### KI‑068 faster facets — session 39
- **Changed:** `apps/properties/listing_search.py` `facets()`: one `values_list(purpose, category, subtype, bedrooms).annotate(Count('pk'))` scan, summed per field; `_top()` keeps the 15 biggest (ties by the typed value, as before); amenities by `amenity_id` without DISTINCT and one `Amenity` key lookup. New `FACET_FIELDS`, `FACET_TOP`.
- **Measured** on the 100k load DB: facets 391 → 95 ms, 320 → 85 ms, 117 → 51 ms, 396 → 94 ms (with an amenity filter), and identical output to the old queries in each case. Found KI‑134 (an unfiltered relevance search scores every row).
- **Tests:** `tests/test_listing_search.py`: `test_facets_count_each_listing_once_in_three_queries` (3 queries; parity with per-field distinct counts; null skipped; numeric ordering) and `test_facets_keep_the_top_fifteen`.

### KI‑058 document upload hardening; KI‑135 WhatsApp listing photos (ADR‑076) — session 40
- **New:** `apps/core/documents.py`: `sniff_document`, `check_pdf`, `sanitize_document` → `CleanDocument` (`content` `<uuid>.<ext>`, detected `content_type`, `size`, `sha256`, `data`, `is_pdf`), `DocumentRejected`, `FORBIDDEN_PDF_NAMES`, `PDF_INFLATE_BUDGET`.
- **Changed:**
  - `apps/core/validators.py` `validate_document(file, field_name='document')` keeps the declared-type and size checks, then returns the `CleanDocument`. Failures become `ValidationError({field: msg})`. It has no caller yet; it is ready for a web document upload.
  - `apps/whatsapp/router.py`:
    - `_handle_image` sanitises before `verify_document_image` or `chat_with_image`, refuses with a safe reply, and refuses a PDF where a photo was expected.
    - The document branch refuses PDFs that fail `_document_refusal`.
    - `_handle_listing_photo` uses `sanitize_image` with a thumbnail and stores width, height, size, sha256 and dhash. It refuses a photo that is already on the listing.
  - `apps/whatsapp/media_services.py` `_clean()`: images and PDFs are sanitised before Cloudinary. A refusal raises `MediaCorruptedError`, which the tasks log before routing. The result carries the clean bytes and the detected type.
- **ClamAV (owner decision):** `apps/core/malware.py` (`enabled`, `scan`, `ScannerUnavailable`); `documents._scan` for PDFs (fail closed); settings `CLAMAV_HOST` (''), `CLAMAV_PORT` (3310), `CLAMAV_TIMEOUT` (15 s); compose service `clamav` + volume `clamav_db`, `CLAMAV_HOST: ${CLAMAV_HOST-clamav}` and `depends_on clamav: service_started` on web, worker, worker-hr; `.env.example` (commented out, so production keeps the compose default). `tests/test_malware_scan.py` (6) with a fake clamd on localhost: chunked stream received intact, FOUND, ERROR reply, unreachable port, images not sent.
- **KI‑055:** `CanManageListing` + `get_permissions` for `update`/`partial_update` in `apps/properties/views.py`. `tests/test_listing_edit_rights.py` (5): the listing agent edits their draft; owner and admin edit; another agent in the org, a client and the org owner (not the listing owner) get 403/404; the listing agent cannot delete; `owner` stays read-only.
- **Tests:** `tests/test_document_uploads.py` (30 tests, 25 subtests): sniffing; plain PDF unchanged; OpenAction to a page allowed; 7 active-content forms; hex-escaped names; EmbeddedFile stream; JS inside a Flate ObjStm and a harmless one; LZW ObjStm; inflate budget; damaged stream; `/Length` smuggling (checked by mutation: it fails with the guard disabled) and binary look-alikes; encryption; header offset, truncation and appended data; image re-encode (no EXIF/GPS/appended PHP); type mismatch and aliases; size/empty/unsupported/broken; file objects; `validate_document`; router OCR and chat paths; refusals before the LLM; `route()` refusing a Launch PDF; listing photo sanitised and duplicate refused; archiver clean bytes, refusals and pass-through.

### KI‑134 newest first for an empty search (ADR‑077) — session 40
- **Changed:**
  - `apps/properties/models.py`: `listed_at_key()`, and `Meta.indexes` gains `prop_newest_idx`.
  - New migration `properties/0052_newest_index.py`: `AddIndexConcurrently`, `atomic = False`, frozen expression.
  - `apps/properties/listing_search.py`: `narrows()`; `execute()` maps an empty relevance search to `newest`; `SearchResult.sort`; `_sort_key('newest')` uses `listed_at_key()`.
  - `search_views.py` and `public_views.py`: response field `sort`.
  - Staged migrations renamed to 0053/0054 (dependencies, README, `tests/test_listing_contract.py`).
- **Tests:**
  - New `tests/test_search_empty.py` (8 tests, 30 subtests): every criteria leaf classified; each narrowing field narrows; neutral fields do not; empty search ordered newest first despite scores; criteria keep relevance; explicit sorts kept; cursor pages; both APIs report `sort`; the main query's plan can use `prop_newest_idx`.
  - `tests/test_listing_search.py::test_cursor_is_bound_to_the_search` now uses a criterion, because an empty relevance search and an empty newest search are the same search.
- **Measured** on the 100k load DB with `execute()` in process (numbers in ADR‑077). Not re-run: the k6 HTTP mix (`load_tests/nfr.js`), which needs a rebuilt web image.

### KI‑136 org admins, KI‑112 deletion everywhere, KI‑127 S3 backups (ADR‑078) — session 40
- **KI‑136:**
  - `apps/properties/lifecycle.py`: `ORG_MANAGER_ROLES`, `org_admin_of`, `org_admin_q`; `can_manage` uses them.
  - `apps/properties/views.py` `_manage_q`.
  - `apps/moderation/services.py` `decide` (`is_staff`; own-organization refusal).
  - `tests/test_listing_edit_rights.py`: `OrgAdminRightsTest` (5): owner/admin PATCH and transitions; team manager, another org's admin and an inactive admin refused; private listings excluded; no delete; a moderator who is the org's admin cannot decide. The KI‑055 test no longer expects the org owner to be refused.
- **KI‑112:**
  - `apps/compliance/views.py` `DataDeletionView`: no GDPR gate, dedup, `on_commit`.
  - `apps/compliance/openapi.py`: 200 instead of 404.
  - `tests/test_owner_decisions_s28.py`: `test_deletion_is_open_in_every_market_and_queues_once`. `tests/test_mvp_data_protection.py` no longer patches the gate.
- **KI‑127:**
  - New `scripts/ops/upload_s3.sh` and `ops/s3-lifecycle.json`; `.github/workflows/deploy.yml` copies them; `docs/runbooks/backups.md` step 4/4a.
  - New `tests/test_backup_upload_s3.py` (7 tests, fake docker).
  - **Verified for real:** the script against `adobe/s3mock` with the real `amazon/aws-cli:2.22.35`. Daily and monthly copies were size-verified and the downloaded sha256 matched. The lifecycle JSON was accepted and read back (35 / 400). shellcheck is clean.

## Session 40 (cont.): T‑4040b/c, pgvector everywhere and cited knowledge answers
- **T‑4040b (ADR‑079):**
  - `docker/Dockerfile.db` takes `BASE_IMAGE`: `postgres:15.20-alpine` for production (the data needs no conversion, checked by simulation and amcheck), `postgis/postgis:15-3.5-alpine` for tests, CI, e2e and dev.
  - CI pushes a content-addressed `db` image; the deploy pulls it as `realtron-db:current` (`pull_policy: never`).
  - `.github/actions/start-db` serves `ci.yml` and `ai-evals-live.yml`.
- **T‑4040c (ADR‑080):** `apps/ai/{vector,embeddings,knowledge_store,_tools_knowledge}.py`, `apps/ai/management/commands/ingest_knowledge.py`, migration `ai 0013_knowledge_chunks`, `apps/infra/db_router.PRIMARY_ONLY`, settings `GEMINI_EMBEDDING_MODEL`/`KNOWLEDGE_*`, flag `feature_market_knowledge`, `agent.system` v11, a deploy step and `docs/runbooks/knowledge.md`. Tests: `tests/test_knowledge_rag.py` (23) and 5 more deploy tests.


## Session 41: KI‑104, KI‑101 (two items), KI‑058 follow-ups, T‑4040d
- **KI‑104 (ADR‑082):** `apps/escrow/models.py` adds `seller_token_hash` (`db_column='seller_confirmation_token'`), `hash_seller_token` and `check_seller_token` (constant time; a plain legacy value is still accepted while the rollout runs).
  - Migration `escrow 0009_hash_seller_token`: the field is renamed in state only, the column is widened to 64 characters, and existing codes are hashed.
  - `apps/escrow/views.py` stores the hash and checks through the model.
  - Tests: new `tests/test_deal_seller_token.py` (9 on the hash and the confirm endpoint). `tests/test_outbox_adoption.py` now reads the code from the message. The `test_mvp_data_protection` PLAIN entry now says "keyed hash".
- **KI‑101, legacy listing text:** `apps/properties/serializers.py` `PublicTextMixin` on `PropertyListSerializer` and `PropertyDetailSerializer`.
  - It applies `public_text` to title, description and image caption/alt text, unless the viewer manages the listing (detail: `can_manage` or the exact-point rule; list: the exact-point rule).
  - New `tests/test_legacy_listing_redaction.py` (4).
- **KI‑101, deal locks:** `apps/escrow/serializers.py`, `apps/escrow/views.py` (a `DoesNotExist` race returns 400) and `apps/ai/_tools_deals.py` use `Property.objects.visible_to(<viewer org>)`. Tests: `DealLockVisibilityTest` (4) in `tests/test_deal_seller_token.py`.
- **KI‑058 follow-ups:**
  - `apps/core/release_checks.py` warns on an empty `CLAMAV_HOST`; `tests/test_release_check.py` is updated.
  - `DocumentRejected.reason` is set at each refusal site. `sanitize_document` counts refusals in `realtron_documents_rejected_total{reason}` (`apps/core/metrics.py`).
  - `DocumentRefusalMetricTest` (2) in `tests/test_document_uploads.py`.
- **T‑4040d (ADR‑081):**
  - New `apps/ai/knowledge_views.py` (`OrgKnowledgeView`, `OrgKnowledgeSourceView`, `KnowledgeUploadSerializer`) and the routes in `apps/ai/urls.py`.
  - OpenAPI in `apps/ai/openapi.py`: the `AI knowledge` tag and an explicit `operation_id` for the list.
  - `apps/ai/knowledge_store.py`: `RegionRefused`, public `check_org`, `ingest(embed=False, max_passages=…)`, `pending_for`, `org_sources`, `delete_org_source`.
  - `apps/ai/tasks.py` `embed_org_knowledge_task`; `apps/core/throttles.py` `KnowledgeUploadThrottle`.
  - Settings: `KNOWLEDGE_ORG_MAX_CHARS`, `_SOURCES`, `_PASSAGES` and the `knowledge_upload` rate.
  - New `tests/test_org_knowledge_api.py` (17).
- **Found by the first full run (14 failures, fixed):**
  - Deal-lock fixtures in `test_deal_lock`, `test_compliance_views`, `test_sepa_payments` and `test_stripe_deal_lock` locked sandbox listings (platform demo or sandbox-org listings), which the KI‑101 change now correctly refuses. They now use the new `tests/factories.make_live_property`.
  - `test_form_masking`: the knowledge view had its own parser list without the masked form parsers (KI‑094). It now uses the defaults. A file's text is PII-masked like a JSON `text` field (`_mask_like_a_body`), and a new test checks both give the same result.

## Session 42: NFR load re-run, KI‑101 saved-search passes
- **Load re-run (session 40 follow-up):**
  - `realtron-web:s41` was built from `docker/Dockerfile.web`. The root `Dockerfile`, tried first, runs `runserver`.
  - `realtron-db:load` was built from `docker/Dockerfile.db` (production base).
  - The 100k load DB moved to that image on its existing volume: 100,000 listings, 84,988 published, pgvector 0.8.0. `ai 0013` and `escrow 0009` were applied.
  - k6 `nfr.js` ran at 20–120 req/s. Results are in `docs/runbooks/load-test.md` (session 42); capacity planning is updated in `capacity.md`, ADR‑074 and the go-live checklist ("Capacity measured").
  - Found during the run: a 151 s macOS idle sleep on battery produced one 2 min 28 s request and one `EOF`. It was confirmed with `pmset -g log` and the 149 s gap in the server log. The run was repeated under `caffeinate -i`.
- **KI‑101 (ADR‑083):**
  - `apps/preferences/alerts.py` `run_due(limit, budget_seconds)` loops batches with a per-pass `tried` set.
  - New setting `SAVED_SEARCH_RUN_BUDGET_SECONDS` (600).
  - `tests/test_mvp_listings_alerts.py`: the backlog test now uses `budget_seconds=0`, plus 2 new tests (several batches in one pass; a held or failing search is tried once).

## 2026-11-30 — Session 43
- **Owner decisions round 4 (ADR‑085):**
  - Sizing: `docker/docker-compose.prod.yml` `db.command` with `${PG_*:-default}` flags and `web` `GUNICORN_WORKERS/THREADS` from `.env`; `.env.example` block; `capacity.md` updated. `tests/test_deploy_pipeline.py`.
  - KI‑140: `apps/escrow/views.py` (`seller_code_required`), `apps/escrow/openapi.py`. `tests/test_deal_seller_token.py`.
  - KI‑142: `PRIVACY_MASK_FIELD_ALLOWLIST` entry for `POST /api/v1/ai/knowledge/`. `tests/test_pii_field_allowlist.py`, `tests/test_org_knowledge_api.py`.
  - KI‑101: `apps/reports/tasks.py` `_sees_owner_flags`, `support_review`, non-detail risk line. `tests/test_report_blacklist_visibility.py`; `test_mvp_data_protection` uses a staff requester.
  - KI‑141: `requirements/base.txt` `pypdf==7.1.0`; `apps/ai/knowledge_files.py` (`text_from_upload`, `FileRefused`); serializer uses it; OpenAPI text. `OrgKnowledgePdfTest` (6 tests).
- **M5:** `milestones/MILESTONE_05_EXPANSION.md`; roadmap and tasks rows.
- **T‑5011 (ADR‑084):** `apps/core/arabic.py` (`fold`, `SQL_FUNCTION`); `properties 0053` (function, trigger, Arabic-row backfill, non-atomic); `text_search.build_prefix_tsquery` folds; `test_search_indexes` expectation for Urdu kaf; staged contract migrations → 0054/0055 and their test and README. `tests/test_arabic_search.py` (7 tests, SQL/Python parity).
- **T‑5012 (ADR‑086):** `apps/locations/services.py` (`normalise` folds Arabic; `alias_matches`), `views.py` (alias prefixes in the autocomplete), `apps/properties/criteria.py` `_match` (aliases of any level), `locations 0004_arabic_place_names`. `tests/test_arabic_places.py` (7 tests).
- **T‑5013a (ADR‑087, KI‑143):** `apps/core/arabic.has_arabic_script`; `guardrails.inspect` checks the folded message too, plus Arabic injection wording; `criteria._SUBJECTIVE_AR/_PROXIMITY_AR`; `untrusted._DIRECTED_AR`; `grounding._arabic_numbers` and Arabic room/bath/verified/hedge words. 43 Arabic cases in `evals/data/{safety,fairness,indirect,grounding}.jsonl`; `offline.ARABIC_SUITES`; `tests/test_ai_evals.py` gate; `FoldedPatternSpellingTest`.
- **Owner decisions round 5** recorded (ADR‑088, memory `owner-decisions-2026-11-30-e`).
- **T‑5015 (ADR‑088):** `MarketConfig.rent_period`; `criteria.rent_period`, `rent_cheques_min`, AE yearly default period; `listing_search.shown_price/rent_terms/price_text`, `summary` `price_display`/`rent_terms`, cheque filter; `grounding._period_amounts`; AI tools `min_cheques`, `clear=cheques`; public `min_cheques`. `tests/test_ae_rent.py` (7 tests); `test_search_empty` table.

## 2026-12-01 — Session 44: global launch backlog (ADR‑089)
- **T‑5101** `config/settings/base.py` (Stripe/price/identity settings), `apps/config/services.stripe_secret_key`, five Stripe call sites, `release_checks` Stripe findings; `tests/test_provider_settings.py`.
- **T‑5102** `apps/whatsapp/resend.py`, `resilience/fallbacks.py` (time/kind, `buffered_org_ids`), `whatsapp/tasks.resend_buffered_replies`, metric, beat; `tests/test_whatsapp_resend.py`.
- **T‑5103** `apps/ai/context.py` (`_market_tool_enabled`; no static pack or tax line while the tool is on); tests in `test_ai_workflow_integration.py`.
- **T‑5014** `apps/markets/licensing.py`, `Organization.license_number` (`organizations 0029`; staged drop renumbered to 0030), `lifecycle.publish_problems`, org serializer ORN check, `lister.licences`; `tests/test_licences.py`.
- **T‑5104** `apps/markets/fx_ecb.py`, `import_fx_rates --ecb`, `markets/tasks.import_ecb_fx_rates`, FX release warning; `tests/test_fx_ecb.py`.
- **T‑5105** `moderation.MarketModerator` (`moderation 0003`), scoped queue/detail/decision, `IsGlobalModerator` for threads and duplicates, admin; `MarketModeratorTest`.
- **T‑5106** `preferences.ActivitySignal` (`preferences 0002`), `note_view`/`note_search`, `POST /me/preferences/activity/`, AI tool hooks, purge/erase/export; `ActivitySignalTest`.
- **T‑5107** `apps/billing/manual.py`, `ManualInvoice` (`billing 0003`) + admin, gateway routing and per-currency price, invoice terms, `billing.tasks.expire_manual_plans`; `tests/test_billing_markets.py`.
- **T‑4070** `verification.ai` (per-field confidence), `DocumentScan` review fields (`verification 0010`), `DocumentScanReviewView`, no auto-pass; `tests/test_document_review.py`.
- **T‑4080** `geo.PointOfInterest` (`geo 0002`), `apps/geo/poi.py`, `import_osm_pois` command and weekly task, `criteria.Near` + free-text mapping, `listing_search` filter, `nearby` facts (public detail, AI details), tool `near`; `tests/test_poi.py`.
- **T‑4100** `notifications.PushDevice` + `push_enabled` (`notifications 0007`), `notifications/push.py`, `send_push` task, devices endpoint, `viewings/ics.py` + `calendar.ics`; `tests/test_push_calendar.py`.
- **T‑5108** CA pack (`apps/markets/ca/*`, `calculators/ca.py`), GB SDLT 2025, pack metadata (all five), ingest defaults, pack release warnings, `Location.timezone` (`locations 0005`), US/CA place seed (`locations 0006`), `viewings.services.listing_timezone`; `tests/test_market_packs.py`.
- **T‑5016** `apps/markets/readiness.py`, `check_release --market`, `seed_staging`, `markets 0006` (US/CA schemas, AE Arabic, CA beta); `tests/test_staging_readiness.py`.
- **T‑5013b** `arabic_review_sheet` command → `docs/reviews/arabic_review_sheet.csv` (59 rows).



## 2026-12-01 — Session 45: non-owner backlog and AI specialist reviews (ADR‑090)
- **KI‑045** `apps/audit/markets.py` (new), `audit/services.py` (`_audit_country` with city precedence, `_run_market`, country-filtered benchmarks), `audit/tasks.py`, `audit/pdf.py`, `ai/tools.generate_property_audit` (currency, sqft), `ai/proposals.py`, `markets/calculators/ae.py` (emirate fees); `tests/test_audit_markets.py`.
- **KI‑057** `users/authentication.py` (CSRF on the underlying HttpRequest, 403); `tests/test_cookie_csrf.py`, `test_mfa.py` adjusted.
- **KI‑084** `compliance/management/commands/purge_cloudinary_exports.py`, `release_checks.check_third_party_data`; `tests/test_purge_exports.py`.
- **KI‑069** `properties/lifecycle.publish_problems`. **KI‑053** `tests/test_seed_data.py`. **KI‑020** `ai/service.py`, `ai/agent.py`. **KI‑059** prompt `document.ocr.whatsapp`, `agent.verify_document_image`. **KI‑092** `ai/scoring.ocr_document`, `verification/tasks.py`. **KI‑082** `ai/grounding.py` (basis amounts, comparison claims).
- **KI‑086** `PropertyImage.content_flags/content_checked_at` (`properties 0054`, `ai 0014`), prompt `image.review`, `moderation/images.py`, tasks + beat, signal, `checks.run`, `queue_unreviewed_listings`; contract migrations renumbered 0055/0056. Tests: `tests/test_backlog_s45.py`.
- **Market packs** `apps/markets/{pk,ae,gb,us,ca}/knowledge.py` reviewed (AI specialist review label); `pk/tax.py` (236C/236K/CGT by regime, SystemConfig overrides), `calculators/pk.py` (no 7E, stamp 1%, 14.5% indicative, Apni Chhat Apna Ghar), `calculators/ae.py` and `ca.py` messages, `registry.py` + `markets 0007` (PK tax label), `reports/tasks._content_tax_advisory` (CGT on the gain), `ai/_tools_financial.py` (`raw`), `ai/service.py` (PK advance-tax lines), menus in `ai/agent.py` and `whatsapp/router.py`. Tests: `test_fbr_calculator` (rewritten), `test_market_registry`, `test_report_tasks`, `test_comparison_narrative`, `test_ai_workflow_integration`, `test_llm`, `test_market_packs`.
- **Arabic** `docs/reviews/arabic_review.json` (new), `arabic_review_sheet` (per-case expectations, merges answers, `--review`), sheet regenerated (64 rows), `locations 0007_arabic_alias_review`.

## 2026-12-02 — Session 46: frontend backend gaps FBG‑001…061 (ADR‑091)
- **Session and users (FBG‑001/035/021/039/014):** `apps/users/session.py` (`SessionSerializer`, `memberships_of`), `User.locale/time_zone` (`users 0016`), `apps/users/admin_views.py` (platform role, MFA reset, deactivate), `apps/users/link_tokens.py` + `LinkTokenExchangeView`, `users/openapi.py`, `users/authentication.py`.
- **Scoping (FBG‑002/049/009/037/046/054):** `apps/core/scope.py`, `apps/leads/scope.py`; lead, contact, report, dashboard and listing views; `permissions` / ownership fields on lead and listing rows.
- **Leads and calendar (FBG‑015/022/045/057/058/008/055/056/061/034/041/044):** `apps/leads/list_filters.py` (filters, `q`, ordering, cursor; `leads 0030` indexes), activities feed and notes, status/notes activity in `services.py`/`signals.py`, pipeline board paging and filters, appointment range/agent/ordering and `calendar.ics`, `upcoming` with rescheduled, task `lead_name` and `assignees/`, routing field PATCH (`assignment.py`, audited), `organization_id` on rows, `apps/leads/client_context.py`.
- **WhatsApp and inbox (FBG‑005/006/012/013/016/017/018/025/026/042/043/047/059/060):** `apps/leads/messaging.py` (send, template, listing card, Idempotency‑Key; `leads 0031`), `apps/whatsapp/{control,delivery,statuses,inbox,inbox_views,inbox_urls,interactive,optout}.py`, `WhatsAppSession` control/hand‑off/window/opt‑out fields and `InboxReadMarker` (`whatsapp 0014`), `client.send_image`/buttons, `router.py` greeting and keywords, `apps/markets/greetings.py`, `apps/core/{realtime,presence}.py`, `whatsapp/consumers.py`.
- **Platform (FBG‑004/010/011/020/023/024/036/038/040/048/050/051/052/053):** `apps/markets/{views,urls}.py`; `billing/views.py` plans and usage limits, `billing/admin_views.py`; `apps/organizations/personal.py` + `create_personal_orgs` (`organizations 0030`); `apps/core/global_search.py`; `apps/reports/exports.py` (`reports 0003`); listing bulk transition, `expires_before`, `agent`, admin create, create returns detail, verification de‑dup + list; `core/permissions.platform_roles`.
- **Notifications (FBG‑007):** `event`, `path`, `entity`, `organization_id` (`notifications 0008`); `notification.created` event.
- **Deploy (FBG‑027/028):** `OPENAPI_SCHEMA_PUBLIC` release warning, `AUTH_COOKIE_DOMAIN`, `ALLOWED_FRONTEND_ORIGINS`, `apps/core/ws_origin.py` in `config/asgi.py`; `.env.example`.
- **Tests:** `tests/test_fbg_{session,scoping,crm,whatsapp,platform,admin}.py` (60 tests); older tests updated where expectations changed.
- **Fixes after the first full run (10 guard failures):** public allow‑list for the four new public endpoints (`test_endpoint_matrix`); staged contract migration renumbered to `0031_drop_admin_user`; `ConversationMessage.idempotency_key` and the two team‑member relations classified (`test_mvp_data_protection`); `OrgBillingStateSerializer` for the schema (OpenAPI budget and both release‑check tests); billing usage back to owner/org admin only (`test_permission_matrix`, T‑1031b); `PKR`/`PK` literals replaced with market helpers in `billing/views.py`, `whatsapp/optout.py`, `whatsapp/router.py` (`test_markets` ratchet).

## 2026-12-03 — Session 47: frontend backend gaps FBG‑063…085 (ADR‑092)
- **New files:** `leads/manual.py`, `whatsapp/{numbers,automation}.py`, `whatsapp/management/commands/confirm_wa_numbers.py`, `compliance/consent.py`, `users/sessions.py`, `tests/test_fbg_session47.py`.
- **Migrations:** `users 0017`, `organizations 0031` (stops if two organizations share a number), `organizations 0032` (data), `leads 0032` (message view).
- **Staged contract migration** renumbered to `0033_drop_admin_user`.

## 2026-12-08 — Session 48: frontend backend gaps FBG‑086…109 (ADR‑093)
- **New files:** `whatsapp/inbox_schema.py`, `tests/test_fbg_session48.py`.
- **Auth:** `users/views.py` (org sign-up resend through `otp/send/`, login throttles, refresh `user_inactive`, user admin paging/writes/no delete), `users/admin_views.py` (`reactivate/`), `users/serializers.py` (`UserAdminListSerializer`), `organizations/serializers.py` (password validators), `core/throttles.py`, `core/errors.py`, `security/exception_handler.py` (`retry_after`).
- **Billing:** `billing/ledger.py` (database counts).
- **WhatsApp:** `leads/messaging.py`, `whatsapp/views.py` (templates), `whatsapp/consumers.py` (any membership, 4003 after accept), `whatsapp/inbox_views.py`.
- **Listings and public pages:** `properties/{public_listings,public_views,comparison,comparison_views,lifecycle,views}.py`, `preferences/views.py`, `viewings/views.py`.
- **Moderation:** `moderation/views.py` (photos, facts), `moderation/duplicate_views.py` (schema).
- **Admin:** `core/permissions.py`, `organizations/{views,urls,openapi}.py` (roles, reasons, audit, members), `agents/{views,openapi}.py`, `verification/{views,openapi}.py`.
- **Settings:** `CORS_EXPOSE_HEADERS` + `Retry-After`; throttle rates `login_account`, `login_ip`; `WHATSAPP_PUBLIC_NUMBER`; PII allow-list for `seen`.
- **Tests changed:** `test_billing`, `test_fbg_whatsapp`, `test_user_admin_routes`, `test_admin_org_management`, `test_agent_handover`, `test_openapi_schema`, `test_viewings`.
- **No migrations.**

## 2026-12-08 — Session 49: frontend backend gaps FBG‑110…124 (ADR‑094)
- **New files:** `ai/ops_schema.py`, `compliance/migrations/0007_screening_review.py`, `tests/test_fbg_session49.py`.
- **Fraud:** `verification/views.py` (blacklist audit, reason, phrases), `verification/services.py` (phrase lookup), `verification/openapi.py`.
- **Compliance:** `compliance/models.py` (review fields), `views.py` (shared list/export filters, review, `rtbf/` list, refusal codes, sanctions audit), `erasure.py` (`refusal_code`), `urls.py`, `openapi.py`.
- **Config:** `config/views.py` (`PlatformSystem`, frozen flags, audit, effective values), `config/services.py` (`effective`), `config/models.py` (`ENV_ONLY_KEYS`, `openai_api_key`), `config/openapi.py`; setting `CONFIG_UNFROZEN_FLAGS`.
- **Ops:** `resilience/views.py` (reset audit), `resilience/resilience_engine.py` (ISO time), `security/models.py` (`verify_recent`), `security/views.py` (count, `ip` check), `security/openapi.py`.
- **Schema:** `ai/ops_views.py`, `markets/views.py`, `core/audit_views.py`, `whatsapp/inbox_schema.py`, shared-dict copies in `compliance`, `whatsapp`, `reports` openapi.
- **Tests changed:** `test_verification_input`, `test_mvp_data_protection` (blacklist reason; `reviewed_by` relation kept), `test_query_param_validation` (chain-verify count). `security/permission_matrix.py` no longer imports the removed config `IsAdmin`.

## 2026-12-09 — Platform WhatsApp number becomes a concierge (owner decision 2026‑12‑09)
- **Why:** a message to the platform number (no organization owns it) got the full property assistant: the agency menu, cross-agency property search, and a lead that the first agency the person later messaged took over. Owner decision: the platform number is a concierge, not an agency.
- **New:** `apps/ai/platform_concierge.py` (prompt `platform.system` v1; greeting; listing reference → agency number or `create_enquiry` with YES consent; "support" → platform staff handoff + in-app notice to admins; model turn offered only `create_enquiry` and `ask_platform_support`). SystemConfig `platform_assistant_facts` overrides the default facts; optional settings `PLATFORM_PRICING_URL` / `PLATFORM_SIGNUP_URL` (default `FRONTEND_URL` + `/pricing`, `/signup`).
- **`ai/service.py`:** `process(..., platform=True)` answers through the concierge after kill switch, consent, confirmation and input guardrail; output guardrail on model replies.
- **`whatsapp/router.py`:** one `WhatsAppSession` per person **and number** (was one per phone, its organization switched to whichever agency wrote last); no lead, directory handler, photo/document download, vision or listing-photo state on the platform number; `menu`/`reset` show the concierge greeting; no agent-room broadcast without an organization.
- **Tenant fixes:** `connect_to_agent` picks only the chat organization's own active, verified agents (was any agency's, or a freelancer) and refuses on the platform number; its lead is the organization's. `upsert_lead` no longer gives an unscoped lead to an organization. `request_handoff_for_phone(…, org=)` and `is_within_24h_window(phone, org_id)` look at the chat with that number only (client and resend pass it). `visible_sessions` hides platform-number chats from everyone but platform admins.
- **Tests:** new `tests/test_platform_concierge.py` (19). Changed: `test_agent_handover` (confirm the org number, FBG‑070), `test_fbg_whatsapp` (handoff names the org), `test_whatsapp_resend` (window stub takes the org), `test_document_uploads` (dangerous PDF routed on an agency number), `test_sandbox_contacts` (org set directly; takeover removed).
- **No migrations.**

## 2026-12-10 — Session 50: frontend backend gaps FBG‑126…135 (ADR‑095)
- **New files:** `tests/test_fbg_session50.py`.
- **Auth:** `users/views.py` (`CsrfTokenView.throttle_classes = []`, FBG‑126).
- **Verification:** `verification/views.py` (documents paged), `serializers.py` (`registration_number`, `issue_date`), `openapi.py` (FBG‑127).
- **AI ops:** `ai/ops_views.py` (`limit`/`offset` declared, `available_suites`), `ai/ops_schema.py` (typed suites, failures, run request) (FBG‑128).
- **Observability:** `observability/metrics_collector.py` (time‑scored samples, windowed percentiles, real DLQ, `get_reserved_tasks`), `views.py`, `openapi.py`, `middleware.py` (webhook latency) (FBG‑129).
- **Reports:** `reports/views.py` (revenue `by_currency`, `my-stats` org scope, `interval` series), `reports/openapi.py` (revenue, generate inputs, typed performance reports, leaderboard period), `reports/performance.py` (`series`), `reports/bi_views.py` + `reports/analytics_engine.py` (leaderboard by membership and period), `agents/stats.py` (`compute_leaderboard` org/period filters) (FBG‑130, 135).
- **Alerts:** `notifications/services.py` (`platform_admins`, `notify_platform_admins`), `ai/tasks.py`, `ai/guardrails.py`, `whatsapp/tasks.py`, `compliance/tasks.py`, `ai/token_governor.py`, `compliance/compliance_service.py` (FBG‑131).
- **Listings:** `properties/views.py` + `openapi.py` (market trends by purpose/price type/currency, `purpose` filter) (FBG‑132).
- **Audit:** `audit/views.py` (`AuditPdfDownloadView`, `_BenchmarkValues`), `urls.py`, `openapi.py` (FBG‑133).
- **Tests changed:** `test_observability` (collector f/h, metrics keys).
- **No migrations.**

## 2026-12-10 — Session 51: frontend backend gaps FBG‑136…156 (ADR‑096)
- **New files:** `ai/search_parse.py`, `leads/saved_listing_views.py`, migrations `reports/0004_report_organization.py` and `leads/0033_lead_saved_listings.py`, `tests/test_fbg_session51.py`.
- **Verification:** `verification/views.py` + `openapi.py` (`verification=none`) (FBG‑136).
- **Reports:**
  - `reports/analytics_engine.py`: `compute_funnel_steps`, calendar months for WhatsApp tokens.
  - `reports/bi_views.py`: funnel `period`.
  - `reports/listing_performance.py`: `scope_q`.
  - `reports/views.py`: bot report per organization and period, `_PlatformOrOrgReports`, `reports/mine/` organization filter and `download`.
  - `reports/models.py`: `Report.organization`.
  - `reports/tasks.py`: `report.ready` / `report.failed` with a path.
  - `reports/exports.py`: filter checks, `_safe` keeps phones and numbers.
  - `core/throttles.py`: `report_export` scope.
  - `reports/openapi.py`.
  - Gaps FBG‑137, 138, 141, 142, 143.
- **WhatsApp:** `whatsapp/control.py` (hand‑off request activity; release and revert clear `copilot_active`), `copilot_stream.py` (suggestions from the conversation), `consumers.py` (holder only, connection count), `tasks.py` (FBG‑141, 153, 154).
- **AI:**
  - `ai/views.py` + `cost_views.py`: viewers, `stopped`.
  - `ai/openapi.py`.
  - `ai/lang.py`: web languages, `western_digits`.
  - `ai/comparison_narrative.py` and `investment_commentary.py`: prompts v2 with language.
  - `ai/prompts.py`: `search.parse` v1.
  - `ai/pending_views.py` + `confirmation.py`: fields, 409 `status`, `pending_action.created`.
  - `core/realtime.py`: docstring.
  - Gaps FBG‑139, 140, 147, 149, 151, 152.
- **Listings:**
  - `properties/serializers.py`: `assigned_agent` org check.
  - `markets/licensing.py`: codes.
  - `core/errors.py`: `field_codes`.
  - `moderation/views.py`: facts.
  - `properties/listing_search.py`: reason codes, sizes.
  - `search_views.py`: `SearchListing`, codes, `SearchParseView`.
  - `public_views.py`, `comparison.py`, `comparison_views.py`.
  - `investment.py` + `investment_views.py`: return with the loan repaid, codes, typed.
  - `config/urls.py`: `search/parse/`.
  - Gaps FBG‑144…151.
- **Leads:** `leads/models.py` (`LeadListing`), `urls.py`, `contacts.py` + `contact_views.py` (`last_message_at`, ordering, tags), `serializers.py` (`contact_id`), `offer_views.py` (`lead_name`) (FBG‑148, 155, 156).
- **Settings:** `REPORT_EXPORT_RATE`, `SEARCH_PARSE_RATE`; `ENUM_NAME_OVERRIDES` (`LanguageEnum` pinned, four new enums).
- **Tests changed:**
  - `test_copilot_stream`: holder set, cards from a stubbed search.
  - `test_mvp_data_protection`: `LeadListing.lead` erased.
  - `test_public_listings`: `size_value`, `size_unit`.

## 2026-12-11 — Session 52: frontend backend gaps FBG‑157…161 (ADR‑097)
- **New files:** `core/dates.py`, migration `agents/0017_freelance_licence_to_agent.py`, `tests/test_fbg_session52.py`.
- **Agents:**
  - `agents/serializers.py`: `languages` (codes, `LANGUAGE_CODES`) and `years_experience` (FBG‑157).
  - `agents/views.py`: `FreelanceProfileView` GET/POST on `Agent.license_number` (FBG‑158); `AgentStatsView` by membership (FBG‑160).
  - `agents/stats.py`: `organization` filter, `organization_id`.
  - `agents/models.py`: `FreelanceAgentProfile` marked retired.
  - `agents/openapi.py`.
- **Dates (FBG‑159):** `leads/list_filters.py` (`_when`); `core.dates` used in `leads/views.py` (activities `before`, reschedule), `properties/views.py` (`expires_before`), `campaigns/views.py`, `leads/contacts.py` (cursor).
- **Leads (FBG‑161):** `leads/admin_views.py` (`MERGE_ROLES`, `_platform_or_org`, organization‑scoped duplicates and merge), `leads/openapi.py`.
- **Tests changed:** `test_freelance_profile` (rewritten for the retired profile).

## 2026-12-11 — Session 53: frontend backend gaps FBG‑162, FBG‑163 (ADR‑098)
- **New file:** `leads/merge.py` (`MOVED`, `move_everything`).
- **Leads (FBG‑162):** `leads/admin_views.py` (`MergeLeadsView` locks both leads, moves everything, answers `transferred`), `leads/openapi.py`.
- **Schema (FBG‑163):** `config/settings/base.py` (`ENUM_NAME_OVERRIDES`), `agents/openapi.py` (`FREELANCE_STATUSES`).
- **Tests:** `test_lead_merge` (+6), `test_openapi_schema` (+1).

## 2026-12-11 — Session 54: frontend backend gaps FBG‑164…168 (ADR‑099)
- **New files:** `ai/copy_checks.py`, `tests/test_fbg_session54.py`.
- **Listing assistant (FBG‑164):** `ai/listing_assistant.py`, `ai/lang.py` (a value that is not text → 400), `properties/assistant_views.py`; eval suite `listing_copy` covers Arabic and more Urdu.
- **Fraud desk (FBG‑165):** `verification/services.py`, `views.py`, `openapi.py`; `ai/scoring.py`, `ai/prompts.py`.
- **Knowledge (FBG‑166):** `ai/knowledge_files.py`, `knowledge_views.py`, `ai/openapi.py`.
- **Billing (FBG‑167, 168):** new `billing/usage.py` (`plan_usage`); `billing/admin_views.py`, `views.py`, `openapi.py`.

## 2026-12-11 — Session 55: frontend backend gap FBG‑169
- `leads/messaging.py` (`listing_card`) and `properties/tasks.py` (`_notify_matching_leads`) use `listing_search.price_text`. A hidden price no longer takes part in the alert's budget check.
- **KI‑147:** `properties/lifecycle.py` (`announce`, called by `transition` and `on_create` on the first publication, after commit) queues the new task `notify_new_listing`; scoring no longer alerts; `_notify_matching_leads` takes only the listing organization's leads.
- **New file:** `tests/test_fbg_session55.py`.

## 2026-12-11 — Session 56: KI‑145, KI‑146 (ADR‑100)
- `agents/serializers.py`: `IDENTITY_FIELDS` out of `AgentSerializer`, into `AgentSelfSerializer`; `agents/views.py`: `AgentAdminSerializer` adds them back; `AgentAvailableListView` scope.
- `whatsapp/control.py` (`visible_sessions`): own number only for staff and agents.
- **New files:** `tests/test_agent_identity_privacy.py`, `tests/test_ki146_session_scope.py`.


## 2026-12-11 — Session 57: frontend backend gap FBG‑170 (ADR‑101; master task BE‑BILL‑001)
- `billing/views.py`: new `_billing_admin_org` (membership‑first `_billing_org`, else 403 `billing.forbidden`), `_billing_return_base` (`{origin}/w/{org}/billing`), `_provider_error` (502 `billing.provider_error`, provider text only in the log), `_stripe_customer`, `_minor`. `BillingCheckoutView`, `BillingPortalView`, `BillingInvoiceView` use them; all refusals are `ApiError` with `billing.*` codes. `invoices/` merges `ManualInvoice` rows (newest 50) with the 20 newest Stripe invoices, newest first, and adds `source`, `plan`, `period_start`, `period_end`.
- `billing/openapi.py`: checkout/portal/invoices descriptions, codes and 403/502 responses; `BillingInvoice` gains the four fields (additive).
- **New file:** `tests/test_fbg170_billing_workspace.py` (9 tests; 8 fail on the old code).
- `payment-settings/` keeps the legacy `developer` check (not used by `/w`; FE‑ORG‑P3).

## 2026-12-11 — Session 58: frontend backend gap FBG‑171 (ADR‑102; master task FE‑CAMP‑001)
- `campaigns/views.py`: new `campaign_org` (owner/org admin via `core.scope.org_role`, else `ApiError` 403 `campaigns.forbidden`) and `_state_error` (400 with a `campaigns.*` code). `CampaignViewSet` (queryset, create, update, destroy, `send`, `cancel`, `schedule`, `progress`) and `CampaignTemplateListView` use them; `get_user_org` and the `role == 'developer'` checks are gone.
- `campaigns/openapi.py`: `campaign_list` (`status` parameter), `send`, `cancel`, `schedule`, `progress` descriptions; new schema components `CampaignQueued`, `CampaignProgress`, `CampaignScheduleRequest`.
- **New file:** `tests/test_fbg171_campaigns_workspace.py` (10 tests; 5 fail on the old code, the other 5 guard unchanged behaviour).

## 2026-12-11 — Session 59: FBG‑172, FBG‑173, KI‑148 (ADR‑103; master task FE‑ORG‑P3)
- `billing/views.py`: `OrgPaymentSettingsView` scoped by `_billing_org` (403 `payment_settings.forbidden`), PATCH validates gateway, environments, text type and column lengths (400 `payment_settings.invalid`); unused `_admin_org` removed. `billing/openapi.py`: descriptions, 400 on PATCH, no 404.
- `organizations/external_api.py`: new `_keys_org` (owner/org admin via `core.scope.org_role`, else 403 `api_keys.forbidden`) for list, create and revoke; revoke answers 404 `api_keys.not_found`; platform admins still revoke any key. `organizations/openapi.py`: descriptions.
- `inventory/views.py` + **new** `inventory/openapi.py`: schema for `test/`, `sync/`, `logs/` (unpaginated), `resolve/`; `test/` adds `listings` and no longer returns the exception text; `resolve/` raises 400 `inventory.invalid_resolution`.
- `compliance/erasure.py`: the own‑customer check applies to every requester except platform admins (KI‑148).
- **New file:** `tests/test_fbg172_org_settings_scope.py` (18 tests; 11 fail on the old code).

## 2026-12-11 — Session 60: UG‑022 / FBG‑174, KI‑150, KI‑151 (ADR‑104; master tasks FE‑NOT‑ORG, BE‑FIX‑060)
- `notifications/views.py`: `_in_workspace`; `?organization=` on the list, `organization` on mark‑read. `notifications/openapi.py`: both, plus the row fields the schema left out (`event`, `path`, `entity`, `organization_id`).
- `organization=` added to staff‑side notifications: `leads/{follow_ups,admin_views}.py`, `agents/views.py`, `verification/tasks.py`, `properties/lifecycle.py`, `enquiries/services.py`, `inventory/conflict_resolver.py`.
- `billing/stripe_service.py`: KI‑150. `reports/tasks.py`: KI‑151 (`_content_property_analysis`, new `_audit_pdf`).
- **New file:** `tests/test_fbg_session60.py` (13 tests; 9 fail on the old code).

## 2026-12-12 — Session 61: KI‑153 (master session 7)
- `scripts/e2e/seed.py`: with `E2E_ORG_WA_NUMBER_ID` and `E2E_ORG_WA_TOKEN`, an active `OrgWhatsAppConfig` and a confirmed `Organization.wa_phone_number_id` (FBG‑070); the app secret is left empty, so the global one signs the webhook.
- `scripts/dev/e2e.sh`: sets both and points the journey's `E2E_WA_PHONE_ID` at `e2e-org-number` (was the platform's `e2e-number`).
- `scripts/e2e/consumer_journey.py`: docstring says the WhatsApp leg needs an organization number.

## 2026-12-12 — Session 62: FBG‑175, KI‑154 (ADR‑105; master task FE‑ORG‑APP)
- **New:** `apps/agents/applications.py` — `applicants_of`, `unapproved_q`, `approve`, `reject` (seat check, membership on/off, audit, notify, personal organization).
- `apps/agents/views.py`: console approve/reject call it (permissions, responses unchanged; rejection now also closes the membership).
- `apps/organizations/views.py`: `OrgApplicationListView`, `OrgApplicationApproveView`, `OrgApplicationRejectView` (row lock, coded errors); members list excludes `unapproved_q`. `urls.py`: three routes. `apps/agents/serializers.py`: `OrgApplication*` serializers.
- **New test file:** `tests/test_fbg175_agent_applications.py` (11).

## 2026-12-12 — Session 63: KI‑149 portal errors (ADR‑106, FBG‑176; master task INV‑ERR‑001)
- `apps/inventory/adapters/base.py`: `PortalError` (reason, code, retryable), `fetch_json`, `listings_in`; the base docstring no longer asks adapters to fail open.
- `adapters/{zameen,bayut,rightmove,generic_rest}.py`: `poll_listings` through `fetch_json` + `listings_in`; no try/except.
- `sync_engine.py`: poll failures propagate. `tasks.py`: `PortalError` → `error` at once unless retryable; unexpected failures store a fixed sentence; logs carry the exception type only.
- `views.py`: `test/` answers `code` with `error`; `openapi.py`: optional `code` enum, descriptions.
- **New test file:** `tests/test_ki149_portal_errors.py` (19, 25 subtests).

## 2026-12-12 — Session 64: SEC‑ADM‑001 (ADR‑107), Cloudinary backups (ADR‑108)
- **New:** `apps/users/migrations/0018_role_less_admins_super_admin.py` (data; audit rows).
- `apps/core/permissions.py`: fallback removed from `platform_roles`, `is_platform_role`. `apps/notifications/services.py`: `platform_admins` without role‑less accounts. Docstrings in `properties/lifecycle.py`, `users/views.py`.
- `tests/factories.py`: `make_user(role='admin')` defaults `platform_role='super_admin'`. Tests that built admins by hand set the role (`test_document_review`, `test_form_masking`, `test_observability`); `test_lead_merge`: a role‑less admin is now refused.
- **New:** `scripts/ops/upload_cloudinary.sh`; `.github/workflows/deploy.yml` copies it; `docs/runbooks/backups.md` step 4b; GO_LIVE_CHECKLIST backup step.
- **New test files:** `tests/test_sec_adm_001_role_less_admins.py` (5), `tests/test_backup_upload_cloudinary.py` (8, 3 subtests).

## 2026-12-12 — Session 65: re‑delivery guard for inbound WhatsApp (ADR‑109, KI‑019 residual; master task QA‑REL‑002); KI‑155
- `apps/whatsapp/inbound_resilience.py`: `ANSWERED_KEY`/`ANSWERED_TTL`; `track_side_effects(msg_id)`; the first `mark_side_effect()` calls `remember_answered`; `already_answered`. Both fail open on cache errors.
- `apps/whatsapp/tasks.py`: `_process_incoming` returns `duplicate` when the message was already answered; marker written before the capacity reply and before the audio/image/document hand‑off; router tracking carries the message id.
- `apps/core/slo.py` (KI‑155): `OutboxBacklogCollector._at` starts as `None` (read on the first scrape whatever the boot time).
- **New test file:** `tests/test_ki019_redelivery_guard.py` (11). `tests/test_slo.py` +1.
- No API, schema or migration change.

## 2026-12-12 — Session 66: KI‑152 (voice context history), KI‑056 erasure path (master session 12)
- `apps/voice/ai_processor.py` (KI‑152): `build_voice_context` reads `leads.contacts.lead_messages(lead)` (the one message log, ADR‑064; the lead's own organization only, ADR‑100) instead of the removed `whatsapp.SessionMessage`; latest `_HISTORY_LIMIT` (20) as `{role, content}`, oldest first; failures logged as a warning instead of swallowed. Voice stays frozen (ADR‑006).
- `apps/compliance/erasure.py` (KI‑056): `_private_listings` bulk‑creates a `ListingTransition` (`system`, no actor, reason "Owner account erased") for each listing it archives, before the bulk update that skips `Property.save()`.
- **New test file:** `tests/test_ki152_voice_context.py` (4). `tests/test_mvp_data_protection.py`: erasure asserts the take‑down transition.
- Docs: GO_LIVE §5 marked superseded by §54 (release plan check, workspace PROD‑REL‑001).
- No API, schema or migration change.

## 2026-12-12 — Session 67: KI‑156 (audit chain alerts, ADR‑110), KI‑079 (saved‑search price changes) (master session 13)
- `apps/core/metrics.py`, `apps/core/tasks.py` (KI‑156): `audit_chain_ok` replaced by two timestamps; `invalid_token` token‑check series created at import.
- `ops/prometheus-alerts.yaml`: group `realtron_audit` (3 alerts); `ops/tests/slo-rules.test.yaml` +3 cases. `docs/runbooks/{README,data-incident}.md`: alert steps, and a warning that rotating `SECRET_KEY` breaks the chain while `AUDIT_CHAIN_KEY` is empty.
- `apps/preferences/alerts.py` (KI‑079): `_better_price`.
- Tests: `tests/test_audit_trail.py` +1, `tests/test_preferences.py` +4.
- No API, schema or migration change.

## 2026-12-12 — Session 68: KI‑110 (webhook outcomes), KI‑157 (paid plan lost) (ADR‑111, master session 13 continued)
- New `apps/core/webhooks.py`; used in `apps/{payments,billing,verification,voice}/views.py`. `PaymentService.handle_webhook` gains `report`; `closed_deal_result`.
- `apps/billing/views.py` `_activate_paid_order`; `apps/billing/gateway.py` `_order_terms`, `activate_from_order` returns False when nothing matches; `WebhookNotConfigured` in `stripe_service.py`.
- `ops/prometheus-alerts.yaml`: `PaymentWebhookFailed`, `PaymentWebhookRejected`; promtool case; runbook README sections.
- **New test file:** `tests/test_ki157_payment_webhooks.py` (7).
- No API, schema or migration change.

## 2026-12-14 — Session 69: KI‑126 (copies on the listing page), KI‑158 (platform roles on shared views, ADR‑112) (master session 14)
- `apps/properties/listing_search.py` `other_copies`, `_in_copy_order` (shared with search); `public_listings.detail` and `PublicListingSerializer` gain `also_listed`, `also_listed_count`.
- `apps/core/permissions.py` `ComplianceOrOrgAdmin`; `apps/core/scope.py` `REPORT_ADMINS`, `AI_COST_ADMINS`; `apps/core/audit_views.py`, `apps/compliance/{views,erasure}.py`, `apps/reports/views.py` use them.
- **API:** two additive fields; admin accounts without the matrix's role now get 403; `compliance/rtbf/{id}/` works for the organization's owner. No migration.

### Session 69, continued — KI‑159 (ADR‑113)
- `apps/core/scope.py`: role sets, `is_admin_for`, `admin_may_call`, `LeadDataAccess`, `ChatDataAccess`; used in `apps/leads` (views, scope, serializers, contacts, tasks, offers, pipeline, assignment, bulk assign), `apps/whatsapp` (control, inbox, history, live room), `apps/voice`, `apps/viewings`, `apps/enquiries`, `apps/escrow`, `apps/payments`, `properties/recommended/` and the leads export.
- **API:** shape unchanged (schema identical); admin accounts without the role now get 403 (404 or no rows in a few places). No migration.

## 2026-12-14 — Session 70: KI‑160, KI‑161 (ADR‑114), KI‑162, KI‑123 part (master session 15)
- **KI‑160:** `apps/audit/views.py` `IsAdmin` = `PlatformSystem`; `apps/inventory/views.py` `_IsOrgAdminOrAdmin`.
- **KI‑161:** new `apps/core/outbound.py`; used by `apps/inventory/adapters/*` and `tasks.dispatch_delta_to_platform`; `validate_base_url`.
- **KI‑162:** `apps/core/audit.py` `redact_admin_log`; erasure step `admin_log_redacted`.
- **KI‑123:** `apps/core/audit_views.py` `kind`, phone in `actor`, `actor_phone`.
- **API:** additive on `audit-events/`; `audit-log/` marked deprecated; 403 for admins without super or ops on `audit/*` and `inventory/*`; 400 for a non‑public `base_url`. No migration.

## 2026-12-14 — Session 71: KI‑123, KI‑163, KI‑164, KI‑165 (master session 16)
- **KI‑123:** `apps/compliance/views.py` `_privacy_rows`, `_privacy_entry`, `_erasures_started` read `core.AuditEvent`; `apps/core/audit.py` `mirror_privacy_log` keeps the erasure request's id and counts in `meta` (`PRIVACY_FACTS`).
- **KI‑164:** `apps/compliance/erasure.py` `subject_id` (keyed) replaces `_sha256`.
- **KI‑165:** `POST compliance/sanctions/` uses `aml_gateway.hash_id`, which now ignores dashes, spaces and letter case.
- **New test file:** `tests/test_ki123_privacy_log_on_trail.py` (8).
- **KI‑123, KI‑163 (after the owner's decision):** `apps/security/{views,serializers}.py` read the trail in the old shape; `audit.verify(newest=)` replaces `ApiSecurityEvent.verify_chain`/`verify_recent` (removed); `audit.redact_security_events`, erasure step `security_events_redacted`; the mirror stores one spelling per IP address, so the filter finds IPv6. New test file `tests/test_ki163_security_events_on_trail.py` (6).
- **API:** same readers, filters and fields. One schema description changed (`security/chain-verify/` checks the newest audit trail events); adopted by frontend session 81. No migration.

## 2026-12-17 — KI‑167: no agent without an organization (UX programme 2, owner decision)
- **Owner rule:** there is no solo agent; an agent is always bound to an organization.
- **Change:** `apps/organizations/membership.py` `sync_agent_membership` gives an approved agent their personal organization (FBG‑011, `ensure_personal_org`) when their organization changes from one to none: removal by the agency (`remove_member` → agent save) or an admin clearing it. Nothing changes while another membership is active, or for applicants.
- **API / schema:** none. **Migration:** none.
- **Tests:** `tests/test_fbg_admin.py::PersonalOrgOnLeavingTest` (4 new; the 2 removal cases fail on the old code, the 2 controls pass).

## 2026-12-19 — Organization AI providers (ADR‑115, AI‑PRV)
- **New:** `apps/ai/{providers,provider_views}.py`, `apps/ai/backends/{claude,chat_completions,ollama_native,wire,errors}.py`, `tests/test_org_ai_providers.py`.
- **Changed, resolver:** `apps/ai/{llm,agent,service,faq,embeddings,knowledge_store,knowledge_views,tasks,scoring,views,openapi,urls,models,admin,kill_switch}.py`, `apps/ai/backends/{gemini,ollama}.py`, `apps/whatsapp/{router,stt_services}.py`, `apps/properties/{search,comparison_views,investment_views}.py`, `apps/verification/{services,views}.py`.
- **Changed, support:** `apps/core/{outbound,throttles,log_filters}.py`, `apps/infra/db_router.py`, `config/settings/base.py`, `.env.example`.
- **Migration:** `ai 0015_organization_ai_providers`: new table; `ai_interactions` gains `organization`, `own_provider` and an index. Reversible; the reverse deletes the stored keys.
- **API:** additive: `ai/providers/…`, `ai/token-budget/` → `enforced`.
- **Bugs found and fixed on the way:**
  - Gemini photo and voice reading failed with the installed SDK (`Part.from_text` takes keywords only).
  - Ollama returned setup help text as if it were the photo's content, so it could be stored as a document reading. It now raises.
  - The comparison text, investment commentary and scam check did not pass the caller's organization, so its kill switch did not cover them.
  - Clients were told that voice messages "need a Gemini API key".
