# Session History

## Session 1 — 2026-11-21 — Product assessment & PRD
- Created 11 documents in `docs/product/ai-real-estate-agent/`. No source changes.
- Tests not executed: the host had no Python 3.12 and no Django.

## Session 2 — 2026-11-21 — M0 stabilisation, first pass
- **Objective:** set up tracking and a test baseline, then fix M0 P0 issues.
- **Completed:** T‑0002, T‑0004, T‑0005, T‑0006, T‑0007, T‑0008, T‑0012; partial T‑0003 and T‑0015.
- **Tests:** baseline 1361 passed, 1 skipped, 1 failed → end 1425 passed, 1 skipped, 0 failed (executed in Docker).
- **Found:**
  - `list_property` constraint bug (KI‑021): WhatsApp self‑listing never worked.
  - Test cache leakage (KI‑022).
  - The assessment wrongly called `use_membership_rbac` unused (corrected in KI‑010).
- **Not committed.**

### Handoff → session 3
1. Start with `git status`. All session‑2 work is uncommitted on `development`; do not discard it.
2. Run `scripts/dev/test.sh`. Expect 1425 passed, 1 skipped.
3. Next: T‑0009 (wire `ComplianceEngine` from `apps/ai/compliance_filters.py` into `AIServiceManager.process` after the output guard, then add tests). Then T‑0017 and T‑0013.
4. Open owner questions: see DEVELOPMENT_STATUS → Blockers.

## Session 3 — 2026-11-21 — M0 completion
- **Owner instruction:** no commits; all other decisions approved.
- **Completed:** T‑0003, T‑0009, T‑0010, T‑0011, T‑0013, T‑0014, T‑0015, T‑0016, T‑0017. All M0 tasks are now done in code.
- **Tests:** 1452 passed, 1 skipped, 0 failed. The migration rehearsal passed forward/reverse.
- **Found and fixed:** WhatsApp audits always failed (KI‑026); non‑constant‑time token compare (KI‑027).

### Handoff → session 4
1. `git status`: everything is uncommitted on `development`, including 7 deleted artifact files. **Do not commit** (owner rule).
2. `scripts/dev/test.sh` → expect 1452 passed, 1 skipped.
3. M0 exit is pending only a GitHub Actions run (owner pushes). Start M1: create `milestones/MILESTONE_01_CORE_FOUNDATION.md` from PRD Phase 1, then T‑1010 OTP hashing.

## Session 4 — 2026-11-21 — M1 start
- **Focus:** the pasted prompt had no focus filled in, so the tracker's next task was taken (M1 kickoff → T‑1010, T‑1020).
- **Start state:** owner had committed sessions 1–3 (`d283324`); tree clean; baseline 1452/1/0.
- **Completed:** M1 milestone file; T‑1010 OTP hashing (ADR‑011); T‑1020 inbound WhatsApp retry/dead‑letter (ADR‑012). The outbound outbox was split out as T‑1021.
- **Tests:** 1477 passed, 1 skipped, 0 failed; no migration drift; Bandit 0 HIGH.
- **Found:**
  - Under DB errors the inbound task fell back to `org=None` (wrong tenant credentials).
  - An enqueue failure left the idempotency key set, so Meta's retry was dropped.
  - The OTP admin listed plaintext codes.
  - New issues logged: KI‑029/030/031.
- **Not committed.**

### Handoff → session 5
1. `git status`: session‑4 changes are uncommitted. **Do not commit.**
2. `scripts/dev/test.sh` → expect 1477 passed, 1 skipped.
3. Next: **T‑1030**. Write the membership consolidation ADR: inventory `OrganizationMembership`, `AgentOrgMembership`, `AgentOrganizationMembership`, `Agent.organization`, `Organization.admin_user`, and every reader of each (`get_user_org`, permissions, the `use_membership_rbac` flag). Choose the canonical model and a dual‑read/backfill plan. Then T‑1031 with permission‑matrix tests. KI‑030 can be fixed alongside.

## Session 5 — 2026-11-21 — M1: membership consolidation + transactional outbox
- **Start state:**
  - The owner had committed session 4 (`b9ac8a7`); the tree was clean.
  - The baseline re‑run gave **1477 passed, 1 skipped**, matching the handoff.
- **Completed:** T‑1030 (ADR‑013 phase A):
  - inventory of all five user↔org links and their readers/writers;
  - `OrganizationMembership` made canonical, with save hooks that sync `Agent.organization`/`Agent.user`/`Organization.admin_user`;
  - `organizations 0024` backfill;
  - `reconcile_memberships` command;
  - deterministic `get_user_org()`.
- **Found and fixed:**
  - An agent removed from a team kept org access through a stale active membership.
  - Agents registered or added to a team after migration 0010, and the owners of admin‑created orgs, resolved to no org.
  - The members‑API delete left `Agent.organization` set.
  - KI‑032: `PIIMaskingMiddleware` masked the phone in JSON agent registration and member invites (400). The two endpoints are now exempt; a wider audit is T‑1033.
- **Completed (after the owner said "continue"):** T‑1021 (ADR‑014):
  - `OutboxMessage` with an encrypted payload, on‑commit dispatch, relay, purge, lease/backoff/expiry and a configurable queue;
  - adopted for OTPs (resolves KI‑029) and notifications.
- **Found and fixed:**
  - **KI‑033 (Critical):** 12 call sites called `WhatsAppClient` methods on the class, so no OTP, notification or alert had been delivered since `8cee1dd`, and failed OTPs were logged in plaintext.
  - KI‑034: a flaky API‑key test.
- **New tasks:** T‑1022 (outbox for the remaining sends), T‑1032 (membership contract), T‑1033 (masking endpoint audit).
- **Tests:** 1528 passed, 1 skipped, 0 failed (start 1477). No migration drift; `manage.py check` clean; Bandit 0 HIGH. `organizations 0024` and `core 0002` migrated forward → back → forward.
- **Not committed.**

### Handoff → session 6
1. `git status`: session‑5 changes are uncommitted. **Do not commit.**
2. `scripts/dev/test.sh` → expect 1528 passed, 1 skipped.
3. Next: **T‑1100** search indexes (GAP‑040).
   - Start with `apps/properties/services.py` `PropertySearchService._from_db`, `PropertyQuerySet.visible_to` and the `PropertyViewSet.get_queryset` filters in `apps/properties/views.py`.
   - Run `EXPLAIN ANALYZE` on the common filters (city, purpose/type, price range, `is_active` + `is_sandbox`, org) and on the full‑text search.
   - Add composite B‑tree, GIN (tsvector / JSON `cities`) and `pg_trgm` indexes. Use `AddIndexConcurrently` with `atomic = False`, and check that `pg_trgm` is available in every environment.
4. Then T‑1090 → T‑1050 → T‑1031 (starts from the ADR‑013 phase B reader list) → T‑1032 → T‑1022.

## Session 6 — 2026-11-21 — M1: search indexes + OpenAPI
- **Start state:** the owner had committed session 5 (`63c3cd6`); the tree was clean. The baseline re‑run gave **1528 passed, 1 skipped**, matching the handoff.
- **Completed:** T‑1100 (ADR‑015):
  - `pg_trgm` and 4 concurrently built indexes: full‑text GIN, trigram GIN on `UPPER(city)`/`UPPER(location)`, partial rank B‑tree;
  - `?search=` rewritten to an index‑backed, sanitised prefix query, with exact matching for full reference numbers;
  - checked with `EXPLAIN ANALYZE` on 200k rows: no sequential scans; selective full‑text 631 → 3 ms.
- **Found and fixed:**
  - none of the old single‑column indexes matched the `UPPER(col) LIKE` SQL Django emits;
  - the old full‑text search used the server's mutable default config and filtered on rank, so it could never use an index;
  - `OpClass` index SQL is invalid unless `django.contrib.postgres` is installed (added);
  - the default parser splits `RT-…-000000001` so tokens could not match it (ref‑number exact path).
- **Completed:** T‑1090a (ADR‑016):
  - drf‑spectacular OpenAPI 3.1 at `/api/v1/schema/` (staff only by default);
  - CI validates the schema and publishes it as an artefact;
  - a ratchet test stops schema debt from growing (154 schema‑less `APIView`s → KI‑037/T‑1091).
- **Split:** T‑1090 into a–d. The direction for the error envelope (T‑1090b) is recorded in ADR‑016: additive and backward‑compatible.
- **New issues:** KI‑035 (common‑term ranking cost), KI‑036 (`?ref_no=` unindexed), KI‑037 (OpenAPI coverage).
- **Tests:** 1567 passed, 1 skipped, 0 failed (start 1528). No migration drift; `check` clean; Bandit 0 HIGH. `properties 0021/0022` migrated forward → back → forward.
- **Not committed.**

- **Continued (owner said "continue"):**
  - **T‑1090b** (ADR‑017): `RequestIdMiddleware` (sanitised `X-Request-ID`, log field, CORS); additive `error_info {status, code, message, fields}` + `request_id` on every `/api/` JSON error; JSON 404/500 for `/api/`. The key is `error_info` because ~50 views already return `error` as a string (KI‑038/T‑1092).
  - **T‑1090c:** shared `apps/core/query_params.py`; 9 bare `int()` casts in 7 views fixed (negative `limit` was a 500); property list enums/ranges validated and documented in OpenAPI; KI‑036 resolved.
- **Final tests:** 1602 passed, 1 skipped, 0 failed. `check`, migration drift and schema validation clean; Bandit 0 HIGH.

- **Continued again (owner said "continue"):** **T‑1090d** (ADR‑018): opt‑in `@idempotent` with `core.IdempotencyRecord` (encrypted body, lease, TTL, hourly purge) on lead/appointment create, checkout, SEPA and deal‑lock initiate. Only 2xx outcomes are stored. **T‑1090 is complete.**
- **Final tests:** 1617 passed, 1 skipped, 0 failed. `check` and migration drift clean; Bandit 0 HIGH.

### Handoff → session 7
1. `git status`: the owner committed session 6 up to `591a5ea`; the T‑1090d files may still be uncommitted. **Do not commit.** If the image predates `drf-spectacular`, run `REBUILD=1 scripts/dev/test.sh` once (expect 1617 passed, 1 skipped).
2. Next: **T‑1050** `Market` entity; remove hardcoded PK defaults; UTC + per‑entity TZ (TR‑04, GAP‑014/091).
   - Start by reading `apps/markets/` (it already exists as an installed app, and has not been assessed in these sessions) and the PRD market‑pack sections (`docs/product/ai-real-estate-agent/PRD_MASTER.md`, `TECHNICAL_RECOMMENDATIONS.md` TR‑04).
   - Then inventory the hardcoded defaults: `grep -rn "'PKR'\|'PK'\|marla" apps --include=*.py`. Known ones: `Property.currency`/`country`/`area_unit` defaults, `_DEFAULT_CITY_CODE_MAP`, `PropertySearchService._result_to_dict` "PKR" formatting.
   - Plan expand/contract: add a `market` FK with a PK default, then backfill, then add the CI grep check required by the M1 exit criterion.
3. Then T‑1031 (RBAC phase B, ADR‑013) → T‑1032 → T‑1022 → T‑1091/T‑1092 → T‑1070.

## Session 7 — 2026-11-21 — M1: Market entity
- **Start state:** the owner had committed through T‑1090d (`db23c9a`); the tree was clean.
- **Completed:** T‑1050a (ADR‑019):
  - DB‑backed `Market` (seeded from the registry; PK active), with a cached `get_market()` and a registry fallback;
  - `DEFAULT_MARKET` drives all 11 former literal defaults through DB‑free callables;
  - nullable `market` FK on `Property` and `Organization`, backfilled from country and derived on create;
  - `market_backfill_report`; admin;
  - CI test for the M1 "no hardcoded PK defaults" criterion, plus a ratchet on the remaining literals.
- **Split:** T‑1050 into a–c. The UTC switch (c) is separate because it shifts every beat crontab and report bucket.
- **Checked, no issue:** `get_financing_calculator` imports `apps.markets.<cc>.financing`; those modules exist.
- **Tests:** 1641 passed, 1 skipped, 0 failed (session 6 ended 1617). Migration rehearsal forward → back → forward OK; drift/`check` clean; Bandit 0 HIGH.
- **Not committed.**

- **Continued (owner said "continue"):** T‑1031a (ADR‑020):
  - core permissions and `get_user_org` are membership‑only;
  - `X-Organization-ID` selects the active org, verified against active memberships (foreign org → 403 + `cross_tenant` event);
  - members API grant policy: owner never grantable, org_admin owner‑only;
  - KI‑030 fixed;
  - 22‑test permission matrix.
- **Found and fixed:**
  - the invite API let any org admin create owners/org admins;
  - the security engine treated `X-Organization-ID` as an attack before JWT auth, so the header could never be used.
- **Final tests:** 1661 passed, 1 skipped, 0 failed.

- **Continued:** T‑1031b. Every request‑time legacy org read now uses membership helpers. Management actions use `get_admin_org`, so a viewer membership selected by header grants nothing administrative.

### Handoff → session 8
1. `git status`: session‑7 changes are uncommitted. **Do not commit.** `scripts/dev/test.sh` should pass with 0 failed (see TESTING_STATUS for the count).
2. Next: **T‑1032**, the membership contract. Invite, accept, role change, ownership transfer and removal become one service in `apps/organizations/membership.py`, with audit events and the ADR‑020 grant policy enforced there rather than in `OrgMembershipView`. Add an ownership‑transfer endpoint (owner only, target must be an active member).
3. Then T‑1022 → T‑1050b/c → T‑1091/T‑1092 → T‑1070. ADR‑013 phase C (drop `Organization.admin_user`/`Agent.organization` projections) stays after T‑1032.

## Session 8 — 2026-11-22 — M1: membership contract, outbox adoption
- **Start state:** the owner had committed through T‑1031b (`2fd8ee0`, labelled "session 9"); the tree was clean. Docker Desktop had to be started.
- **Completed:** T‑1032a (ADR‑021):
  - invite, role change, removal and ownership transfer are one service in `apps/organizations/membership.py`, which enforces the grant policy and writes an `AuditLog` row with each change;
  - new `PATCH /me/members/{id}/` and ownership‑transfer endpoints (owner via `/me/`, platform admin via `/{id}/`);
  - the previous owner stays as `org_admin`;
  - the target must be an active `org_admin` with a developer account who owns no other org.
- **Split:** T‑1032 into a/b. b = ADR‑013 phase‑C schema contraction, gated on a clean prod reconcile.
- **Found and fixed:**
  - **KI‑040:** the escrow high‑risk audit row used non‑existent `AuditLog` fields and was never written;
  - the members view served two URLs, which caused 4 operationId collisions; OpenAPI budgets 154/32 → 153/28.
- **Completed:** T‑1022a (ADR‑014 addendum): generic `whatsapp.text` outbox kind, adopted for hot‑lead alerts, verification notices, listing alerts, appointment and stale‑lead reminders, and client re‑engagement.
  - **Found and fixed (KI‑042):** the verification notice was re‑sent on every save.
- **New issues:** KI‑040 (fixed), KI‑041 (no invite acceptance; product decision), KI‑042 (fixed).
- **Tests:** 1713 passed, 1 skipped, 0 failed (session 7 ended 1665). `check`/drift/schema clean; Bandit 0 HIGH.
- **Not committed.**

- **Continued (owner said "continue"):** T‑1022b. The escrow expiry notices, the seller deal‑lock code, the audit companion text and the scraped follow‑up now go through the outbox. Campaigns and AI re‑engagement stay direct because they are rate‑limited. **T‑1022 complete.**
  - **Found and fixed (KI‑043):** the seller's confirmation code was sent before AML screening, so it went out even for blocked buyers.
- **Continued:** T‑1050b‑1. Market‑neutral helpers; all 20 `or 'PK'` fallbacks removed; prices are formatted in the listing's currency.
  - **Found and fixed (KI‑044):** non‑PK listings were shown as "PKR …".
  - Ratchet PKR 34 → 27, PK fallback 20 → 0.
- **Final tests:** 1723 passed, 1 skipped, 0 failed. `check`/drift/schema clean; Bandit 0 HIGH.

- **Continued (owner committed the earlier work, then said "continue"):**
  - **T‑1050b‑2:** code that is PK by design now uses `apps.markets.pk` constants.
    - Audit, PDF and WhatsApp audit money is labelled in its real currency; benchmark figures use the benchmark currency.
    - Fixed KI‑046: the PDF "Today" projection row was always 0.
    - Recorded KI‑045: the audit engine is PK‑only.
    - Ratchet PKR 27 → 5. **T‑1050b complete.**
  - **T‑1050c (ADR‑022):** UTC `TIME_ZONE`/`CELERY_TIMEZONE`; crontabs keep their former instants.
    - Monthly reports are now per‑org local months, hourly on UTC day 1.
    - Report and stat buckets and "today" counts use the org's market zone.
    - Fixed KI‑047: messages showed UTC times.
    - **T‑1050 complete.**
- **Final tests:** 1738 passed, 1 skipped, 0 failed. `check`/drift/schema clean; Bandit 0 HIGH.

- **Continued again (owner committed session 12, said "continue"):**
  - **T‑1070 design:** ADR‑023 splits T‑1070 into subtasks a–g. Evolve `Property` in place; rolling‑safe expand migrations; the contract step (T‑1070g) needs owner approval.
  - **T‑1070a:** listings now have purpose, bedrooms, bathrooms, floor, total floors, year built, parking, pets and price terms (type, negotiable, on request, deposit, service charge), plus a size‑capped `attributes` object.
    - **Validation:** shared cross‑field rules in `Property.v2_errors`.
    - **API:** the new fields, plus list filters for purpose and minimum bedrooms/bathrooms.
    - **Search and AI:** search and the AI search tool honour purpose and bedrooms. Rent searches skip the sale‑only scrapers (KI‑048).
    - **Migrations:** 0025 adds the columns with DB defaults; 0026 builds the index concurrently.
  - **T‑1070b:** `size_value`/`size_unit`/`size_m2`/`plot_size_m2` added, backfilled, and kept in sync with the deprecated `area_*` fields by `save()`. A `sync_listing_size` command repairs rows written by old pods during a rollout.
    - **Readers:** moved to the canonical size.
    - **Fixed KI‑049:** kanal and sqft listings were scored and matched as if their number were marla. The copilot also now sends bedrooms.
  - **T‑1070c:** `PriceHistory` is recorded atomically by `Property.save()` with an explicit actor/source context (API, admin, AI tool), backfilled with one baseline row per listing, and exposed read‑only at `properties/{id}/price-history/`.
    - **Fixed:** the load snapshot no longer marks unsaved in‑memory values as persisted after a partial `save(update_fields=…)`.
- **Final tests:** 1781 passed, 1 skipped, 0 failed; `check`/drift/schema clean; Bandit 0 HIGH.

### Handoff → session 9
1. `git status`: T‑1070c is uncommitted (owner committed T‑1070a/b). **Do not commit.** `scripts/dev/test.sh` should give 1781 passed, 1 skipped.
2. Next: **T‑1070d** taxonomy and amenities (see the DEVELOPMENT_STATUS "Next task"). Then e (market attribute schema), f (tsvector). Hold g (contract) for owner approval.
3. After that: T‑1080 (lifecycle) → T‑1011 (MFA) → T‑1091/T‑1092 (OpenAPI/error cleanup, P3).

## Session 9 — 2026-11-23 — M1: listing taxonomy, amenities, market attribute schema
- **Start state:** the owner had committed session 8 (`c113704`) and the tree was clean. T‑1070c was confirmed in the code (migrations 0029/0030, `PriceHistory`, tests). Docker Desktop had to be started.
- **Completed: T‑1070d** (ADR‑023 addendum).
  - `category` (adds land and hospitality) and `subtype` are now canonical. `property_type` is a deprecated alias that `save()` keeps in sync, and `sync_listing_taxonomy` repairs rollout drift.
  - New `Amenity` taxonomy: 35 seeded entries with `en`/`ur` labels and per‑market availability, attached to listings through `ListingAmenity`.
  - API: amenities read and written by key; new list filters (`amenities` means all must match); new `GET properties/taxonomy/`.
  - Search service and AI search tool: amenities are a hard filter, and amenity searches skip the scrapers.
- **Completed: T‑1070e** (ADR‑023 addendum). `Market.listing_schema` is a small typed format with seeds for PK, AE and GB. It is validated in `Market.clean`; listing attributes are checked in `Property.clean` and in the API.
- **New issues:** KI‑050 (`market` is not re‑derived when `country` changes; decision needed) and KI‑051 (float `size_m2` on an in‑memory instance after save).
- **Tests:** 1813 passed, 1 skipped, 0 failed (session 8 ended at 1781). `check`, drift and schema checks are clean; migrations rehearsed forward → back → forward; Bandit 0 HIGH.
- **Not committed.**

- **Continued (owner said "ask me for blockers and continue"):** asked 4 questions. The owner chose **Google Maps** geocoding with PostGIS (T‑1060), a **per‑endpoint PII allow‑list** (T‑1033), **pending invites with accept/decline** (KI‑041), and **market re‑derived on a country change** (KI‑050).
  - **KI‑050:** `save()` re‑derives `market` when `country` changes.
  - **T‑1033:** `PRIVACY_MASK_FIELD_ALLOWLIST` replaces two path exemptions; free text stays masked.
  - **T‑1070f:** trigger‑maintained `search_tsv` plus a GIN index; search uses it, with results equal to the legacy query. Broad terms are 6–15× faster on 200k rows. KI‑035 resolved.
  - **T‑1032c:** `OrganizationInvite` with accept/decline/revoke/expiry. The grant is re‑checked with the inviter's current rights at acceptance; the invitee is notified through the outbox; every step is audited. KI‑041 resolved.
  - **Caught in testing:** two state changes (expire, void) were being rolled back because a 409 was raised inside the atomic block. The conflict is now raised after commit.
  - **Process slip:** one full run was invalid because source was edited during it. It was re‑run clean.
- **Final tests:** 1839 passed, 1 skipped, 0 failed; check/drift clean; migrations rehearsed; Bandit 0 HIGH.
- **Not committed.**

### Handoff → session 10
1. `git status`: the owner committed through T‑1011 (`1a1ed64`). Uncommitted: **T‑1110**:
   - `apps/core/images.py`, the `sanitize_images` command;
   - `properties 0048`, `agents 0014`;
   - image API, serializer and model changes;
   - staged contract migrations renumbered 0049/0050;
   - `tests/test_image_uploads.py`.
   **Do not commit.**
2. **Deploy:** GO_LIVE §27. Run the `sanitize_images` backfill and check the proxy body limit.
3. Next: **T‑1120** AI provider abstraction and prompt registry, then T‑1032b. Open: KI‑055…KI‑058.

- **Continued ("continue"): T‑1120.** LLM router (`apps/ai/llm.py`), prompt registry (`apps/ai/prompts.py`) and the OpenAI‑compatible provider. Call sites are migrated and `GeminiClient` is removed. Failover is off by default (order = `AI_BACKEND`). ADR‑028, GO_LIVE §28, KI‑059. Tests: 1934 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 10 (supersedes the one above)
1. `git status`: the owner committed through T‑1110 (`a215499`). Uncommitted: **T‑1120**:
   - `apps/ai/{llm,prompts}.py`, `backends/openai_compat.py`;
   - backend changes, `ai 0003`, `client.py` deleted;
   - scoring/agent/knowledge/leads/re‑engagement migrated;
   - settings;
   - `tests/test_llm.py`.
   **Do not commit.**
2. **Owner decision before enabling failover:** a paid OpenAI‑compatible provider (GO_LIVE §28).
3. Next: **T‑1032b**. Open: KI‑055…KI‑059.

- **Continued ("continue"): T‑1032b.** Gated on production data and destructive, so I asked. The owner chose **staged** and **keep `Agent.organization`**. Done:
  - b‑1: the owner membership is canonical, multi‑org owners are allowed, and collaboration terms are linked;
  - b‑2 drops are staged with a gate and rehearsed.

  ADR‑013 addendum, GO_LIVE §29. Tests: 1946 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 10 (supersedes the ones above)
1. `git status`: the owner committed through T‑1120 (`2bd9b9b`). Uncommitted: **T‑1032b‑1**:
   - `membership.py`, models, migrations `organizations 0028`/`agents 0015`;
   - `contract_migrations/` in organizations and agents;
   - readers in organizations/agents/compliance/ai/inventory/billing/marketplace/leads;
   - tests.

   **Do not commit.**
2. **After deploy:** `reconcile_memberships --apply`, then resolve the report‑only categories (GO_LIVE §29).
3. Next: **T‑1040** (`is_sandbox` for leads with no organization, KI‑017). T‑1070g‑2 and T‑1032b‑2 wait for their releases. Open: KI‑055…KI‑059.

- **Continued ("continue"): T‑1040.** Lead and session `is_sandbox` now follows the organization (insert and org change); no organization means live. Batched backfills. KI‑017 resolved; ADR‑002 addendum; GO_LIVE §30. Tests: 1954 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 10 (supersedes the ones above)
1. `git status`: the owner committed through T‑1032b‑1 (`4ccd24f`). Uncommitted: **T‑1040**:
   - `apps/organizations/sandbox.py`;
   - `Lead`/`WhatsAppSession`;
   - `leads 0021`, `whatsapp 0013`;
   - tests.

   **Do not commit.**
2. **M1:** all code tasks are done. T‑1070g‑2 and T‑1032b‑2 are staged and wait for a deployed release plus a clean production check (`check_listing_contract`, `reconcile_memberships`).
3. **Next:** start **M2**. Create `milestones/MILESTONE_02_*.md` from PRD Phase 2 (as was done for M1), then **T‑2010**, the explicit Gemini tool loop. It also routes the KI‑059 call sites. Open: KI‑055…KI‑059.

- **Continued ("continue"): M2 started.** Created the milestone file (15 tasks from PRD Phase 2 and the AI spec). **T‑2010:**
  - the explicit tool‑loop runtime, the tool registry with policies, and provider `step()` adapters;
  - per‑step usage and tool‑call auditing;
  - verbatim terminal tools for every provider;
  - a refined failover rule;
  - the SDK chat loops removed.

  ADR‑029, GO_LIVE §31. Tests: 1966 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 10 (supersedes the ones above)
1. `git status`: the owner committed through T‑1040 (`46c2ae4`). Uncommitted:
   - `milestones/MILESTONE_02_AI_AGENT_MVP.md`;
   - **T‑2010**: `apps/ai/{runtime,tool_registry}.py`, the backends' `step()`, `llm.chat`, the agent, settings, `tests/test_runtime.py`, `tests/test_llm.py`.

   **Do not commit.**
2. Next: **T‑2012** durable `PendingAction` confirmations, enforced by the runtime for `requires_confirmation` tools; then remove the `_is_agent_request` bypass. Then T‑2011 (AITrace + cost).
3. **Open:** KI‑055…KI‑059. KI‑059 (OCR, STT and intent classifier not on the router) is not closed by T‑2010.

## Session 10 — 2026-11-24 — T‑2012, T‑2011
- **Completed:** T‑2012 (ADR‑030) and T‑2011 (ADR‑031). Found KI‑060…KI‑063 (061 and 063 fixed).
- **Tests:** 2014 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 11 (supersedes the ones above)
1. `git status`: uncommitted work is T‑2012 and T‑2011 (see IMPLEMENTATION_LOG). **Do not commit.**
2. Next: **T‑2013** grounding checker v2. Start in `apps/ai/compliance_filters.py`, `apps/ai/service.py` `_process` (step 5b), and `apps/ai/runtime.py` (collect tool results as sources). Then T‑2020.
3. Quick fix worth doing first: KI‑060 (AML session block). Owner/operator: enter `ModelPrice` rows (GO_LIVE §33).

- **Continued ("continue"): T‑2013** (ADR‑032) and KI‑060. Found KI‑064. Tests: 2035 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 11 (supersedes the one above)
1. `git status`: uncommitted work is T‑2013 and KI‑060. **Do not commit.**
2. Next: **T‑2020** (see DEVELOPMENT_STATUS for the starting files). KI‑064 is a small fix worth doing first.

## Session 11 — 2026-11-24
- **Completed:** KI‑064, T‑2020 (ADR‑033), KI‑062 and the KI‑063 residual. Found KI‑065 and KI‑066.
- **Tests:** 2066 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 12 (supersedes the one above)
1. `git status`: uncommitted work is T‑2020, KI‑062, KI‑064. **Do not commit.**
2. Next: **T‑2030** (starting files in DEVELOPMENT_STATUS).
3. Owner: KI‑065 (web workers) and KI‑066 (chat text in exports) need decisions before web chat goes live.

## Session 12 — 2026-11-24
- **Completed:** T‑2030 (ADR‑034) and KI‑067. Found KI‑068, KI‑069 and KI‑070.
- **Tests:** 2108 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 13 (supersedes the one above)
1. `git status`: uncommitted work is T‑2030 and KI‑067. **Do not commit.**
2. Next: **T‑2031** (starting files in DEVELOPMENT_STATUS).
3. Owner decisions still open: KI‑065, KI‑066.

## Session 13 — 2026-11-24
- **Completed:** T‑2031 (ADR‑035) and KI‑070. Found KI‑071.
- **Tests:** 2130 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 14 (supersedes the one above)
1. `git status`: uncommitted work is T‑2031 and KI‑070. **Do not commit.**
2. Next: **T‑2050** (starting files in DEVELOPMENT_STATUS).
3. Owner decisions still open: KI‑065, KI‑066.

## Session 14 — 2026-11-24
- **Completed:** T‑2050 (ADR‑036). Split out T‑2051. Found KI‑072…KI‑075.
- **Tests:** 2170 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 15 (supersedes the one above)
1. `git status`: uncommitted work is T‑2050. **Do not commit.**
2. Next: **T‑2060** (starting files in DEVELOPMENT_STATUS).
3. Owner decisions still open: KI‑065, KI‑066, KI‑074; email provider.

## Session 15 — 2026-11-24
- **Completed:** T‑2060 (ADR‑037). Found KI‑076, KI‑077.
- **Tests:** 2207 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 16 (supersedes the one above)
1. `git status`: uncommitted work is T‑2060. **Do not commit.**
2. Next: **T‑2040** (starting files in DEVELOPMENT_STATUS).
3. Owner decisions still open: KI‑065, KI‑066, KI‑074; email provider.

## Session 16 — 2026-11-24
- **Completed:** T‑2040 (ADR‑038). Found KI‑078…KI‑080.
- **Tests:** 2242 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 17 (supersedes the one above)
1. `git status`: uncommitted work is T‑2040. **Do not commit.**
2. Next: **T‑2041** (starting files in DEVELOPMENT_STATUS).
3. Owner decisions still open: KI‑065, KI‑066, KI‑074; email provider; WhatsApp template.

## Session 17 — 2026-11-24
- **Completed:** T‑2041 (ADR‑039). Found KI‑081, KI‑082; fixed a grounding number‑parsing bug.
- **Tests:** 2270 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 18 (supersedes the one above)
1. `git status`: uncommitted work is T‑2041. **Do not commit.**
2. Next: **T‑2014** (starting files in DEVELOPMENT_STATUS).
3. Owner decisions still open: KI‑065, KI‑066, KI‑074, KI‑081; email provider; WhatsApp template.

## Session 18 — 2026-11-24
- **Completed:** T‑2014 (ADR‑040); owner decisions KI‑065, KI‑066, KI‑074 (ADR‑041). Found KI‑083…KI‑086.
- **Tests:** 2318 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 19 (supersedes the one above)
1. `git status`: uncommitted work is T‑2014 and the owner decisions. **Do not commit.**
2. Next: **T‑2016** (starting files in DEVELOPMENT_STATUS).
3. Owner decisions still open: KI‑085; email provider and WhatsApp template (go‑live).

## Session 19 — 2026-11-24
- **Completed:** T‑2016 (ADR‑042). Fixed city matching and KI‑089 (tokens). Found KI‑087, KI‑088. **Tests:** 2324 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 20 (supersedes the one above)
1. `git status`: uncommitted work is T‑2016. **Do not commit.**
2. Next: **T‑2070** (starting files in DEVELOPMENT_STATUS).
3. Owner decisions open: KI‑085, KI‑089 (relax `;` and `--`); email provider and WhatsApp template (go‑live).

## Session 20 — 2026-11-25
- **Verified:** tree clean at `a33c7fa`; baseline re-run gave 2324 passed, 1 skipped, as handed over.
- **Completed:** T‑2070 (ADR‑043). Split out T‑2071, T‑2072.
- **Found by the new evals and fixed:** the input guard had no Urdu or Roman Urdu patterns and missed common English system-prompt requests; it blocked "without any restrictions on pets" as an attack and refused Roman Urdu or rental messages naming a hospital; the fairness policy missed most Urdu and Roman Urdu wording and treated "save this search" in Urdu as a request for a safe area; grounding missed Urdu bedroom, bathroom and verification claims.
- **Found:** KI‑090…KI‑092. **Tests:** 2355 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 21 (supersedes the one above)
1. `git status`: uncommitted work is T‑2070. **Do not commit.**
2. Next: **T‑2071** (starting files in DEVELOPMENT_STATUS), then T‑2051.
3. Owner decisions open: T‑2072 (reviewers, API key and budget for live evals), KI‑085, KI‑089; email provider and WhatsApp template (go-live).

## Session 21 — 2026-11-25
- **Verified:** the owner committed T‑2070 (`ab7af9a`); the tree was clean.
- **Completed:** T‑2071 (ADR‑044). **Found and fixed:** assistant replies could pass on links, phone or account numbers from a listing's text; listing titles and organization names entered the system prompt raw; geo search ignored PostGIS for up to 5 minutes after a host boot (cache age measured from 0).
- **Found:** KI‑093. **Tests:** 2364 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 22 (supersedes the one above)
1. `git status`: uncommitted work is T‑2071. **Do not commit.**
2. Next: **T‑2051** (starting files in DEVELOPMENT_STATUS).
3. Owner decisions open: T‑2072, KI‑085, KI‑089; email provider and WhatsApp template (go-live).

## Session 22 — 2026-11-25
- **Verified:** the owner committed T‑2071 (`0042a45`); the tree was clean.
- **Completed:** T‑2051 (ADR‑045). **Found and fixed:** the privacy masking corrupted ids with long digit runs, so about 1 in 850 listings could not be enquired about (seen as one unexplained 400 in an existing test); idempotency compared uploads by file name only; a viewing could be moved after a block.
- **Found:** KI‑094, KI‑095. **Tests:** 2386 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 23 (supersedes the one above)
1. `git status`: uncommitted work is T‑2051. **Do not commit.**
2. Next: staging end-to-end script for MVP criterion 1, then KI‑094.
3. Owner decisions open: T‑2072, KI‑085, KI‑089; email provider and WhatsApp template (go-live).

## Session 23 — 2026-11-25
- **Verified:** the owner committed T‑2051 (`a64cf24`); the tree was clean.
- **Completed:** the end-to-end journey for MVP criterion 1 (ADR‑046): web, assistant and WhatsApp, 69 checks, repeatable.
- **Found and fixed:** KI‑096 (single-worker deployments did not read the `high-resource` queue).
- **Tests:** 2388 passed, 1 skipped, 0 failed. The journey fails as it should with the AI worker stopped and with a wrong webhook signature. **Not done:** a staging run; a real model. **Not committed.**

### Handoff → session 24 (supersedes the one above)
1. `git status`: uncommitted work is the E2E journey. **Do not commit.**
2. Next: KI‑094 (starting files in DEVELOPMENT_STATUS).
3. Owner: staging E2E run, T‑2072, KI‑085, KI‑089, KI‑095 (retention), start command check (KI‑096); email provider and WhatsApp template.

## Session 24 — 2026-11-25
- **Verified:** the owner committed session 23 (`d78b396`); the tree was clean.
- **Completed:** KI‑094, and KI‑097 found on the way (ADR‑047). **Found:** KI‑098.
- **Tests:** 2402 passed, 1 skipped, 0 failed; E2E journey 69 checks. **Not committed.**

### Handoff → session 25 (supersedes the one above)
1. `git status`: uncommitted work is KI‑094/KI‑097. **Do not commit.**
2. Next: MVP criteria 3 and 5 (starting files in DEVELOPMENT_STATUS).
3. Owner: KI‑098, staging E2E run, T‑2072, KI‑085, KI‑089, KI‑095, KI‑096 start command; email provider and WhatsApp template.

## Session 25 — 2026-11-25
- **Verified:** the owner committed session 24 (`90c13ed`); the tree was clean.
- **Completed:** MVP criteria 3 and 5 (ADR‑048). **Found and fixed:** KI‑099, KI‑100. **Recorded:** KI‑101.
- **Tests:** 2417 passed, 1 skipped, 0 failed; E2E journey 69 checks. **Not committed.**

### Handoff → session 26 (supersedes the one above)
1. `git status`: uncommitted work is session 25. **Do not commit.**
2. Next: MVP criteria 10 and 11 (starting files in DEVELOPMENT_STATUS).
3. Owner: KI‑098, staging E2E run, T‑2072, KI‑085, KI‑089, KI‑095, KI‑096; email provider and WhatsApp template; frontend check of checklist §49.

## Session 26 — 2026-11-25
- **Verified:** the owner committed session 25 (`65b93d2`); the tree was clean.
- **Completed:** MVP criteria 10 and 11 (ADR‑049). **Found and fixed:** KI‑102, KI‑103. **Recorded:** KI‑104, KI‑105.
- **Tests:** 2434 passed, 1 skipped, 0 failed. E2E journey 69 checks. **Not committed.**

### Handoff → session 27 (supersedes the one above)
1. `git status`: uncommitted work is session 26. **Do not commit.**
2. Next: MVP criteria 4 and 14 (starting files in DEVELOPMENT_STATUS).
3. Owner: KI‑085, KI‑105, KI‑098, staging E2E run, T‑2072, KI‑089, KI‑095, KI‑096; email provider and WhatsApp template.

## Session 27 — 2026-11-25
- **Verified:** the owner committed session 26 (`fa2f741`); the tree was clean.
- **Completed:** MVP criteria 4 and 14 (ADR‑050). **Found and fixed:** KI‑106 (worker and multi-worker metrics never exported), KI‑107. **Recorded:** KI‑108, KI‑109, KI‑110.
- **Tests:** 2464 passed, 1 skipped, 0 failed; promtool rule tests pass. **Not committed.**

### Handoff → session 28 (supersedes the one above)
1. `git status`: uncommitted work is session 27. **Do not commit.**
2. Next: MVP criterion 15, runbooks (starting files in DEVELOPMENT_STATUS).
3. Owner: KI‑108 alert receiver, KI‑109 production Prometheus/Grafana, KI‑085, KI‑105, KI‑098, staging E2E run, T‑2072, KI‑089, KI‑095, KI‑096; email provider and WhatsApp template.

## Session 28 — 2026-11-25
- **Verified:** the owner committed session 27 (`7d95593`).
- **Asked the owner** the open blockers; answers in DEVELOPMENT_STATUS (2026‑11‑25).
- **Completed:** ADR‑051: self-hosted monitoring stack with email alerts (checked end to end), bearer token for `/metrics/`, export for everyone, Cloudinary files deleted on erasure. **Found and fixed:** KI‑111. **Recorded:** KI‑112.
- **Tests:** 2477 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 29 (supersedes the one above)
1. `git status`: uncommitted work is session 28. **Do not commit.**
2. Next: MVP criterion 15, runbooks (starting files in DEVELOPMENT_STATUS).
3. Owner: deploy the monitoring stack (§52), KI‑112, KI‑098, staging E2E run, T‑2072, KI‑089, KI‑095, KI‑096; email provider and WhatsApp template.

## Session 29 — 2026-11-25
- **Completed:** MVP criterion 15 (ADR‑052): runbooks for LLM outage, WhatsApp token expiry, data incidents, harmful AI output, plus short notes for the other alerts; every alert links to one (checked by tests); five new alerts and the metrics behind them; token check covers organization tokens and emails admins; `rotate_field_keys` and `revoke_sessions`.
- **Found and fixed:** KI‑113 (outbox WhatsApp sends counted as sent when only buffered), KI‑115. **Recorded:** KI‑114.
- **Tests:** 2491 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 30 (supersedes the one above)
1. `git status`: uncommitted work is sessions 28 and 29. **Do not commit.**
2. Next: MVP criterion 13 (CI, staging auto-deploy, production approval).
3. Owner: deploy the monitoring stack (§52), runbook roles (§53), KI‑112, KI‑114 rule, KI‑098, staging E2E run, T‑2072, pentest (criterion 12).

## Session 30 — 2026-11-25/26
- **Asked the owner:** deploy target (Docker over SSH) and approval (GitHub environment reviewers).
- **Completed:** MVP criterion 13 (ADR‑053). Dependency vulnerabilities fixed and gated in CI.
- **Found and fixed:** KI‑116…KI‑120. The production compose stack could not have started before this session (KI‑119, KI‑120).
- **Tests:** 2506 passed, 1 skipped, 0 failed; deploy rehearsed on the real images. **Not committed.**

### Handoff → session 31 (supersedes the one above)
1. `git status`: uncommitted work is sessions 28–30. **Do not commit.**
2. Owner: servers and GitHub environments (§54), then watch the first `main` run; monitoring (§52); runbook roles (§53); staging E2E; T‑2072; pentest; KI‑112; KI‑114 rule.
3. Dev: open KIs, or plan Milestone 3.

## Session 31 — 2026-11-26
- **Verified:** the owner committed sessions 28–30 (`014affb`); the tree was clean. No MVP criterion is waiting on development alone, so ready backend KIs were taken.
- **Completed:** KI‑076 (ADR‑054): `my_viewings`, `cancel_viewing`, `reschedule_viewing`, changes only after YES, scoped to the conversation's organization; E2E covers move and cancel. KI‑083 (ADR‑055): live-chat streams hide withdrawn numbers. KI‑087: embedding cache, `sentence-transformers` and `numpy` removed. KI‑088 mitigated. KI‑121 tax sheet fixed.
- **Found:** KI‑092's web path does not run (`run_verification_task` has no caller); KI‑121 (copilot tax sheet and document links queried fields that do not exist).
- **Tests:** 2507 passed, 1 skipped, 0 failed on the rebuilt image; E2E 94 checks; `pip check`, `pip-audit` clean. **Not committed.**

### Handoff → session 32 (supersedes the one above)
1. `git status`: the owner committed KI‑076/KI‑088 as `b955b80`; uncommitted is the rest of session 31 (KI‑083, KI‑121, KI‑087), including the deleted `tests/test_semantic_cache.py` (unstaged). **Do not commit.** Rebuild the test image (`REBUILD=1`) if it predates this session.
2. Dev: M3 planning (create `milestones/MILESTONE_03_PROFESSIONAL_WORKSPACE.md` from PRODUCT_ROADMAP Phase 3), then its first task that needs no owner input.
3. Owner: servers and environments (§54), monitoring (§52), runbook roles (§53), staging E2E, T‑2072, pentest, KI‑112, KI‑114 rule, KI‑121 document links.

## Session 32 — 2026-11-26
- **Verified:** the owner committed session 31 (`b955b80`, `2179546`); the tree was clean.
- **Started M3:** milestone file from PRODUCT_ROADMAP Phase 3 with 11 tasks, additive ones first.
- **Completed:** T‑3010 (ADR‑056) agent performance from enquiry replies, viewings, feedback and leads; T‑3020 (ADR‑057) tasks and follow-ups with reminders.
- **Tests:** 2523 passed, 1 skipped, 0 failed; no migration drift. **Not committed.**

### Handoff → session 33 (supersedes the one above)
1. `git status`: uncommitted work is session 32. **Do not commit.**
2. Dev: T‑3060 listing analytics (start in `apps/properties/public_listings.py`, `listing_search.py`, a daily counter model), then T‑3050.
3. Owner: as before (§54, §52, §53, staging E2E, T‑2072, pentest, KI‑112, KI‑114, KI‑121 document links); new: checklist §55, pricing for T‑3080, the weekly-use metric (M3 exit 3).

## Session 33 — 2026-11-26
- **Verified:** the owner committed session 32 (`c9ae6c0`); the tree was clean; T‑3010/T‑3020 code and tests present.
- **Completed:** T‑3060 (ADR‑058) listing analytics: daily counters per listing for impressions, detail views (once per visitor per day, keyed hash in the cache only), saves and enquiries, written at the event sites; `GET /api/v1/reports/listing-performance/` with rates, totals and a daily series.
- **Fixed on the way:** the staged T‑1070g contract migrations renumbered to 0051/0052 on top of the new `properties 0050` (the guard test caught it).
- **Recorded:** KI‑122 (CDN would hide cached reads).
- **Completed (continued on request):** T‑3050 (ADR‑059) AI listing assistant: missing-info from publish rules, category and market schema; title/description drafts whose sentences are re-checked against the fields and notes (unsupported ones left out); field suggestions from text that must quote it; nothing saved. Eval suite `listing_copy` added to the CI gate.
- **Completed (continued on request):** T‑3070 (ADR‑060) one audit trail: append-only `AuditEvent` with a hash chain that stays linear under concurrent writers, a trigger that refuses changes except erasure's redaction, the three older logs mirrored into it, read API, verify command and daily check. **Recorded:** KI‑123 (contract phase).
- **Completed (continued on request):** T‑3090 (ADR‑061) AI ops console APIs: overview, prompts and versions in use, providers with breaker and price, adding model prices, tools with call outcomes, offline eval runs stored as history, traces without people.
- **Completed (continued on request):** T‑3030 (ADR‑062) pipeline stages per organization beside the AI's lead status: defaults on first use, add/rename/reorder/archive, board, move-stage; won/lost close routing.
- **Tests:** 2593 passed, 1 skipped, 0 failed at session end (2542 after T‑3060, 2557 after T‑3050, 2571 after T‑3070, 2582 after T‑3090); no migration drift; OpenAPI valid; eval gate passed. **Not committed.**

### Handoff → session 34 (supersedes the one above)
1. `git status`: the owner committed T‑3060 (`7a327cc`), T‑3050 (`0106087`), T‑3070 (`fb063cf`) and T‑3090 (`0d8eb0a`); uncommitted is T‑3030. **Do not commit.**
2. Dev: T‑3040 team assignment rules (start files in DEVELOPMENT_STATUS), then T‑3100.
3. Owner: as before (§54, §52, §53, staging E2E, T‑2072, pentest, KI‑112, KI‑114, KI‑121 document links, pricing for T‑3080, weekly-use metric); new: checklist §56, §57 (assistant model calls cost money; rate and flag) §58 (fixed `AUDIT_CHAIN_KEY`), §59 (enter model prices) and §60 (pipeline stages).

## Session 34 — 2026-11-26
- **Verified:** the owner committed T‑3030 (`89982b9`); the tree was clean; pipeline code and tests present.
- **Completed:** T‑3040 (ADR‑063) team management and assignment rules: per-organization strategy (best match, round robin, least loaded), city/area/language/specialization matches (off, prefer, require), caps per organization and per agent, pausing an agent, availability; team roster API; auto-assign job and endpoint on the rules.
- **Fixed on the way:** `bulk-assign` let a developer assign leads to another organization's agent and bypassed activity rows and `routing_state`; no assign path set `routing_state = agent_assigned`; `assign` refused the organization's freelance collaborators.
- **Completed (continued on request):** T‑3100a (ADR‑064, migration plan A/B/C) unified contact and messages, expand phase: SQL view over both message logs (mirrors shown once, KI‑073 mirrors left out), contacts API (person ↔ their leads, organization notes and tags), lead and contact message lists with cursor paging; summaries and suggested replies now see the whole chat. **Recorded:** KI‑124 (writers still split until T‑3100b); KI‑073 partly resolved.
- **Completed (continued on request):** T‑3100b (ADR‑064 addendum) one message log: `conversation_messages` is the one writer table (session, organization, type, media, optional lead); every WhatsApp writer goes through `apps/whatsapp/history.record`; the mirror is gone; every reader sees old and new rows through the view by session; batched, idempotent backfill command. **Fixed:** KI‑124; the live-chat consumer used one fixed fallback id per session; the re-engagement prompt read other organizations' chats with the same phone.
- **Started M4** (continued on request; M3 left only owner-blocked and release-gated work): T‑4010 (ADR‑065) investment calculator with sourced assumptions and checked, labelled commentary (flag off). Then T‑4020 (ADR‑066) indicative price context from comparable asking prices, added to audits beside the benchmarks. Then T‑4030 (ADR‑067) running-cost estimates in comparisons and a cell-cited, checked comparison narrative. Then T‑4060 (ADR‑068) offers register on leads. Then T‑4050 (ADR‑069) duplicate clusters and fraud signals v2.
- **Tests:** last full run 2656 passed, 1 skipped, 2 failed (two guard tests hit by T‑4050, fixed and re-verified, 42 passed); earlier: 2650 + 1 schema-budget failure after T‑4060 (fixed), 2645 after T‑4030, 2638 + 1 flaky (KI‑125) after T‑4020, 2633 after T‑4010, 2624 after T‑3100b. A confirmation run was spoiled by a parallel targeted run on the same test database and discarded. No migration drift. **Not committed.**

### Handoff → session 35 (supersedes the one above)
1. `git status`: the owner committed T‑3040 (`2a83b59`) and T‑3100a (`08560a1`); uncommitted are T‑3100b, T‑4010, T‑4020, T‑4030, T‑4060 and T‑4050. **Do not commit.**
2. Dev: run the full suite first, alone (expect 2658/0). T‑4040 (RAG) waits for the owner's embedding-model choice; without it, T‑1091/T‑1092 or collapsing duplicate clusters in search; watch KI‑125 ([MILESTONE_04](milestones/MILESTONE_04_AI_INTELLIGENCE.md)). T‑3100c waits for the production backfill (§63) and an owner decision on KI‑073 mirrors.
3. Owner: as before (§54, §52, §53, staging E2E, T‑2072, pentest, KI‑112, KI‑114, KI‑121 document links, pricing for T‑3080, weekly-use metric); new: checklist §61, §62, §63, §64 (legal sign-off, then `feature_investment_commentary`), §65 (price-context disclaimer), §66 (narrative flag on by default), §67 (beat `lead-offer-expiry`), §68 (`rebuild_duplicate_clusters` once, moderator briefing); whether web assistant chats should be visible to organizations.

## Session 35 — 2026-11-27
- **Verified:** the owner committed session 34 (`b1b5dd0`); the tree was clean. Full suite run alone first: **2658 passed, 1 skipped, 0 failed**, as handed off.
- **Completed:** T‑4051 (ADR‑070) duplicate clusters collapsed in consumer search: one hit per cluster (the confirmed canonical when it matches, else the copy ranked first for the query and sort); other matching, visible copies as `also_listed` (≤5) and `also_listed_count`; collapse happens in a window subquery before the cursor, so paging never repeats a property; `total` counts properties; `SEARCH_COLLAPSE_DUPLICATES` and a `collapse_duplicates` switch on both search APIs; the AI tool gets only the count. Chosen from the MVP promise of de-duplicated matches; reversible by setting.
- **Fixed on the way:** KI‑125 root cause. The full run after T‑4051 failed one viewings test with `Unknown slot.`; the kept traceback and a 4000-id probe showed that `PIIMaskingMiddleware` masks about 1 in 570 slot ids as card/account numbers. The exact slot-id format is now exempt like a UUID. A real production bug (~0.2% of bookings), not only a flaky test.
- **Review fix:** copies with the price on request were ordered by their hidden price; now last, by age.
- **Recorded:** KI‑126 (alerts still announce reposts; detail page has no copies).
- **Tests:** 2669 passed, 1 skipped, 0 failed (full run, alone); after the ordering fix the search suites 75 passed. No migration drift. **Not committed.**

- **Continued on request** (the owner committed the above as `8586a35`): KI‑126 alerts half — saved-search alerts skip a listing whose cluster was already announced to the search or saved/dismissed, and announce copies found together once (existing `AlertDelivery` rows; no migration). T‑1092 (ADR‑017 addendum) — `ApiError(message, code, status)`; 35 hand-built `{'error'}` refusals converted (legacy `error` kept, `detail` and specific codes added); excluded from the auth-failure IP blocker so no ordinary refusal can now block an address; token-refresh 401s keep their Response with a `code`; guard test. Fixed KI‑038.
- **Tests:** 2678 passed, 1 skipped, 0 failed (full run, alone); no migration drift. **Not committed.**

- **Continued on request** (the owner committed KI‑126/T‑1092 as `61fb555`): T‑1091 batch 1 (ADR‑016 addendum). Views without a serializer were left out of the schema entirely; verification, users, compliance and reports now have per-app `openapi.py` descriptions of their real answers (generator errors 152 → 98, warnings 28 → 22; budgets ratcheted). Provider callbacks excluded. **Found and fixed:** `/auth/users/` used one view for collection and item, so `PATCH`/`DELETE` without an id (and `GET`/`POST` with one) were 500s — now two views, 405.
- **Tests:** 2682 passed, 1 skipped, 0 failed (full run, alone); schema valid; no migration drift. **Not committed.**

- **Continued again** (the owner committed batch 1 as `d0b6d15`): T‑1091 batch 2 — organizations (+ external API, theme), agents, payments, whatsapp (+ provisioning), billing, deal locks, voice (generator errors 98 → 29, warnings 22 → 11; budgets ratcheted). Gateway, Meta and Twilio webhooks excluded. **Found and fixed:** the organization feature-flag routes shared one view with their `<key>/` routes, so `DELETE` without a key (and `GET`/`PATCH` with one) were 500s — now 405. The `admin_user` guard test caught a schema description naming the field; reworded.
- **Tests:** full run 2684 passed, 1 failed (that guard; fixed, affected suites 30/30); full rerun **2685 passed, 1 skipped, 0 failed**. Schema valid; no migration drift. **Not committed.**

- **Continued again** (the owner committed batch 2 as `e9782ac`): T‑1091 batch 3 — the last 29 views (leads admin, audit, reports BI, notifications, properties, ai, config, core, security, resilience, campaigns, marketplace, observability), `swagger_fake_view` guards on four viewsets, five `ENUM_NAME_OVERRIDES`. **T‑1091 done, KI‑037 resolved:** generator errors and warnings 0 (from 152/28); budgets 0.
- **Tests:** 2686 passed, 1 skipped, 0 failed (full run, alone); `spectacular --validate --fail-on-warn` clean; no migration drift. **Not committed.**

- **Continued again** (the owner committed batch 3 as `f6a8edf`): started **M6 production readiness** (milestone file; roadmap) and finished **T‑6010** (ADR‑071): `scripts/ops/backup.sh` / `restore_drill.sh` / `common.sh`, `ops/systemd/` timers, `BackupRun` (`core 0005`) with `record_backup_run` and a read-only admin, backup gauges on `/metrics/`, alerts `BackupMissing`/`BackupFailed`/`RestoreDrillOverdue`/`BackupStatusAbsent` with promtool tests, the deploy ships scripts and units, `docs/runbooks/backups.md`. Verified end to end with real `pg_dump`/`gpg`/`pg_restore` on `postgres:15-alpine` (incl. tampered file, wrong key, open key file, db down, retention, upload hook). Fixed while testing: the ERR trap ran in pipeline subshells too (double record). Recorded KI‑127.
- **Tests:** 2704 passed, 1 skipped, 0 failed (full run, alone); `tests/test_backups.py` 18 passed; promtool clean; shellcheck clean; no migration drift. **Not committed.**

### Handoff → session 36 (supersedes the one above)
1. `git status`: the owner committed through `f6a8edf`; uncommitted is T‑6010 (scripts/ops, ops/systemd, `core 0005`, `apps/core/{admin,backups}.py`, the command, alerts, runbook, deploy.yml, M6 milestone). **Do not commit.** Run the full suite first, alone.
2. Dev: T‑6040 `check_release` → T‑6030 security review → T‑6020 load test → T‑6050 (M6 order). KI‑114/055/058 after the owner's small decisions; T‑4040 waits for the embedding-model choice.
3. Owner: as before, plus §71 — off-host backup destination and retention, who keeps the backup passphrase off the server, RPO/RTO targets; on each server install the timers and run the first backup and drill.

## Session 36 — 2026-11-27
- **Verified:** the owner committed T‑6010 as `21b61e5`; working tree clean at start.
- **T‑6040 done (ADR‑072):** `manage.py check_release` (`apps/core/release_checks.py`) checks production settings, frozen modules (fail in production, warn on staging), org overrides, dormant modules (regional DBs, partner feeds), pending migrations and Django's deploy checks. `remote_deploy.sh` runs it after migrating and before switching; older builds skip it. Runbook and checklist §72. Found KI‑128 (org admins can set the frozen deal-lock flag on their org; it has no effect).
- **Tests:** full suite 2719 passed, 1 skipped, 0 failed; no migration drift; `check` clean; shellcheck and bandit clean. **Not committed.**

### Handoff → session 37 (supersedes the one above)
1. `git status`: uncommitted is T‑6040 (`apps/core/release_checks.py`, `apps/core/management/commands/check_release.py`, `scripts/deploy/remote_deploy.sh`, `tests/test_release_check.py`, `tests/test_deploy_pipeline.py`, docs). **Do not commit.**
2. Dev: **T‑6030 security review pass**: start with `bandit -r apps/ -ll` and `pip-audit -r requirements/prod.txt` in the test image and triage; then a role × endpoint permission matrix test (`tests/test_permission_matrix.py`, from the URL conf and `apps/core/permissions.py`); `scan_plaintext` on a seeded DB; pentest scope document in `docs/runbooks/` or `docs/development/`. Then T‑6020 load test (`load_tests/`), T‑6050. KI‑128 is a small follow-up once the frontend settings page is checked.
3. Owner: §71 (backups) and §72: set `ENVIRONMENT` in each server's `.env` and run `check_release` once on each before the next deploy.

## Session 37 — 2026-11-27
- **Verified:** the owner committed session 36 (T‑6040) as `f981b4e` during this session.
- **T‑6030 done (ADR‑073, [SECURITY_REVIEW](SECURITY_REVIEW.md)):**
  - Bandit went from 20 medium findings to 0. The audit PDF no longer fetches URLs (it reads the logo from storage; the report download is https-only, with size caps); the 18 false positives carry a `nosec` reason; CI now fails on medium findings too.
  - pip-audit is clean.
  - Endpoint permission matrix: `apps/security/permission_matrix.py`, `tests/test_endpoint_matrix.py` and `manage.py permission_matrix`. It covers 427 endpoint × method pairs, with a reviewed list of 30 public ones, role refusals, and positive controls.
  - `scan_plaintext` is clean on seeded data, and its positive control was found.
  - Fixed `seed_data` (KI‑130) and the logo fetch (KI‑129). Wrote the pentest scope.
- **Mistake caught and fixed:** I had created `tests/test_permission_matrix.py` over an existing file (T‑1031a, 24 tests). The collection count against `HEAD` showed it. The original is restored unchanged, and the new tests are in `tests/test_endpoint_matrix.py`.
- **Tests:** 2731 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 38 (supersedes the one above)
1. `git status`: the owner committed T‑6040 as `f981b4e`; uncommitted is T‑6030. New files: `apps/security/permission_matrix.py`, `apps/security/management/`, `tests/test_endpoint_matrix.py`, `tests/test_security_review.py`, `docs/development/SECURITY_REVIEW.md`. Changed: `apps/audit/{pdf,tasks}.py`, `seed_data`, `ci.yml`, and `nosec` comments on 18 lines. **Do not commit.**
2. Dev: **T‑6020 load test.**
   - Read `load_tests/` (existing k6 scenarios) first.
   - Write a seeding command for 100k listings in a throwaway DB (batch `bulk_create` and the search-document backfill).
   - Add k6 scenarios for `POST /api/v1/search/` and `GET /api/v1/public/listings/search/`, then measure p95 against NFR‑PERF‑001/002 (300 ms REST, 400 ms search) and fix what misses.
   - Then T‑6050 (capacity and RPO/RTO notes).
   - KI‑128 is a small follow-up.
3. Owner: §71 backups; §72 set `ENVIRONMENT` and run `check_release` on each server; §73 choose the pentest vendor and run `scan_plaintext` on each server.

## Session 38 — 2026-11-27
- **T‑6020 done (ADR‑074, [load-test runbook](../runbooks/load-test.md)):**
  - **Tooling:**
    - `manage.py seed_load_data`: guarded, deterministic, listings through `save()`, plus leads and enquiries, with `--remove`;
    - `config.settings.loadtest`: prod with the throttles lifted; refuses production;
    - `load_tests/nfr.js`: k6 open model with per-kind p95 thresholds.
  - **Data:** 100k listings, 20k leads and 10k enquiries on `postgres:15-alpine`, the same Postgres as production.
  - **Found and fixed KI‑131:**
    - Duplicate collapsing ranked every matching listing. `EXPLAIN` showed a disk sort over 63k rows taking 500 ms, although no listing was in a cluster.
    - Only clustered rows are ranked now. Search max fell from 710 to 305 ms, and capacity on 2 CPUs doubled: gthread passes both NFRs at 40 req/s.
  - **Found KI‑132 (owner):**
    - Docker runs daphne, not the gthread setup in ADR‑041.
    - Daphne has no limit on requests in flight. Under overload, Postgres runs out of connections (`too many clients`) and requests fail with 500s, and `DB_CONN_MAX_AGE=0` does not prevent it.
    - Not changed: it is a production architecture choice. Option A (gthread for HTTP, daphne for `/ws/`) is recommended.
  - **New setting:** `DB_CONN_MAX_AGE`, default 60 (unchanged).
- **Tests:** 2738 passed, 1 skipped, 0 failed. **Not committed.**
- **Left running:** the containers `rt-load-db` (with the 100k data) and `rt-load-redis` are stopped, not removed, and the network `rt-load-net` remains; reuse them for T‑6050 or remove them with `docker rm rt-load-db rt-load-redis && docker network rm rt-load-net`.

### Handoff → session 39 (supersedes the one above)
1. `git status`: uncommitted T‑6030 (session 37) and T‑6020. T‑6020's new files: `apps/properties/management/commands/seed_load_data.py`, `config/settings/loadtest.py`, `load_tests/nfr.js`, `tests/test_load_seed.py`, `docs/runbooks/load-test.md`. Changed: `apps/properties/listing_search.py`, `config/settings/base.py`, `tests/test_search_duplicates.py`, `docs/runbooks/README.md`. **Do not commit.**
2. Dev: **T‑6050 capacity and recovery notes.** Base them on the load-test runbook numbers: roughly 20 req/s per CPU on gthread. Cover PgBouncer (needed for B/C in KI‑132, optional for A), worker and thread sizing per server size, Postgres `max_connections`, and WAL archiving or PITR as the option for RPO < 24 h. RPO and RTO targets stay with the owner. Then KI‑128.
3. Owner: **KI‑132** (choose the web server); §71 backups; §72 `ENVIRONMENT` + `check_release`; §73 pentest vendor and `scan_plaintext`; re-run the load test on staging hardware before launch.

## Session 39 — 2026-11-30
- **Verified:** the owner committed session 38 as `32e8465`; working tree clean at start. The roadmap still said M6 3/5 (now 5/5).
- **Owner decisions (asked at start):** KI‑132 option A; RPO 24 h / RTO 4 h (ADR‑075).
- **KI‑132 done:** `web` runs gunicorn gthread 2×8 (`WEB_SERVER`), a new `ws` container runs daphne for `/ws/`, deploy and rollback include it, and deploy.md has the proxy rule.
  - Verified in a freshly built image on the load network: WebSocket 101 with a JWT on `ws` (403 without one).
  - k6 at 40 req/s: search p95 171 ms, REST p95 35 ms, 0 of 4,805 failed, at most 19 DB connections.
- **T‑6050 done:** `docs/runbooks/capacity.md` (targets, RTO budget 3 h 15 min, WAL archiving path, sizing, connection budget about 30/100, PgBouncer threshold). Dump and restore of 100k listings: 2.3 s and 6.2 s.
- **Found and fixed:** KI‑133 (Redis `allkeys-lru` could evict Celery queues → `volatile-lru`).
- **Fixed:** KI‑128 (frozen org keys); KI‑068 (facets one scan: 391 → 95 ms). **Found:** KI‑134 (an unfiltered relevance search scores every row, 354 ms).
- **Note:** the load DB was re-created and re-seeded, because session 38's encryption key was gone. Its env file (with the new key) is in this session's scratchpad and may be lost; re-seed if so (7–8 min).
- **Tests:** 2755 passed, 1 skipped, 0 failed; no drift; check, bandit and shellcheck clean. **Not committed.**

### Handoff → session 40 (supersedes the one above)
1. `git status`: everything from session 39 is uncommitted. **Do not commit.**
   - New: `docs/runbooks/capacity.md`, `tests/test_org_config_frozen.py`.
   - Changed: `docker/entrypoint.web.sh`, `docker/docker-compose.prod.yml`, `scripts/deploy/remote_deploy.sh`, `ops/targets.prod/api.yml`, `apps/organizations/{models,services,views,openapi}.py`, `apps/properties/listing_search.py`, `tests/test_deploy_pipeline.py`, `tests/test_service_layer.py`, `tests/test_listing_search.py`, runbooks (deploy, backups, load-test, README) and the tracking docs.
2. Dev: **KI‑058 document upload hardening** without a vendor. Start in `apps/core/validators.py` `validate_document`:
   - sniff the magic bytes against the declared type;
   - re-encode image documents through `apps/core/images.py`;
   - refuse PDFs carrying `/JavaScript`, `/JS`, `/EmbeddedFile`, `/Launch` or `/OpenAction`;
   - tests in a new `tests/test_document_uploads.py`.
   
   Malware scanning (ClamAV container or a provider) is an owner decision; ask for it at the end. KI‑134 and KI‑055 need product/RBAC decisions; ask for those once too.
3. Owner: **§75, the proxy `/ws/` rule before the next deploy**; §71 backups; §72 `ENVIRONMENT` + `check_release`; §73 pentest vendor; Postgres settings for the chosen server size; load test on staging.
4. Local leftovers: containers `rt-web`, `rt-ws`, `rt-load-db`, `rt-load-redis` (network `rt-load-net`) and image `realtron-web:ki132`. Remove with `docker rm -f rt-web rt-ws rt-load-db rt-load-redis && docker network rm rt-load-net && docker rmi realtron-web:ki132`.

## Session 40 — 2026-11-30
- **Verified:** the owner committed session 39 as `ae1d895`, and the working tree was clean at the start. The roadmap's M6 table still listed T‑6050 as `[ ]`; it is now `[x]`.
- **KI‑058 done (ADR‑076):** `apps/core/documents.py`.
  - The sniffed type must match the declared one. Image documents are re-encoded through T‑1110.
  - PDFs are refused for active content (decoded names, compressed object streams, text past a short `/Length`), encryption, a header not at offset 0, or appended data. `/OpenAction` alone is allowed (a deviation from the handoff; see the ADR).
  - **ClamAV** (owner): `apps/core/malware.py`, a `clamav` compose service, fail closed.
  - **Wired in:** `validate_document` had no caller. The real path is WhatsApp: `_handle_image` (OCR and chat images now reach the LLM re-encoded), the document branch, and `WhatsAppMediaDownloader` before the Cloudinary archive.
- **Found and fixed KI‑135:** WhatsApp listing photos were stored raw, bypassing T‑1110: EXIF/GPS kept, no hashes.
- **KI‑055 done (owner):** PUT/PATCH follow `can_manage`. **Correction:** the question said `can_manage` includes org admins; it does not. That is now KI‑136, for the owner.
- **Owner decisions (asked this session):** ClamAV container; newest-first empty search; edit rights follow `can_manage`.
- **KI‑134 done (ADR‑077, continued after the owner's "continue"):**
  - `narrows()`: an empty relevance search runs as `newest`, and the response reports `sort`.
  - `models.listed_at_key()` and the concurrent index `prop_newest_idx` (`properties 0052`). Even an explicit `newest` sort used to scan every row, because no index served its key.
  - On the 100k DB: 370 → 42 ms, with facets 453 → 109 ms, cursor pages 40 ms.
  - The staged contract migrations are renumbered to 0053/0054.
  - The load DB now has 0052 applied.
- **Owner decisions (third round, the owner asked to be asked):** KI‑136 org owners and admins; KI‑112 deletion everywhere; KI‑127 S3-compatible bucket; T‑4040 Gemini embeddings + pgvector.
- **KI‑136 done:** `can_manage` and `_manage_q` include org owners and admins. `moderation.decide` now requires staff and refuses an org admin on their own organization's listing.
- **KI‑112 done:** deletion is open in every market, with one open request at a time.
- **KI‑127 hook done:** `ops/upload_s3.sh` and `ops/s3-lifecycle.json`, verified with the real aws-cli against s3mock (byte-identical copies, lifecycle accepted). The owner creates the bucket.
- **T‑4040a done:** pgvector was not in any image. `docker/Dockerfile.db` (PostGIS Alpine + pgvector 0.8.0) is built and checked. T‑4040b/c are recorded.
- **T‑4040b done (after "continue"):**
  - The production base is `postgres:15.20-alpine` + pgvector. A data directory from `postgres:15-alpine` opened with an identical sort order and a clean amcheck.
  - Tests, CI (`.github/actions/start-db`), live evals, e2e and dev use the PostGIS 3.5 base.
  - CI pushes a content-addressed `db` image; the deploy pulls it as `realtron-db:current` and stops cleanly if it is missing.
- **T‑4040c done (second "continue"), ADR‑080:**
  - `KnowledgeChunk`, migration `ai 0013`, on the primary database only via the router's `PRIMARY_ONLY`, so regional clusters need no pgvector and regional orgs' knowledge is refused.
  - Gemini `gemini-embedding-001` at 768 dimensions, unit length, with a query cache.
  - Hybrid retrieval: HNSW cosine plus GIN full text, merged by RRF, falling back to text only.
  - `get_market_info` with refs, dates and outdated flags; prompt v11, flag `feature_market_knowledge`.
  - `ingest_knowledge` (packs, files, `--embed-pending`); the deploy refreshes the packs and only warns on failure. Runbook `knowledge.md`.
  - New KI‑137 (packs undated), KI‑138 (no org-admin API, T‑4040d), KI‑139 (static block still in the prompt). No new dependency. Eval gate 100%.
- **Tests (final, after T‑4040c):** 2844 passed, 1 skipped, 0 failed; eval gate 100%; check, drift, bandit and shellcheck clean. **Not committed.**
- **Tests (before T‑4040c):** 2820 passed, 1 skipped, 0 failed (on the new image); no drift; check, bandit, shellcheck and actionlint clean. **Not committed.**

### Handoff → session 41 (supersedes the one above)
1. `git status`: everything from session 40 is uncommitted. **Do not commit.**
   - New: `apps/core/documents.py`, `apps/core/malware.py`, `tests/test_document_uploads.py`, `tests/test_malware_scan.py`, `tests/test_listing_edit_rights.py`.
   - Changed: `apps/core/validators.py`, `apps/whatsapp/router.py`, `apps/whatsapp/media_services.py`, `apps/properties/views.py`, `config/settings/base.py`, `docker/docker-compose.prod.yml`, `.env.example` and the tracking docs.
   - Also new: `apps/properties/migrations/0052_newest_index.py`, `tests/test_search_empty.py`.
   - Also changed: `apps/properties/{models,listing_search,search_views,public_views}.py`, `tests/test_listing_search.py`, `tests/test_listing_contract.py`, `docs/runbooks/load-test.md`.
   - Staged migrations renamed (the old names show as deleted, the new ones as untracked): `contract_migrations/0053_drop_listing_v1_columns.py`, `0054_drop_prop_fts_gin.py`.
2. Dev: backend KIs (KI‑092/101/104/110/114/121), then T‑4040d. T‑4040 is done (DEVELOPMENT_STATUS "Next task"; ADR‑079 explains the release coupling). Session 40 also added: `scripts/ops/upload_s3.sh`, `ops/s3-lifecycle.json`, `docker/Dockerfile.db`, `tests/test_backup_upload_s3.py`. Changed: `apps/properties/lifecycle.py`, `apps/moderation/services.py`, `apps/compliance/{views,openapi}.py`, `.github/workflows/deploy.yml`, `docs/runbooks/backups.md`. Small follow-ups:
   - `check_release` warns when `CLAMAV_HOST` is empty with `ENVIRONMENT=production`;
   - a Prometheus counter for document refusals by reason;
   - re-run `load_tests/nfr.js` with an image built from this tree (the load DB already has 0052).
4. Owner: **KI‑136** (org admins and listing rights); §75 proxy `/ws/` rule; §76 ClamAV RAM and the EICAR check on staging; §77 `properties 0052` on a direct connection; §71 backups; §72 `ENVIRONMENT` + `check_release`; §73 pentest vendor.
5. Local leftovers: unchanged from session 39 (`rt-web`, `rt-ws`, `rt-load-db`, `rt-load-redis`, network `rt-load-net`, image `realtron-web:ki132`).

## Session 41 — 2026-11-30
- **Verified:** the owner committed session 40 as `9b178a1`, and the working tree was clean at the start.
- **KI‑104 done (ADR‑082):** the seller confirmation code is stored as `blind_index` (HMAC, `FIELD_HASH_KEY`) and checked in constant time.
  - Migration `escrow 0009` keeps the column name and widens it (rolling-safe), then hashes existing codes.
- **KI‑101, two items done:**
  - The legacy `/api/v1/properties/` list and detail hide phone numbers and emails in private sellers' text from non-managers.
  - Deal locks (API and AI tool) use `visible_to`, not `is_active` only.
  - Left: the saved-search limits, and the report's blacklist line (owner/privacy decision).
- **KI‑058 follow-ups done:** `check_release` warns when `CLAMAV_HOST` is empty, and the metric `realtron_documents_rejected_total{reason}` counts refused documents.
- **T‑4040d done (ADR‑081):** `/api/v1/ai/knowledge/` for org owners and admins.
  - Markdown or text, as JSON or a file; list, passages and delete.
  - Limits, a rate limit, an organization lock, audit, background embedding, and 409 for regional organizations.
  - The file text is PII-masked like JSON.
- **New KIs:** KI‑140 (seller-confirm accepts no code), KI‑141 (PDF knowledge needs a library), KI‑142 (FAQ contacts are masked), all owner decisions.
- **Tests:** the first full run had 14 failures from this session's changes, all fixed (sandbox fixtures, form-masking parsers). Final run: **2880 passed, 1 skipped, 0 failed**. No drift; check and bandit clean. **Not committed.**

### Handoff → session 42
1. `git status`: session 41 is uncommitted. **Do not commit.**
   - New: `apps/ai/knowledge_views.py`, `apps/escrow/migrations/0009_hash_seller_token.py`, `tests/test_deal_seller_token.py`, `tests/test_legacy_listing_redaction.py`, `tests/test_org_knowledge_api.py`.
   - Changed: `apps/ai/{knowledge_store,openapi,tasks,urls,_tools_deals}.py`, `apps/core/{documents,metrics,release_checks,throttles}.py`, `apps/escrow/{models,serializers,views}.py`, `apps/properties/serializers.py`, `config/settings/base.py`, `tests/factories.py` (`make_live_property`), several deal-lock tests, `docs/runbooks/knowledge.md` and the tracking docs.
2. Dev: start with the load re-run. Build an image from this tree, then run `load_tests/nfr.js` against the 100k load DB (runbook `load-test.md`; the load DB already has `properties 0052`). Record the p95 values in TESTING_STATUS.
   - Then: the KI‑101 saved-search limits (`apps/preferences/alerts.py` `run_due`), if the beta needs them.
3. Owner: KI‑140, KI‑141, KI‑142, the KI‑101 blacklist line; checklist §80 (escrow 0009), §79, §78, §75, §76, §77, §72, §73; KI‑137 content owner; T‑2072 golden set.
4. Local leftovers: unchanged (`rt-web`, `rt-ws`, `rt-load-db`, `rt-load-redis`, network `rt-load-net`, image `realtron-web:ki132`).

## Session 42 — 2026-11-30 (continued after "continue")
- **NFR load re-run done:**
  - Images were built from this tree: `docker/Dockerfile.web`, and `docker/Dockerfile.db` on the production base. The 100k load DB moved to the pgvector image without reseeding; `ai 0013` and `escrow 0009` were applied.
  - Both NFRs are met up to **100 req/s on 2 CPUs** (search p95 254 ms, REST p95 116 ms, 0 failed). At 120 req/s it saturates at ~104 req/s and queues, with 0 errors.
  - capacity.md now plans with ~25 req/s per cloud vCPU until staging measures.
- **Found:** one bad 80 req/s run was macOS idle sleep on battery (151 s), not the app. It was confirmed with `pmset -g log` and repeated under `caffeinate -i`. A pytest run overlapping the first 20 req/s step was also re-run; there was no real difference.
- **KI‑101 (ADR‑083):** `run_due` is time-budgeted (`SAVED_SEARCH_RUN_BUDGET_SECONDS`) instead of capped at 500 per beat. The rest of KI‑101 is product rules or the owner's.
- **Tests:** 2882 passed, 1 skipped, 0 failed. **Not committed.**

### Handoff → session 43 (supersedes the one above)
1. `git status`: the owner committed session 41 as `632e485` during this session; session 42 is uncommitted. **Do not commit.** Session 42 changed `apps/preferences/alerts.py`, `config/settings/base.py`, `tests/test_mvp_listings_alerts.py`, `docs/runbooks/{load-test,capacity}.md`, the go-live checklist and the tracking docs.
2. Dev: no dev-only backlog is left. Ask the owner, at the start, for:
   - the launch server size, to set `postgres -c` options on the `db` service in `docker/docker-compose.prod.yml` (capacity.md table);
   - whether to start M5 (Expansion: second market, partners; the PRD roadmap), which needs a milestone file and scope;
   - decisions on KI‑140/141/142 and the KI‑101 blacklist line.
3. Owner: as in DEVELOPMENT_STATUS "Next task".
4. Local leftovers:
   - New this session: images `realtron-web:s41` and `realtron-db:load`; container `rt-web-s41` (stopped); `rt-load-db` now runs `realtron-db:load` on the same volume; the old container is kept as `rt-load-db-old` (stopped).
   - Older: `rt-web`, `rt-ws`, `rt-load-redis`, network `rt-load-net`, image `realtron-web:ki132`.
   - Remove all of these with `docker rm -f rt-web rt-ws rt-web-s41 rt-load-db rt-load-db-old rt-load-redis && docker network rm rt-load-net && docker rmi realtron-web:ki132 realtron-web:s41 realtron-db:load`. That deletes the load DB's container but not its volume.

## Session 43 — 2026-11-30 ("ask the blockers and continue")
- **Owner decisions asked and recorded** (ADR‑085):
  - **Sizing:** `PG_*` and `GUNICORN_*` in `.env` drive `docker/docker-compose.prod.yml` (defaults unchanged); `.env.example` documents them; compose interpolation and the Postgres flags were checked against a real container.
  - **KI‑140:** `DealLockSellerConfirmView` returns 400 `seller_code_required` when the deal's agent or an org developer sends no code.
  - **KI‑142:** knowledge `text`/`title` on `PRIVACY_MASK_FIELD_ALLOWLIST`; file text follows the same allow-list.
  - **KI‑101 blacklist:** `owner_blacklisted` only for staff and the listing's org; others get `support_review`.
  - **KI‑141:** `pypdf==7.1.0` (newest release older than two weeks; pip-audit clean); `apps/ai/knowledge_files.py` (sanitize → pypdf, page/char budgets, no-text-layer refusal).
- **M5 started:** `milestones/MILESTONE_05_EXPANSION.md` with an audit of existing AE support, 15 tasks over six tracks, order and owner dependencies.
- **T‑5011 (ADR‑084):** `apps/core/arabic.py` + `properties 0053_arabic_search_fold` (DB function in the `search_tsv` trigger, backfill of Arabic rows); query folding in `build_prefix_tsquery`. Staged contract migrations renumbered to 0054/0055 (README fixed; it was one step stale).
- **Tests:** +3 report-visibility, +1 seller-code, +3 knowledge allow-list, +6 PDF, +7 Arabic search, +1 deploy sizing. Full run: **2902 passed, 1 skipped, 0 failed**. No drift; check and bandit clean. **Not committed.**

- **Continued ("continue"):**
  - **T‑5012 (ADR‑086):** `locations.normalise` folds Arabic; `locations 0004` (Arabic `match_key` re-derive, Arabic aliases for the seeded AE places); aliases of every level in search criteria and the autocomplete. `tests/test_arabic_places.py`.
  - **T‑5013a (ADR‑087, KI‑143):** the first 43 Arabic eval cases passed 21 of 43, with fairness at 4 of 15. Arabic patterns, on folded text, were added to guardrails, the fairness policy, untrusted listing text and grounding; all 43 now pass and the gate requires Arabic in four offline suites. A test guards the folded spelling of the patterns.
  - Full run: **2910 passed, 1 skipped, 0 failed**.

- **Owner round 5** (asked at "continue and ask if anything needed"): permit + BRN + ORN required for AE (flagged); AE rents yearly with cheques; Arabic reviewer and paid evals approved; aim at AE staging readiness.
- **T‑5015 (ADR‑088):** AE rents per year with cheques (`shown_price`, `rent_terms`, `price_display`), yearly budgets in AE, `rent_cheques_min` (listings accepting at least N cheques; the question said "maximum", the filter matches what a tenant means), fact check accepts the period equivalent. `tests/test_ae_rent.py`.
- Full run: 2914 passed, 1 skipped, 3 failed (new tests only); fixed; targeted re-run 15 passed.

### Handoff → session 44
1. `git status`: the owner committed session 42 as `7f42bbf`; session 43 is uncommitted. **Do not commit.**
   - New in 43: `apps/locations/migrations/0004_arabic_place_names.py`, `tests/test_arabic_places.py`, `apps/ai/knowledge_files.py`, `apps/core/arabic.py`, `apps/properties/migrations/0053_arabic_search_fold.py`, `tests/test_arabic_search.py`, `tests/test_report_blacklist_visibility.py`, `docs/development/milestones/MILESTONE_05_EXPANSION.md`; staged `contract_migrations/0054_*`, `0055_*` (renamed from 0053/0054).
   - T‑5015: `apps/markets/registry.py`, `apps/properties/{criteria,listing_search,public_views}.py`, `apps/ai/{_tools_listings,grounding}.py`, `tests/test_ae_rent.py`, `tests/test_search_empty.py`.
   - Changed in 43 (continued): `apps/ai/{guardrails,untrusted,grounding}.py`, `apps/ai/evals/offline.py` and `evals/data/{safety,fairness,indirect,grounding}.jsonl`, `apps/properties/criteria.py`, `apps/locations/{services,views}.py`, `tests/test_ai_evals.py`.
   - Changed in 43: `.env.example`, `requirements/base.txt`, `apps/ai/{knowledge_views,openapi}.py`, `apps/escrow/{views,openapi}.py`, `apps/reports/tasks.py`, `apps/properties/text_search.py`, `config/settings/base.py`, `docker/docker-compose.prod.yml`, tests (`test_deal_seller_token`, `test_deploy_pipeline`, `test_mvp_data_protection`, `test_org_knowledge_api`, `test_pii_field_allowlist`, `test_search_indexes`, `test_listing_contract`), docs.
   - The test image was rebuilt (`REBUILD=1`) for pypdf.
2. Dev: **T‑5014** licence numbers (see DEVELOPMENT_STATUS "Next task"); then the T‑5013b review sheet and T‑5016.
3. Owner: UAE go-ahead, legal review, licence rules (T‑5014), Arabic reviewer (T‑5013); checklist §81 and earlier items.
4. Local leftovers: unchanged from session 42 (see that handoff for the cleanup command).

## 2026-12-01 — Session 44: global launch backlog
- **Objective:** implement the global-launch backlog from the owner's round-6 decisions (5 markets).
- **Completed:** T‑5101, T‑5102, T‑5103, T‑5014, T‑5104, T‑5105, T‑5106, T‑5107, T‑4070, T‑4080, T‑4100, T‑5108, T‑5016; T‑5013b review sheet (ADR‑089).
- **Resolved:** KI‑077, KI‑080, KI‑081, KI‑098, KI‑114, KI‑139. KI‑086 is partly resolved (images open). KI‑137 code is done; it needs content owners.
- **Tests:** full run 2985 passed, 1 skipped, 2 failed. Both were outdated "US has no schema" asserts, now updated and re-run green. bandit is clean (medium/high); there is no migration drift.
- **Next:** T‑5109 owner inputs, then staging per market.



## 2026-12-01 — Session 45: non-owner backlog and AI specialist reviews
- **Objective:** finish all backend work that needs no owner input; act as the domain reviewer (owner-authorised) for the market packs and the Arabic sheet.
- **Completed:** T‑5110 (ADR‑090); T‑5013b closed.
- **Resolved:** KI‑045, KI‑057, KI‑084 (code), KI‑069, KI‑053, KI‑020, KI‑059, KI‑092, KI‑082, KI‑086 (code), KI‑137 (AI review). KI‑091 partly.
- **Tests:** full suite **3010 passed, 1 skipped, 0 failed** (688 s). bandit -ll: 0 issues. `makemigrations --check`: clean. `manage.py check`: no issues.
- **Next:** T‑5109 owner inputs, then staging per market.

### Handoff → session 46
1. `git status`: sessions 43–45 are uncommitted. **Do not commit.**
2. Dev: nothing left that does not need the owner. T‑1032b‑2 / T‑1070g‑2 stay release-gated.
3. Owner: legal review (packs are AI-reviewed, not legally signed off), Stripe prices, Firebase, Google Maps key, `OSM_POI_AREAS`, PKR rate, `LICENCE_REQUIRED_MARKETS=AE`, encryption key backup, eval API key and paid runs (T‑2072), GitHub push for CI; checklist §83 production commands.

## 2026-12-02 — Session 46: frontend backend gaps (FBG‑001…061)
- **Objective:** close the backend gaps in the web frontend's gap analysis, per the owner's decisions of 2026‑12‑02 (ADR‑091; skip Future items 003, 019, 029, 031, 032, 033).
- **Completed:** every in‑scope FBG item (see IMPLEMENTATION_LOG). The frontend docs (`pakpropaiweb/docs/frontend`) were updated: gap register Closed, gap analysis §3–4, API map §15 as built, KI‑FE statuses "backend fixed, FE to adopt", changelog.
- **Continued after a usage limit:** the first context stopped while the full suite was running and reported it as passing; its output file was empty. The re‑run found **10 failed** (3064 passed): all guard tests tripped by the new code (public allow‑list, staged migration numbering, data‑protection lists, one schema warning, billing usage opened to viewers, PK literals). All fixed; billing usage was put back to owner/org admin only rather than loosening the T‑1031b test.
- **New KI:** KI‑144 (admins with no platform role keep full access).
- **Tests:** first full run 3064 passed, 1 skipped, **10 failed** (fixed, above); final full run **3071 passed, 1 skipped, 0 failed** (481 subtests, 734 s). `makemigrations --check` clean; `manage.py check` no issues; bandit `-ll`: one medium finding, the pre-existing B608 in `properties 0053` (session 43), none from session 46. **Not committed.**

### Handoff → session 47
1. `git status`: session 46 is uncommitted. **Do not commit.** New files are listed in IMPLEMENTATION_LOG; the staged org contract migration shows as deleted `0030_drop_admin_user.py` and untracked `0031_drop_admin_user.py`.
2. Dev: nothing in the gap register is left except the Future items. The frontend adopts the new contracts (its KI‑FE list).
3. Owner: GO_LIVE_CHECKLIST §84 (migrations, `create_personal_orgs`, `WHATSAPP_AGENT_TEMPLATES`, `PLAN_PRICES_JSON`, cookie domain/origins, staging schema flag, KI‑144 platform roles); the T‑5109 items from session 45 remain.

## 2026-12-03 — Session 47: frontend backend gaps (FBG‑063…085)
- **Objective:** close the 23 gaps that frontend sessions 10–20 added, per the owner's decisions of 2026‑12‑03 (ADR‑092).
- **Completed:** FBG‑063…085. Frontend docs updated (gap register 1.8, API map, KI‑FE, changelog).
- **Also found and fixed:** CSV exports, PII summary and erasure were not limited to the caller's organization (wider than FBG‑082); any organization admin could open another organization; a renewed session survived a password change.
- **Reported, not changed:** KI‑145.
- **Tests:** first full run 3091 passed, 1 skipped, **6 failed** (old expectations, mocks and staged migration numbering; fixed). Final run: see TESTING_STATUS. **Not committed.**

### Handoff → session 48
1. `git status`: session 47 is uncommitted. **Do not commit.** The staged contract migration is now `0033_drop_admin_user.py`.
2. Owner: GO_LIVE_CHECKLIST §85.

## 2026-12-08 — Session 48: frontend backend gaps (FBG‑086…109)
- **Objective:** close the 24 gaps that frontend sessions 23–39 added (ADR‑093). The owner decided FBG‑091 (org's own approved templates, no marketing), FBG‑098 (org's confirmed number, else platform number), FBG‑107 (no hard delete), FBG‑090 (published, under offer and pending listings count).
- **Completed:** FBG‑086…109. Frontend docs updated (gap register 1.9, API map "Contracts shipped in backend session 48", KI‑FE statuses, changelog).
- **Notable:** listing staff (`lifecycle.is_staff`) is now super/ops admins only; billing, AI, support and compliance admins lose listing, organization-write and agent-approval access (admins with no platform role keep everything, KI‑144).
- **Tests:** first full run 3117 passed, 1 skipped, **2 failed** (guard tests; fixed). Final run **3118 passed, 1 skipped, 0 failed**. No migrations. **Not committed.**

### Handoff → session 49
1. `git status`: session 48 is uncommitted on top of `c045d69`. **Do not commit.** New: `apps/whatsapp/inbox_schema.py`, `tests/test_fbg_session48.py`.
2. Dev: only the Future gaps (003, 019, 029, 031–033) are left. The frontend adopts the session-48 contracts.
3. Owner: GO_LIVE_CHECKLIST §86 (`WHATSAPP_PUBLIC_NUMBER`, platform roles) and §85.

## 2026-12-08 — Session 49: frontend backend gaps (FBG‑110…124)
- **Objective:** close the 15 gaps that frontend sessions 40 and 42 added (ADR‑094). The owner decided FBG‑110 (phrases match), FBG‑113 (super/compliance review only), FBG‑119 (frozen modules only through `CONFIG_UNFROZEN_FLAGS`).
- **Completed:** FBG‑110…124. Frontend docs updated (gap register 1.13, API map "Contracts shipped in backend session 49", changelog).
- **Follow-up:** FBG‑125 (frontend s43): the overview breakdowns shared one field instance, so the schema kept only `errors`; a fresh field per key now. No other reused field instance found.
- **Also found and fixed:** the same empty-schema bug as FBG‑118 in `WhatsAppSessionHeader` and `ReportHistoryItem`; `security/events/?ip=` with a bad address; `screenings/?date_from=` with a bad date (both 400 now).
- **Tests:** first full run 3132 passed, **2 failed, 5 errors** (old expectations; fixed). Final run **3139 passed, 1 skipped, 0 failed**. One migration (`compliance 0007`). **Not committed.**

### Handoff → session 50
1. `git status`: session 49 is uncommitted on top of `14b6d73`. **Do not commit.** New: `apps/ai/ops_schema.py`, `apps/compliance/migrations/0007_screening_review.py`, `tests/test_fbg_session49.py`.
2. Dev: only the Future gaps (003, 019, 029, 031–033) are left. The frontend adopts the session-48 and session-49 contracts.
3. Owner: GO_LIVE_CHECKLIST §87, §86, §85.

## 2026-12-10 — Session 50: frontend backend gaps (FBG‑126…135)
- **Objective:** close the gaps that frontend sessions 45–51 added (ADR‑095). No owner decision was needed (all additive except FBG‑127 paging).
- **Completed:** FBG‑126…133, 135. FBG‑134 was already committed (`388a01e`); the register now says so. Frontend docs updated (gap register 1.25, API map "Contracts shipped in backend session 50", KI‑FE statuses, changelog).
- **Found:** nothing in production called `MetricsCollector.record_latency`, so observability percentiles were always 0; the webhook now records its request time. The erasure‑failed alert had never been written (`severity=` is not a `Notification` field).
- **Tests:** new `tests/test_fbg_session50.py` (20); `tests/test_observability.py` updated (collector). Full run **3209 passed, 1 skipped, 0 failed** (484 subtests). No migrations. **Not committed.**

### Handoff → session 51
1. `git status`: session 50 is uncommitted on top of `b3d82ae`. **Do not commit** unless the owner asks. New: `tests/test_fbg_session50.py`.
2. Dev: only the Future gaps (003, 019, 029, 031–033) are left. The frontend adopts the session‑50 contracts. Other tracked routes (`celery.process_whatsapp`, …) still record no latency.

## 2026-12-10 — Session 51: frontend backend gaps (FBG‑136…156)
- **Objective:** close the gaps that frontend sessions 52–63 added (ADR‑096). No owner decision was needed.
- **Completed:**
  - FBG‑136…156. FBG‑152 is only partly closed: the pending‑action texts stay English, so the web labels them by `tool`.
  - Frontend docs updated: gap register 1.36, API map "Contracts shipped in backend session 51", KI‑FE statuses, changelog.
- **Found:**
  - The investment return left out the loan repaid and counted payments after the loan ended (FBG‑150: −134 % on a sound purchase).
  - Hand‑off requests were never recorded.
  - The copilot let any organization admin connect, and the first disconnect turned it off for everyone.
  - Admins could assign another organization's agent to a listing.
  - Exports with a bad day were queued and never finished.
- **Tests:** new `tests/test_fbg_session51.py` (34). Updated: `test_copilot_stream`, `test_mvp_data_protection`, `test_public_listings`. Full run **3241 passed, 1 skipped, 1 failed** (484 subtests, 903 s): the failure was `test_llm::test_market_neutral_templates`, because the new `search.parse` prompt named Urdu and marla. The prompt was made market‑neutral (`{area_unit}`, `{currency}`), and a render test was added. Then `test_llm` and `test_fbg_session51` were re‑run (43 + 34 passed), which gives 3243 passed, 1 skipped. Migrations `reports 0004`, `leads 0033`. **Not committed.**

### Handoff → session 52
1. `git status`: session 51 is uncommitted on top of `6b40a04`. **Do not commit** unless the owner asks.
   - New files: `apps/ai/search_parse.py`, `apps/leads/saved_listing_views.py`, the two migrations, `tests/test_fbg_session51.py`.
2. Deploy: GO_LIVE §88 (migrations; optional `REPORT_EXPORT_RATE`, `SEARCH_PARSE_RATE`).
3. Dev:
   - Only the Future gaps (003, 019, 029, 031–033) are left.
   - The frontend adopts the session‑51 contracts and adds `reports` to its workspace notification paths.
   - Possible follow‑up: localized pending‑action texts (FBG‑152 partial).

## 2026-12-11 — Session 52: frontend backend gaps (FBG‑157…161)
- **Objective:** close the gaps that frontend sessions 64–65 added (ADR‑097).
- **Owner decision 2026‑12‑11:** FBG‑158 retires the freelance profile; `Agent.license_number` is the one licence.
- **Completed:** FBG‑157…161. Frontend docs updated: gap register 1.39, API map "Contracts shipped in backend session 52", KI‑FE‑157, KI‑FE‑170…173, changelog.
- **Found:** five more endpoints answered 500 for a day the calendar lacks: lead list filters, activities `before`, reschedule, listing `expires_before`, campaign schedule. All were fixed with FBG‑159.
- **Note:** KI‑FE‑173 asked for owner approval for FBG‑161. It was built to the frontend matrix's `leads.merge` roles (owner, org admin, team manager, CRM operator); the owner is to confirm.
- **Tests:** new `tests/test_fbg_session52.py` (14). Rewritten: `test_freelance_profile`. Updated: `test_agent_dashboard`, `test_membership_phase_c`, and the staged contract migrations' dependencies. Full run **3256 passed, 1 skipped, 2 failed** (484 subtests, 856 s). The two failures were out‑of‑date expectations: `test_agent_dashboard` (another organization's agent is now 404, not 403) and `test_membership_phase_c` (the staged contract migrations must sit on `agents 0017`; their dependencies were repointed). Both files were re‑run (39 passed), which gives 3258 passed, 1 skipped. Migration `agents 0017` (data). **Not committed.**

### Handoff → session 53
1. `git status`: session 52 is uncommitted on top of `f07cff4` (session 51 committed). **Do not commit** unless the owner asks.
   - New files: `apps/core/dates.py`, `apps/agents/migrations/0017_freelance_licence_to_agent.py`, `tests/test_fbg_session52.py`.
2. Deploy: GO_LIVE §89.
3. The staged T‑1032b‑2 files are still named `0016_…`/`0033_…`. Renumber them when they move (see the README).
4. Dev:
   - Only the Future gaps (003, 019, 029, 031–033) are left.
   - The frontend adopts the session‑52 contracts.
   - Drop `freelance_agent_profiles` after one release.

## 2026-12-11 — Session 53: frontend backend gaps (FBG‑162, FBG‑163)
- **Objective:** close the gaps that frontend session 66 added (ADR‑098). The owner asked for the fix.
- **Completed:** FBG‑162, FBG‑163. Frontend docs updated: gap register 1.41, API map "Contracts shipped in backend session 53", KI‑FE‑174, changelog.
- **Found:** a merge also failed when the duplicate had a syndication submission with a commission record (the record is protected); fixed by moving the submission.
- **Tests:** full suite **3265 passed, 1 skipped, 0 failed** (484 subtests, 863 s). `test_lead_merge` +6, `test_openapi_schema` +1. No migration. **Not committed.**

### Handoff → session 54
1. `git status`: session 53 is uncommitted on top of `fe48c25`. **Do not commit** unless the owner asks. New: `apps/leads/merge.py`.
2. Dev: only the Future gaps (003, 019, 029, 031–033) are left. The frontend adopts the session-53 contracts.

## 2026-12-11 — Session 54: frontend backend gaps (FBG‑164…168)
- **Objective:** close the gaps that frontend session 67 added, in two rounds (ADR‑099).
- **Completed:** FBG‑164…168. Frontend docs updated: gap register 1.44, API map "Contracts shipped in backend session 54", KI‑FE‑041, 114, 161, changelog.
- **Tests:** full suite **3285 passed, 1 skipped, 0 failed** (484 subtests, 978 s). New: `test_fbg_session54`; `listing_copy` eval suite extended. No migration. **Not committed.**

### Handoff → session 55
1. `git status`: sessions 53 and 54 are uncommitted on top of `fe48c25`. **Do not commit** unless the owner asks. New: `apps/leads/merge.py`, `apps/ai/copy_checks.py`, `tests/test_fbg_session54.py`.
2. Owner: GO_LIVE §91.
3. Dev: only the Future gaps (003, 019, 029, 031–033) are left.

## 2026-12-11 — Session 55: frontend backend gap (FBG‑169)
- **Objective:** close the gap that frontend session 68 added.
- **Completed:** FBG‑169, and the same fault in the new-listing alert. Frontend docs updated: gap register 1.46, API map "Contracts shipped in backend session 55", KI‑FE‑176, changelog.
- **KI‑147 (owner decision 2026‑12‑11):** the new-listing alert goes out on first publication only, to the listing organization's own leads.
- **Tests:** full suite **3302 passed, 1 skipped, 0 failed** (484 subtests, 865 s). No migration. **Not committed.**

### Handoff → session 56
1. `git status`: session 55 is uncommitted on top of `8b42965`. **Do not commit** unless the owner asks. New: `tests/test_fbg_session55.py`.
2. Dev: only the Future gaps (003, 019, 029, 031–033) are left, and FBG‑152 partly.

## 2026-12-11 — Session 56: KI‑145, KI‑146 (ADR‑100)
- **Objective:** the two privacy defects the master audit verified (workspace `docs/project-management/UNIFIED_GAP_ANALYSIS.md`, UG‑001/UG‑002); owner approved both.
- **Completed:** KI‑145, KI‑146 (see IMPLEMENTATION_LOG). Schema: `Agent` loses `national_id_number`/`tax_id_number`; `AgentSelf`/`AgentAdmin` keep them (frontend snapshot regenerated, frontend session 70).
- **Found:** FBG‑170 (billing endpoints are legacy‑role scoped and return to legacy pages; manual invoices missing; Stripe errors uncaught) — registered in the frontend gap register.
- **Tests:** new tests fail on the old code (5 of 8, 4 of 5) and pass on the new; full suite **3315 passed, 1 skipped, 0 failed** (484 subtests, 1146 s). No migration. **Not committed.**

### Handoff → session 57
1. `git status`: session 56 is uncommitted on top of `a474dbc`. **Do not commit** unless the owner asks. New: `tests/test_agent_identity_privacy.py`, `tests/test_ki146_session_scope.py`.
2. Dev: FBG‑170, then the frontend billing screens (FE‑BILL‑001…003).


## 2026-12-11 — Session 57: FBG‑170 billing for the workspace (ADR‑101; master BE‑BILL‑001)
- **Objective:** make the billing endpoints usable by the `/w` billing screens (master session 3).
- **Completed:** FBG‑170 (see IMPLEMENTATION_LOG). Schema: `BillingInvoice` gains `source`, `plan`, `period_start`, `period_end` (additive); 403/502 responses documented. Frontend snapshot regenerated (frontend session 71).
- **Tests:** new tests 9/9 pass, 8 fail on the old code; full suite **3324 passed, 1 skipped, 0 failed** (484 subtests, 1021 s); `spectacular --validate --fail-on-warn` clean. No migration. **Not committed.**

### Handoff → session 58
1. `git status`: session 57 is uncommitted on top of `a040960`. **Do not commit** unless the owner asks. New: `tests/test_fbg170_billing_workspace.py`.
2. Dev: only the Future gaps (003, 019, 029, 031–033) are left. `payment-settings/` is still legacy‑role scoped (frontend FE‑ORG‑P3 will need it moved to `_billing_org`).

## 2026-12-11 — Session 58: FBG‑171 campaigns for the workspace (ADR‑102; master FE‑CAMP‑001)
- **Objective:** make the campaign endpoints usable by the `/w` campaign screens (master session 4), as FBG‑170 did for billing.
- **Completed:** FBG‑171 (see IMPLEMENTATION_LOG). Schema corrected for the campaign actions (no response shape changed); frontend snapshot regenerated (frontend session 72).
- **Tests:** new tests 10/10 pass (5 fail on the old code); campaign suites 75/75; full suite **3334 passed, 1 skipped, 0 failed** (484 subtests, 992 s); `spectacular --validate --fail-on-warn` clean. No migration. **Not committed.**

### Handoff → session 59
1. `git status`: session 58 is uncommitted on top of `bca94e7` ("session 106" = session 57). **Do not commit** unless the owner asks. New: `tests/test_fbg171_campaigns_workspace.py`.
2. Dev: only the Future gaps (003, 019, 029, 031–033) are left. `payment-settings/` is still legacy‑role scoped; check the API‑key, integration and compliance endpoints the same way before frontend FE‑ORG‑P3.

## 2026-12-11 — Session 59: FBG‑172, FBG‑173, KI‑148 (ADR‑103; master FE‑ORG‑P3)
- **Objective:** make the payment‑settings, API‑key and integration endpoints usable by the `/w` settings screens (master session 5), and check the org compliance endpoints, as FBG‑170/171 did for billing and campaigns.
- **Completed:** FBG‑172 (payment settings, API keys by membership; coded refusals; gateway values validated), FBG‑173 (integration action schema; `test/` stops echoing exceptions; coded `resolve/` refusal), KI‑148 (found: an org admin by membership could erase any platform user; now only the organization's own customers). Compliance lists were already organization‑scoped (FBG‑082). Found and recorded: KI‑149 (adapters hide request errors).
- **Tests:** new `test_fbg172_org_settings_scope` 18/18 (11 fail on the old code); related suites 94 + 106 green; full suite **3352 passed, 1 skipped, 0 failed** (484 subtests, 934 s); `spectacular --validate --fail-on-warn`, `manage.py check`, `makemigrations --check` clean. No migration. **Not committed.**

### Handoff → session 60
1. `git status`: session 59 is uncommitted on top of `6652817` ("session 107" = session 58). **Do not commit** unless the owner asks. New: `apps/inventory/openapi.py`, `tests/test_fbg172_org_settings_scope.py`.
2. Dev: only the Future gaps (003, 019, 029, 031–033) are left. Next master task is frontend FE‑LEG‑002, then UG‑022 (notifications per organization — needs a backend organization filter on `notifications/`).

## 2026-12-11 — Session 60: UG‑022 / FBG‑174, KI‑150, KI‑151 (ADR‑104; master session 6)
- **Objective:** the organization filter on notifications (frontend session 74).
- **Completed:** FBG‑174; KI‑150 (failed‑payment webhook always 500) and KI‑151 (Property Analysis reports always failed), both found this session by tracing callers and a static scan of imports. KI‑152 (frozen voice) recorded.
- **Tests:** new `test_fbg_session60` 13/13 (9 fail on the old code); full suite **3365 passed, 1 skipped, 0 failed** (484 subtests, 963 s); `spectacular --validate --fail-on-warn`, `manage.py check`, `makemigrations --check` clean. No migration. **Not committed.**

### Handoff → session 61
1. `git status`: session 60 is uncommitted on top of `7914eb9` ("session 108" = session 59). **Do not commit** unless the owner asks. New: `tests/test_fbg_session60.py`.
2. Owner: GO_LIVE §93. Dev: only the Future gaps (003, 019, 029, 031–033) are left; KI‑149 waits for partner keys.

## 2026-12-12 — Session 61: KI‑153 (e2e journey on an organization number; master session 7)
- **Objective:** support frontend KI‑FE‑096 (master task FE‑WS‑096) with a live check on the local stack.
- **Starting state:** `development` @ `087a76a` ("session 109" = session 60), clean.
- **Completed:** live protocol check of the socket cookie rules (9/9; TESTING_STATUS session 61). KI‑153 found and fixed: the e2e journey's WhatsApp leg now uses the seeded organization's own number.
- **Files:** `scripts/dev/e2e.sh`, `scripts/e2e/seed.py`, `scripts/e2e/consumer_journey.py` (docstring). No application code, API, schema or migration changed.
- **Tests:** journey 94 checks passed. **Not committed.** Containers removed after the run.

### Handoff → session 62
1. `git status`: session 61 (three script files) uncommitted on top of `087a76a`. **Do not commit** unless the owner asks.
2. No backend task is free of owner inputs: Future gaps (003, 019, 029, 031–033); KI‑149 waits for partner keys; SEC‑ADM‑001 waits for platform roles.

## 2026-12-12 — Session 62: FBG‑175 agent applications on the Team page; KI‑154 (ADR‑105; master session 8)
- **Objective:** the owner's decision for KI‑FE‑085: agent applications on the `/w` Team page.
- **Completed:** FBG‑175 — `organizations/me/applications/` + approve/reject by membership, coded refusals, one approval/rejection path with the console (`apps/agents/applications.py`). KI‑154 found and fixed: applicants had an active membership before approval and were listed as members; rejection never closed it.
- **Problem found by the suite:** `pending` is the model default and seeded/older working agents carry it; the first version hid them. Applicant now = pending with a locked account.
- **Tests:** TESTING_STATUS session 62. No migration. **Not committed.**

### Handoff → session 63
1. `git status`: sessions 61 and 62 uncommitted on `087a76a`. **Do not commit** unless the owner asks. New: `apps/agents/applications.py`, `tests/test_fbg175_agent_applications.py`.
2. No backend task is free of owner inputs: Future gaps; KI‑149 (partner keys); SEC‑ADM‑001 (platform roles).

## 2026-12-12 — Session 63: KI‑149 portal adapters report errors (ADR‑106, FBG‑176; master session 9)
- **Starting state:** clean; the owner had committed sessions 61–62 (`301e141` "session 110").
- **Objective:** the only open defect with a known fix that needs no owner input. KI‑149 had been parked as "needs partner keys": the fix can be built and tested against faked responses; only the live check needs keys.
- **Completed:** adapters raise `PortalError`; `test/` reports a coded error; a sync with a bad key ends `error`. **Found and fixed while there:** the API key (in the URL for Zameen and Rightmove) reached logs and, after the last retry, `error_detail`.
- **Tests:** TESTING_STATUS session 63. No migration. **Not committed.**

### Handoff → session 64
1. `git status`: session 63 uncommitted on `301e141`. **Do not commit** unless the owner asks. New: `tests/test_ki149_portal_errors.py`.
2. When partner keys arrive (INT‑PRV‑001): test each portal live and check its real status codes and body keys against ADR‑106.
3. No other backend task is free of owner inputs: Future gaps; SEC‑ADM‑001 (platform roles); KI‑152 (frozen voice, fix before unfreezing).

## 2026-12-12 — Session 64: SEC‑ADM‑001; Cloudinary backups (ADR‑107, ADR‑108; master session 10)
- **Owner answers (2026‑12‑12):** both apps in Docker, deployed by the owner; a migration gives role‑less admins `super_admin`, then the fallback goes; no provider credentials yet; off‑host backups to Cloudinary.
- **Completed:** SEC‑ADM‑001 / KI‑144 (migration, fallback removed in all three places); Cloudinary upload script for KI‑127.
- **Found by the suite:** 68 tests made role‑less admins and leaned on the fallback; fixed by the factory default (matches the data after the migration) and four hand‑made admins.
- **Tests:** TESTING_STATUS session 64. **Not committed.**

### Handoff → session 65
1. `git status`: sessions 63–64 uncommitted on `301e141`. **Do not commit** unless the owner asks.
2. KI‑127 closes when a production record says `uploaded` (owner: Cloudinary backups key; check the plan's raw file size limit against the dump).
3. No other backend task is free of owner inputs.

## 2026-12-12 — Session 65: re‑delivered WhatsApp messages answered once (ADR‑109, KI‑019 residual); KI‑155 (master session 11)
- **Starting state:** clean; the owner had committed sessions 63–64 (`3420327` "session 111").
- **Objective:** the one reliability item free of owner inputs (UG‑018): with `acks_late`, a worker that died after replying caused the reply to be sent again on re‑delivery.
- **Completed:** answered marker per inbound message id (ADR‑109). **Found and fixed:** KI‑155 (backlog gauge read nothing on a freshly booted host; made a `test_slo` test flaky).
- **Tests:** TESTING_STATUS session 65. No API, schema or migration change. **Not committed.**

### Handoff → session 66
1. `git status`: session 65 uncommitted on `3420327`. **Do not commit** unless the owner asks. New: `tests/test_ki019_redelivery_guard.py`.
2. On staging: QA‑REL‑001 chaos re‑run — kill a worker mid‑reply and check one reply per message (`result="duplicate"` metric counts the skips).
3. No other backend task is free of owner inputs.


## 2026-12-12 — Session 66: release plan inputs (master session 12, PROD‑REL‑001)
- **Starting state:** clean; the owner had committed session 65 (`67a7f5c` "session 112").
- **Objective:** support the workspace release plan (PROD‑REL‑001), drafted now that hosting is decided (Docker, owner deploys).
- **Completed:** read `deploy.md`, `backups.md`, `deploy.yml`, `ci.yml`, compose files and the commands the plan cites (`check_release --market`, `seed_staging`, `backfill_contact_messages --check`, `reconcile_memberships --fail-on-drift`) to confirm the plan matches the code. GO_LIVE §5 (AWS/ECS secrets) marked superseded by §54: the only factual drift found.
- **Owner answers on the plan (MAD‑015):** staging = pre‑production; all five markets at launch; fresh production database; meanwhile low‑priority fixes free of inputs.
- **Then completed:** KI‑152 resolved (voice context reads the one message log, own organization only); KI‑056 partly resolved (the only bulk listing status write, account erasure, now writes transitions).
- **Tests:** TESTING_STATUS session 66 — full suite **3424 passed, 1 skipped, 0 failed**. No API, schema or migration change. **Not committed.**

### Handoff → session 67
1. `git status`: session 66 uncommitted on `67a7f5c` (`apps/voice/ai_processor.py`, `apps/compliance/erasure.py`, tests, docs). **Do not commit** unless the owner asks.
2. No backend task is free of owner inputs; the release plan lists them (workspace `docs/production/PRODUCTION_RELEASE_PLAN.md`, "Owner inputs").


## 2026-12-12 — Session 67: KI‑156, KI‑079 (master session 13)
- **Starting state:** clean; the owner had committed session 66 (`fdf484e` "session 113").
- **Objective:** low‑priority fixes free of owner inputs (MAD‑015).
- **Completed:** KI‑156 (found while picking up KI‑123's missing alert: the metric itself always read "broken" in production; ADR‑110); the late `WhatsAppTokenInvalid` alert; KI‑079.
- **Tests:** TESTING_STATUS session 67. Full suite: **3429 passed, 1 skipped, 0 failed** (518 subtests, 894 s). No API, schema or migration change. **Not committed.**

### Handoff → session 68
1. `git status`: session 67 uncommitted on `fdf484e` (`apps/core/{metrics,tasks}.py`, `apps/preferences/alerts.py`, `ops/`, tests, docs). **Do not commit** unless the owner asks.
2. Remaining low items free of inputs: KI‑123 contract phase (old audit readers → `audit-events/`; needs the frontend too), KI‑126 rest (other copies on the listing page; needs the frontend card). KI‑110's uncounted webhook failures (Safepay, bSecure, Stripe).

## 2026-12-12 — Session 68: KI‑110, KI‑157 (master session 13 continued)
- **Starting state:** session 67 uncommitted on `fdf484e`.
- **Completed:** KI‑110's webhook part; KI‑157 (High, found while reading the billing webhooks).
- **Tests:** TESTING_STATUS session 68. Full suite: **3436 passed, 1 skipped, 0 failed** (529 subtests, 876 s). No API, schema or migration change. **Not committed.**

### Handoff → session 69
1. `git status`: sessions 67–68 uncommitted on `fdf484e`; new files `apps/core/webhooks.py`, `tests/test_ki157_payment_webhooks.py`. **Do not commit** unless the owner asks.
2. Remaining low items free of inputs: KI‑126 rest (other copies on the listing page) and KI‑123 contract phase (old audit readers); both need the frontend too.

## 2026-12-14 — Session 69: KI‑126, KI‑158 (master session 14)
- **Starting state:** clean; the owner had committed sessions 67–68 (`2144a87` "session 114").
- **Completed:** KI‑126 (other copies on the listing page, with the frontend card); KI‑158 (High, found while reading the audit views for KI‑123).
- **Recorded:** KI‑159 (operational data open to every admin account; owner decision).
- **Tests:** **3449 passed, 1 skipped, 0 failed** (691 subtests, 934 s). **Not committed.**

### Handoff → session 70
1. `git status`: session 69 uncommitted on `2144a87`; new file `tests/test_ki158_platform_role_scope.py`. **Do not commit** unless the owner asks.
2. KI‑159 once the owner names the roles. Otherwise KI‑123: compare what `/admin/audit-log` and the privacy log show with `audit-events/` (the trail has `actor_id`, not the phone), move the readers, then gate the old tables. Dropping tables needs owner approval.

### Session 69, continued — KI‑159
- Owner answered: leads = super, ops, compliance, billing, support; WhatsApp chats, platform enquiries, calls and viewings = super, ops, support; deals and deal payments = super, ops; AI and role‑less admins none. Done (ADR‑113). Recorded KI‑160.
- **Tests:** full run **3463 passed, 2 failed, 1 skipped** (1081 subtests, 994 s); both failures were test fixtures (an admin without a platform role; a missing required field), corrected, and the two files rerun: **25 passed, 0 failed**. The full suite was not run again after that test-only change. **Not committed.**

### Handoff → session 70 (replaces the one above)
1. Session 69 is uncommitted on `2144a87`; new files `tests/test_ki158_platform_role_scope.py`, `tests/test_ki159_admin_data_roles.py`.
2. Run the full suite once first. Then KI‑160 (small), then KI‑123: compare what `/admin/audit-log` and the privacy log show with `audit-events/`, move the readers, then gate the old tables (dropping them needs the owner).

## 2026-12-14 — Session 70: KI‑160, KI‑161, KI‑162, KI‑123 part (master session 15)
- **Starting state:** clean; the owner had committed session 69 (`25b6922` "session 115").
- **Completed:** KI‑160; KI‑161 (High, found while closing it); KI‑162 (found while comparing the audit logs); the admin log half of KI‑123, with the frontend.
- **Recorded:** KI‑163 (security events keep an erased person's address; owner or legal).
- **Tests:** **3483 passed, 1 skipped, 0 failed** (1165 subtests, 1348 s). **Not committed.**

### Handoff → session 71
1. `git status`: session 70 uncommitted on `25b6922`; new files `apps/core/outbound.py`, `tests/test_ki160_system_admin_views.py`, `tests/test_ki161_outbound_addresses.py`. **Do not commit** unless the owner asks.
2. KI‑123, rest: compare `compliance/privacy-audit/` (`apps/compliance/views.py` `PrivacyAuditLogView`) and `security/events/` with `audit-events/`, and move what can move without changing who reads it.

## 2026-12-14 — Session 71: KI‑123, KI‑163, KI‑164, KI‑165 (master session 16)
- **Starting state:** session 70 uncommitted on `25b6922`; its code read and found to match the trackers.
- **Completed:** the privacy log half of KI‑123; KI‑164 and KI‑165 (both found while moving it). Then the owner decided KI‑163 (redact), so security events moved too: KI‑123 and KI‑163 are done.
- **Tests:** **3497 passed, 1 skipped, 0 failed** (1165 subtests, 1167 s). **Not committed.**

### Handoff → session 72
1. `git status`: sessions 70 and 71 uncommitted on `25b6922`; new files also `tests/test_ki123_privacy_log_on_trail.py`, `tests/test_ki163_security_events_on_trail.py`. **Do not commit** unless the owner asks.
2. No approved task is free of owner inputs. With a server: QA‑REL‑001. With credentials: INT‑PRV‑001. After the first production release: PROD‑MIG‑001, and ask the owner about dropping the three old log tables (writers would then call `audit.record` directly).

## 2026-12-19 — Organization AI providers (AI‑PRV, ADR‑115)
- **Objective:** every organization chooses its own AI provider; the owner's request, with three owner decisions (ADR‑115).
- **Completed:** assessment, adapters, resolver, API, every AI call site, settings page (frontend), tests, docs. Task list: DEVELOPMENT_TASKS → "AI‑PRV".
- **Tests:** Full suite on the final code: **3778 passed, 1 skipped, 0 failed** (1215 subtests, 1025 s). Bandit clean; migration `ai 0015` rehearsed forward, back and forward. **Not committed.**

### Handoff
1. `git status` in both repos: all of this is uncommitted. Deploy the backend first (migration `ai 0015`), then the web app.
2. Open: AI‑PRV‑9, a check with real keys of each provider (owner).
