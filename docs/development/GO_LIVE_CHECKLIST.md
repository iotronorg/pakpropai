# Deploy / Go‑Live Checklist for the M0 changes

Run this in order for **each** environment (staging first).

## 1. Before deploying
- [ ] **Back up the database.** The release contains data migrations: `is_sandbox` backfills, and in‑place encryption of secrets and national IDs.
- [ ] Generate a Fernet key:
  `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- [ ] Store it in the secret manager as `FIELD_ENCRYPTION_KEYS`, **and back it up**. Losing the key makes the encrypted columns unrecoverable.
- [ ] Optional: set `FIELD_HASH_KEY`. If you set it, never change it: it keys the webhook verify‑token lookup index.
- [ ] Add both to the web, worker and beat services. The web image runs `migrate` on start, and migration fails closed without the key (`core.E002`).

## 2. Deploy and migrate
- [ ] Run the migrations. The new ones are:
  - `properties 0020`, `leads 0019`, `whatsapp 0011`: sandbox backfill.
  - `sysconfig 0002`, `whatsapp 0012`, `organizations 0023`, `voice 0002`, `users 0012`, `agents 0013`, `verification 0008`: encryption.
- [ ] Recovery path: reversing a migration decrypts back to plaintext. It needs the same key, e.g. `python manage.py migrate users 0011`.

## 3. Verify the safe defaults
An existing row in `system_config` overrides the code defaults. Check each environment:

```sql
SELECT key, value FROM system_config
WHERE key IN ('scraper_search_enabled','feature_deal_lock','feature_voice_calls',
              'feature_syndication','semantic_cache_enabled');
```
- Values are encrypted now, so read them via the admin/API or `SystemConfigService.get()`, not raw SQL.
- Expected: all `false`, or no row at all.
- Since T‑6040 (§72) `manage.py check_release` checks these, and the deploy runs it before switching.

## 4. Smoke checks
- [ ] Re‑verify the WhatsApp webhook from the Meta dashboard: the per‑org verify token now uses a lookup index.
- [ ] Consumer search no longer shows demo/platform listings or other orgs' sandbox listings.
- [ ] Listing a property, the agent hand‑off and audit generation via WhatsApp each ask for **YES** first.
- [ ] Audit summaries/PDFs show the "Not a valuation" notice.
- [ ] `/health/` returns 200 with the deployed `version`. The deploy script (`scripts/deploy/remote_deploy.sh`) waits for it and rolls back otherwise.

## 5. CI secrets used by the deploy jobs
> **Superseded by §54** (session 30, ADR‑053): deploys go over SSH to Docker servers; the AWS/ECS secrets below are no longer read. Use the secrets listed in `docs/runbooks/deploy.md`. Kept for history.

`AWS_GITHUB_ACTIONS_ROLE_ARN`, `AWS_REGION`, `ECR_API_REPO`, `ECR_WORKER_REPO`, `ECS_CLUSTER_NAME`, `ECS_PRIVATE_SUBNET_IDS`, `ECS_TASKS_SG_ID`, `BASE_URL`, `FRONTEND_URL`, `STAGING_URL`, `STAGING_DEPLOY_HOOK`, `STAGING_WA_VERIFY_TOKEN`.
- `ECR_FRONTEND_REPO` and `NEXT_PUBLIC_API_URL` are no longer used here: the frontend builds in its own repo.

## 6. Session‑4 changes (M1: OTP hashing, inbound resilience)
- [ ] Migration `users 0013_otp_code_hash` hashes outstanding OTPs and drops the plaintext column. It needs the same key as the encryption migrations. Reversing it invalidates outstanding OTPs; users just request a new one.
- [ ] Changing `FIELD_HASH_KEY` also invalidates OTPs issued in the previous 5 minutes.
- [ ] Workers: the inbound task now uses `acks_late`. Keep the Redis broker `visibility_timeout` above the longest retry countdown (default 1 h is fine).
- [ ] After any DB outage, check `python manage.py replay_whatsapp_dead_letters --count` and replay once the DB is healthy. Alert on the log line `WA inbound message dead-lettered`, and on `message LOST` (Redis was down too).

## 7. Session‑5 changes (M1: membership consolidation, ADR‑013)
- [ ] **Before** migrating, record the drift for the release notes: `python manage.py reconcile_memberships --show 100`. Expect non‑zero `missing_agent` (agents registered or added to a team since migration 0010) and possibly `orphan_agent` (agents removed from a team who **kept org access** — KI‑010).
- [ ] Migration `organizations 0024_backfill_missing_memberships` creates the missing owner/agent memberships (create‑only; reverse is a no‑op).
- [ ] After migrating, run `python manage.py reconcile_memberships` again: `missing_owner`/`missing_agent` should be 0.
- [ ] **Decide each `orphan_agent` and `extra_owner` row by hand.** These are never auto‑revoked: an orphan can be a legitimate invite to a second org, or an ex‑agent who must lose access. Revoke via `DELETE /api/v1/organizations/me/members/<id>/` or the admin.
- [ ] Optional: schedule `reconcile_memberships --fail-on-drift` as a daily job and alert on a non‑zero exit.
- [ ] JSON clients can now self‑register agents and invite members by phone. `PIIMaskingMiddleware` exemptions were added for `/api/v1/agents/register/` and `/api/v1/organizations/me/members/` (KI‑032).

## 8. Session‑5 changes (M1: transactional outbox, ADR‑014; KI‑033)
- [ ] Migration `core 0002_outbox_message` creates `outbox_messages` (schema only).
- [ ] **Beat** must be running: `relay-outbox` (30 s) and `purge-outbox` (daily) come from `CELERY_BEAT_SCHEDULE`, which `django_celery_beat` syncs on start. Check that both show in the admin's periodic tasks.
- [ ] Keep `OUTBOX_CELERY_QUEUE=default` (the default) unless **every** environment has a worker consuming `outbound`. The prod compose `worker` now consumes `default,outbound`; ECS task definitions outside this repo must be checked before switching.
- [ ] **Behaviour change:** WhatsApp OTPs, notifications, hot‑lead alerts, verification/listing alerts and deal notices will now actually be **sent** (KI‑033: they all failed silently before). Confirm the WhatsApp templates and credentials, and warn support about the sudden increase in outbound messages.
- [ ] Purge or restrict historical logs containing `[OTP FALLBACK]`: they hold plaintext OTP codes.
- [ ] Monitor: `outbox_messages` rows with `status='pending'` and `available_at` older than 5 min (relay not running), and `status='failed'` growth. Log lines: `outbox.dead`, `outbox.failed_permanent`.

## 9. Session‑6 changes (M1: search indexes, ADR‑015)
- [ ] Migration `properties 0021_pg_trgm_extension` runs `CREATE EXTENSION IF NOT EXISTS pg_trgm`. pg_trgm is a trusted extension (Postgres ≥ 13), so the DB owner can create it; on a locked‑down managed DB, have an admin run it first. The reverse keeps the extension.
- [ ] Migration `properties 0022_search_indexes` is **non‑atomic** and builds 4 indexes with `CREATE INDEX CONCURRENTLY`. Writes are not blocked, but the build takes time and I/O on a large `properties` table. Run it off‑peak. It cannot run inside a wrapping transaction (e.g. a pgbouncer *transaction*‑pooling connection used for migrations); use a direct connection.
- [ ] If the build is interrupted, Postgres leaves an `INVALID` index. Check with `SELECT c.relname FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid WHERE NOT i.indisvalid;`, then `DROP INDEX CONCURRENTLY <name>;` and re‑run `migrate`.
- [ ] **Behaviour change:** `GET /api/v1/properties/?search=` now matches every word as a prefix (`apart` finds "apartments") with the `simple` dictionary (no English stemming or stop‑word removal). A full reference number (`RT-LHR-2026-000000001`) is an exact match. Input with no letters or digits returns an empty list.
- [ ] New Python dependency `drf-spectacular==0.29.0`: rebuild web/worker images. `GET /api/v1/schema/` serves the OpenAPI 3.1 schema to staff/platform admins; set `OPENAPI_SCHEMA_PUBLIC=True` only where publishing the endpoint map is acceptable (e.g. staging). CI uploads `openapi.yaml` as the `openapi-schema` artefact (ADR‑016).
- [ ] Every response now carries `X-Request-ID` (an inbound id from the load balancer is kept when it is 8–64 chars of `[A-Za-z0-9._-]`). JSON log lines gain a `request_id` field; update log‑pipeline parsers or dashboards if they use a fixed field list. `/api/` JSON errors gain `error_info` and `request_id` (existing keys unchanged), and unrouted `/api/` URLs and 500s now return JSON instead of HTML (ADR‑017). Tell the frontend team.
- [ ] **Stricter query params (T‑1090c):** malformed or negative `limit`/`offset`/`top_n`/`hours` now return 400 with a field error. Before, they gave a 500 or a silent default. Unknown `type`/`legal_status` on `/api/v1/properties/` return 400 (before: an empty list); `min_price > max_price` and `min_score > 100` return 400; `?ref_no=` matches only a full reference number. The notifications and fraud‑alerts 400 bodies changed from `{"detail": "limit … must be integers."}` to the standard `{"limit": "Must be a whole number.", "error_info": …}`. Tell the frontend team.
- [ ] Migration `core 0003_idempotency_record` creates `idempotency_records` (schema only). Beat must run `purge-idempotency-records` (hourly). Optional `IDEMPOTENCY_TTL_HOURS` (default 24). Clients may now send `Idempotency-Key` on lead/appointment create, checkout, SEPA and deal‑lock initiate; a replay carries `Idempotent-Replayed: true` (ADR‑018). Tell the frontend team that retries of these POSTs should reuse the key.

## 10. Session‑7 changes (M1: Market entity, ADR‑019)
- [ ] Migrations:
  - `markets 0001/0002` create and seed `markets` (PK active; AE/GB/US beta; CA inactive). Existing rows are not overwritten.
  - `properties 0023` and `organizations 0025` add a nullable `market_id` column with two indexes. Index builds take a short write lock on large tables, so run off‑peak.
  - `properties 0024` and `organizations 0026` backfill `market_id` from `UPPER(country)`, in one `UPDATE` per market.
- [ ] After migrating, run `python manage.py market_backfill_report`. Investigate any `unmatched country` lines (typos, or countries without a market). `--apply` re‑fills NULLs after fixing countries; `--max-unmatched-pct 1` can gate a pipeline.
- [ ] `DEFAULT_MARKET` (env, default `PK`) sets the default country, currency and area unit for new records. Leave it as `PK` until a second market launches; an unknown code fails at the first model instantiation.
- [ ] Markets are edited in the admin (no delete; retire with `status`). Cached for 5 min, invalidated on save.
- [ ] `TIME_ZONE` is still `Asia/Karachi`: the UTC switch is T‑1050c and ships separately.
- [ ] **RBAC (ADR‑020):** org‑admin checks now read memberships only.
  - **Before** deploying, run `python manage.py reconcile_memberships --show 100`. Every developer who owns an org needs an active `owner` membership (`missing_owner` must be 0), or that developer loses admin access.
  - A `system_config` row `use_membership_rbac` is now ignored.
  - Members with `org_admin` membership and `user.role=agent` gain org‑admin access (intended).
  - The members API no longer grants `owner`, and only owners grant or remove `org_admin`.
  - Clients may send `X-Organization-ID` to act for another org they belong to. A foreign org gives 403 and a `cross_tenant` security event; alert on those events.
  - `/auth/otp/send/` rejects `purpose` other than `otp_login`/`registration_verify` (KI‑030).

## 11. Session‑8 changes (M1: membership contract, ADR‑021)
- No migrations or new settings.
- **New endpoints:**
  - `PATCH /api/v1/organizations/me/members/{id}/` changes a member's role;
  - `POST /api/v1/organizations/me/ownership/transfer/` (owner) and `POST /api/v1/organizations/{id}/ownership/transfer/` (platform admin) transfer ownership. The target must be an active `org_admin` with a developer account who owns no other org. The previous owner stays as `org_admin`.
- **Behaviour change:** every member invite, reactivation, role change, removal and transfer writes an `audit_logs` row. Expect a few rows per member change.
- **Prefer the transfer endpoint to editing `admin_user` in the Django admin.** The admin edit still works, but it deactivates the previous owner's membership (ADR‑013) and writes no audit row.
- High‑risk deal‑lock audit rows (`detail='high_risk_deal_lock'`) are now actually written (KI‑040).
- **Outbox (T‑1022a):** these now go through `outbox_messages` (kind `whatsapp.text`), so the `relay-outbox` beat job and a worker on `OUTBOX_CELERY_QUEUE` must be running: hot‑lead alerts, verification notices, new‑listing alerts, appointment reminders, stale‑lead reminders and client re‑engagement. `reminder_sent_at`/`follow_up_sent_at` now mean "queued". Failed rows show up as `status='failed'` with `last_error`.
- Property owners no longer get a repeat “Verification Approved/Rejected” message whenever a reviewed verification is saved again (KI‑042).
- **T‑1022b:** escrow expiry notices, the seller deal‑lock code (now only after AML screening, KI‑043), the audit companion text and the scraped‑listing follow‑up also go through the outbox. Campaigns and AI re‑engagement stay direct (rate‑limited).

## 12. Session‑8 change: UTC switch (T‑1050c, ADR‑022)
- `TIME_ZONE` and `CELERY_TIMEZONE` are now UTC. No migration.
- **Restart celery beat after deploy**, so the settings schedule re‑syncs into UTC crontab rows.
- In Django admin → Periodic tasks, check each crontab task:
  - `monthly-report-generation`: minute 5, every hour, day 1, UTC;
  - `run-reengagement-worker`: hours 1,7,13,19 UTC;
  - `sync-aml-sanctions`: Sunday 21:00 UTC.

  Delete stale duplicates only if beat created new rows alongside old PKT ones. Hand‑made tasks keep their stored zone.
- Django admin timestamps now display in UTC.
- Monthly reports are per‑org local months. Pakistan reports appear from about 05:05 PKT on the 1st (was 06:00).

## 13. Session‑8 change: listing schema v2 expand (T‑1070a, ADR‑023)
- **Migrations:**
  - `properties.0025`: additive columns. The NOT NULL ones have DB defaults, so there is no table rewrite and old code keeps inserting during a rolling deploy.
  - `properties.0026`: index built `CONCURRENTLY`, non‑atomic.

  Run `migrate` before or during the rollout.
- Existing listings become `purpose=sale`, `price_type=total`. Agents should correct any rental listings that were stored as sales.
- API additions are backward compatible: new optional fields, plus the list filters `purpose`, `min_bedrooms` and `min_bathrooms`.

## 14. Session‑8 change: size rename (T‑1070b, ADR‑023)
- **Migrations:**
  - `properties.0027`: nullable columns.
  - `properties.0028`: batched backfill, non‑atomic, reverse no‑op.
- **After every pre‑v2 pod has stopped:** run `python manage.py sync_listing_size --dry-run`, then `python manage.py sync_listing_size`. This copies rows that old code wrote only to `area_*`.
- **API:** `size_value`/`size_unit`/`size_m2`/`plot_size_m2` added. `area_marla`/`area_unit`/`area_sqm` still work, are marked deprecated, and are removed only in T‑1070g. Sending conflicting `size_value` and `area_marla` returns 400.
- **Behaviour change:** search size matching and price verdicts now use real size. Kanal and sqft listings may get different `ai_score`/price verdicts on rescoring (they were wrong before, KI‑049).

## 15. Session‑8 change: price history (T‑1070c, ADR‑023)
- **Migrations:**
  - `properties.0029`: new table.
  - `properties.0030`: one baseline row per priced listing, idempotent; reverse deletes only backfill rows.

  The backfill is one `INSERT … SELECT`. On a very large `properties` table, run it in a quiet window.
- **New endpoint:** `GET /api/v1/properties/{id}/price-history/`, read‑only, with the listing's visibility.
- Price changes made by pre‑v2 pods during the rollout are not in the history.

## 16. Session‑9 change: listing taxonomy and amenities (T‑1070d, ADR‑023)
- **Migrations:** all additive and rolling‑safe.
  - `properties.0031`: nullable `category`/`subtype` columns, plus the new `amenities` and `property_amenities` tables.
  - `properties.0032`: batched backfill of `category` from `property_type`. Non‑atomic; reverse is a no‑op.
  - `properties.0033`: seeds 35 amenities. Idempotent, so admin edits survive a re‑run. Reverse removes only seeded keys that no listing uses.
  - `properties.0034`: `CREATE INDEX CONCURRENTLY` on `(category, is_active)`. Non‑atomic; run it on a direct DB connection, not through PgBouncer in transaction mode.
- **After every pre‑v2 pod has stopped:** run `python manage.py sync_listing_taxonomy --dry-run`, then `python manage.py sync_listing_taxonomy`. Rows that old code wrote with a new `property_type` get their category re‑derived and their subtype cleared.
- **API (additive):**
  - `category`, `subtype` and `amenities` (a list of keys) on listing create, update and read;
  - list filters `category`, `subtype` and `amenities=a,b` (all must match);
  - `GET /api/v1/properties/taxonomy/?market=&lang=`.

  `property_type` and `?type=` still work and are marked deprecated. Sending `property_type` and `category` that disagree returns 400.
- **Admin:** amenities are curated under *Properties → Amenities*. Retire one with `is_active=False`; an amenity in use cannot be deleted.

## 17. Session‑9 change: market attribute schema (T‑1070e, ADR‑023)
- **Migrations:**
  - `markets.0003`: adds the `listing_schema` column with `db_default {}`.
  - `markets.0004`: seeds PK/AE/GB schemas, and only fills empty ones.
- **Behaviour change:** when listing `attributes` (or `country`) are written in PK, AE or GB, unknown keys and invalid values now return 400. Before this, any object up to 50 keys/8 KB was accepted. **Check before deploy:** `SELECT market_id, count(*) FROM properties WHERE attributes <> '{}' GROUP BY 1`. Stored values are not rewritten. They are re‑checked only when a client sends `attributes` or changes `country`.
- **Admin:** edit schemas under *Markets*. Malformed schemas are refused by `Market.clean()`. The market cache key prefix changed to `market:v2:`, and the first read after deploy repopulates it.

## 18. Session‑9 change: stored search document (T‑1070f, ADR‑015 addendum)
- **Migrations:**
  - `properties.0035`: nullable `search_tsv` column, plus the trigger function `properties_search_tsv_refresh` and trigger `properties_search_tsv_trg`.
  - `properties.0036`: batched backfill, non‑atomic; each batch takes short row locks.
  - `properties.0037`: `CREATE INDEX CONCURRENTLY prop_search_tsv_gin`. Run it on a direct DB connection.
- **Ordering:** run all three before new pods serve traffic. New code queries the column, so rows not yet backfilled would be missed.
- The legacy `prop_fts_gin` index stays for old pods and is dropped in T‑1070g. Disk: expect roughly the size of the existing FTS index again, plus the column.

## 19. Session‑9 change: org invitations (T‑1032c, KI‑041)
- **Migration:** `organizations.0027` (new `organization_invites` table).
- **API change:** `POST /api/v1/organizations/me/members/` now returns a **pending invite**, and the user joins only after `POST /api/v1/organizations/invites/{id}/accept/`. **Frontend:** show pending invites (`GET /organizations/invites/`) with accept/decline, and an org admin view (`GET/DELETE /organizations/me/invites/`).
- The invitee gets a WhatsApp notice through the outbox (the outbox worker must be running).
- **Optional:** `ORG_INVITE_TTL_DAYS` (default 7).

## 20. Session‑9 change: PII masking allow‑list and market follows country (T‑1033, KI‑050)
- **PII masking:** `/api/v1/agents/register/` and `/api/v1/organizations/me/members/` are no longer exempt as whole paths. Only the listed structured fields pass unmasked (`PRIVACY_MASK_FIELD_ALLOWLIST` in settings), so free text in those bodies (e.g. agent `bio`) is now masked. Agent profile edits (`/agents/me/`, `/agents/{id}/`) and org contact edits now keep real phone/email/ID values; before, they were masked.
- **Listings:** changing a listing's `country` now moves it to that market (`market_id`). No migration is needed. Run `market_backfill_report` if you want to check existing rows.

## 21. Session‑9 change: location hierarchy (T‑1060a, ADR‑024) and branding
- **Migrations:**
  - `locations.0001/0002`: new table plus seed.
  - `properties.0038`: nullable FK plus a precision column with a DB default. The FK check scans the table once, while every value is NULL.
  - `properties.0039`: concurrent index; run it on a direct DB connection.
- **After rollout:** run `python manage.py match_listing_locations` (batched; prints coverage). Then work the review queue in *Admin → Locations* (filter "verified: No"): verify the real places and merge the misspellings. Restart celery beat so it picks up the hourly `link-unmatched-listings` job.
- **Branding:** user‑facing text is now RealTron. The WhatsApp OTP template must be an *Authentication* template with a **Copy code** button, in `en_US`. Meta fixes its body wording (`<code> is your verification code.`), so there is no RealTron text to edit; people see the sender's business display name, so check that it says RealTron. The code sends the OTP in both the body and the button.

## 22. Session‑9 change: listing schema contract, part 1 (T‑1070g‑1)
- **Order matters:** run `migrate` (`properties 0040` trigger, `0041` non‑atomic repair) **before** rolling out the new pods. Pods of the previous release keep working with these migrations applied. New pods without the trigger would fail inserts (NOT NULL `area_unit`/`property_type`).
- `sync_listing_size` and `sync_listing_taxonomy` no longer exist. 0041 performs their final repair, and the trigger prevents new drift. The earlier steps in §11/§13 that call them apply only to releases before this one.
- After the rollout, run `python manage.py check_listing_contract`. It must print `OK`.
- **Next release (T‑1070g‑2):** follow `apps/properties/contract_migrations/README.md`. Re‑run the check; move the staged 0049/0050 into `migrations/`; migrate on a direct DB connection (0050 is CONCURRENTLY). Rollback must use the g‑2 build: `migrate properties 0041`.
- **API:** no breaking change. `area_marla`/`area_unit`/`area_sqm`/`property_type` are still returned and accepted (deprecated aliases). Tell API clients to move to `size_*`/`category`.

## 23. Session‑9 change: geo search and coordinate privacy (T‑1060b)
- **Migrations:**
  - `properties 0042`: two nullable columns plus a trigger; no rewrite.
  - `properties 0043`: non‑atomic batched backfill.
  - `properties 0044`: `CREATE INDEX CONCURRENTLY`; use a direct DB connection.
- **No PostGIS needed.** With `GEO_POSTGIS_ENABLED=false` (the default), radius search is plain SQL using the btree index.
- **When PostGIS exists in a DB:**
  1. Run `python manage.py geo_setup` (creates the extension and the GiST index concurrently; needs a role that may `CREATE EXTENSION`).
  2. Run `geo_setup --check`.
  3. Set `GEO_POSTGIS_ENABLED=true`.
  4. If 0042 is ever rolled back and re‑applied, re‑run `geo_setup`.
- **Privacy:** private‑seller and approximate listings expose only coordinates snapped to ~1 km, and only those are searchable. Exact coordinates are shown to the owner, the listing's organisation and staff.
- **Infra (dev/CI only):** test runner, CI and the dev `docker-compose.yml` now use `postgis/postgis:15-3.4-alpine` (amd64; emulated on Apple Silicon). `docker/docker-compose.prod.yml` is unchanged; switching production to a PostGIS image is your decision.

## 24. Session‑9 change: geocoding (T‑1060c)
- **Migrations:** `locations 0003` (additive) and `geo 0001` (trigger v2, plus a non‑atomic re‑fire; no rows qualify until locations are geocoded).
- **Off by default.** To enable:
  1. Create a Google Cloud key restricted to the Geocoding API (and to the servers' egress IPs).
  2. Set `GOOGLE_MAPS_API_KEY` as a secret, `GEOCODING_ENABLED=true`, and `GEOCODING_DAILY_BUDGET` (default 500 requests/day).
  3. Run `python manage.py geocode_locations --dry-run`, then `geocode_locations --limit 200`.
  4. Review *Admin → Locations*, filtered on geocode status partial/rejected/zero. Enter coordinates by hand where needed; these are kept as `manual`.
  5. Restart celery beat (daily `geocode-locations`).
- **Owner/legal:** confirm Google Maps Platform terms for the 30‑day coordinate cache (handled by re‑geocoding) and for display on non‑Google maps (a frontend constraint).

## 25. Session‑9 change: listing lifecycle (T‑1080, ADR‑025)
- **Migrations:**
  - `properties 0045`: additive, with the trigger and a CHECK constraint added NOT VALID.
  - `0046`: non‑atomic batched backfill (inactive → archived; `published_at` = `created_at` for active listings), then `VALIDATE CONSTRAINT`.
  - `0047`: `CREATE INDEX CONCURRENTLY`; use a direct, non‑pooled DB connection.
- **Migrate before rollout.** Old pods keep working, because the trigger maps their `is_active` writes.
- **Behaviour change:** owners and listing agents see their own drafts and archived listings through detail, `?status=` and `mine/`. Public lists are unchanged.
- **Optional, per market** (*Admin → Markets → settings*):
  - `"listing_review_required": true` sends new listings to `pending_review`; approve them with the admin action.
  - `"listing_ttl_days": 90` makes listings published after that point expire, with a reminder 7 days before.
  - Restart celery beat (hourly `expire-listings`).
- **Staged T‑1070g‑2** is now `contract_migrations/0049`/`0050` (renumbered again in T‑1110), depending on the latest real migration.

## 26. Session‑9 change: MFA (T‑1011, ADR‑026)
- **Migration:** `users 0014`, additive (`users.mfa_enabled`, `user_mfa_devices`, `user_mfa_recovery_codes`).
- **Frontend contract:** a login response may now be `{mfa_required, mfa_token}` (show a code prompt, then `POST /auth/mfa/verify/`) or, when enforced, `{mfa_enrollment_required, mfa_token}` (setup → QR → confirm, then show the recovery codes once). The header `X‑MFA‑Enrollment‑Required: true` means "prompt to enrol".
- **Rollout:**
  1. Deploy with `MFA_ENFORCE=false`.
  2. All platform admins and org owners/admins enrol (*Admin → Users*, filter on `mfa_enabled`).
  3. Set `MFA_ENFORCE=true`.
  Staff who haven't enrolled by then cannot log in to the Django admin until they enrol in the app.
- **Support:** lost device → recovery code; no codes left → *Admin → Users → Reset MFA* (audited), after verifying the person's identity out of band.
- `MFA_ISSUER` (default `RealTron`) is the name shown in authenticator apps.

## 27. Session‑9 change: image upload hardening (T‑1110, ADR‑027)
- **Migrations:** `properties 0048` and `agents 0014`, both additive or `upload_to` only.
- **API:**
  - Upload responses now include `thumbnail_url`, `alt_text`, `width`, `height`.
  - New `PATCH /properties/{id}/images/{image_id}/` (caption, alt text) and `POST /properties/{id}/images/reorder/`.
  - The per‑listing limit is 20 (was 10); input files may be up to 10 MB (was 5) and are stored downscaled.
  - A request with one bad file now rejects all files, with errors keyed `images[i]`.
- **After deploy:** run `python manage.py sanitize_images --dry-run`, then `sanitize_images --limit 500 --include-profiles` (repeat until 0 remain). Until then, older listing photos may still contain GPS metadata.
- **Reverse proxy:** make sure the request body limit (e.g. nginx `client_max_body_size`) allows a multi‑image upload (20 × 10 MB) or a lower, deliberate cap.

## 28. Session‑9 change: LLM router and prompt registry (T‑1120, ADR‑028)
- **Migration:** `ai 0003` adds four columns to `ai_aiinteraction`, with DB defaults and no backfill.
- **Behaviour:** unchanged by default (`AI_PROVIDER_ORDER` = `AI_BACKEND`).
  - Prompts no longer use Pakistan‑specific wording for non‑PK markets; for PK organisations they say "Pakistan" through the market name.
  - The lead summary no longer sends the lead's phone number to the model.
- **Optional failover:**
  - Set `AI_PROVIDER_ORDER=gemini,openai` (or `…,local`).
  - For `openai`, also set `AI_OPENAI_BASE_URL`, `AI_OPENAI_API_KEY` (in the secret store) and `AI_OPENAI_MODEL`.
  - **This is a paid provider: the owner must decide before it is enabled.** Check its data‑processing terms, because prompts contain lead conversations.
- **Tuning:** `AI_TIMEOUT_S` (30), `AI_BREAKER_FAILURES` (5), `AI_BREAKER_SECONDS` (120).
- **Dashboards:** group `AIInteraction` by `prompt_name, prompt_version` to compare prompt versions, and by `provider` to watch failover.

## 29. Session‑9 change: membership phase C, release 1 (T‑1032b‑1, ADR‑013 addendum)
- **Migrations:**
  - `organizations 0028` (help text only).
  - `agents 0015`: adds the nullable `agent_org_memberships.membership_id` FK with a one‑UPDATE backfill (admin‑written, small table), removes `AgentOrganizationMembership` from the state, and drops that legacy table's two FK constraints. No table or row is dropped.
- **Behaviour:**
  - The org API's `admin_user`, `admin_phone` and `admin_name` now show the owner membership.
  - A developer's `GET /organizations/` lists every org they own.
  - `/organizations/me/` uses the active org (`X-Organization-ID`) when the caller owns it, else their first owned org.
  - Ownership can be transferred to a user who already owns another org.
  - A freelancer removed from an org stops receiving its leads even if their collaboration terms are still `active`.
- **After deploy:** run `python manage.py reconcile_memberships`, then `--apply`, and resolve the report‑only categories. This is needed before T‑1032b‑2 (see `apps/organizations/contract_migrations/README.md`).
- **Next release (T‑1032b‑2):** move the staged files and make the listed code removals in the same change. Rehearse the rollback (`migrate organizations 0028`, `migrate agents 0015`) on staging.

## 30. Session‑9 change: lead/session sandbox flag (T‑1040, ADR‑002 addendum)
- **Migrations:** `leads 0021` and `whatsapp 0013` are data‑only backfills (batched by 5 000, non‑atomic, safe to re‑run). They only flip `is_sandbox` to `False`.
- **Behaviour:** leads and sessions with no organization are now `is_sandbox=False`, and moving a lead or session into an org re‑derives the flag. No query filters leads or sessions on this flag today, so nothing becomes newly visible.

## 31. Session‑9 change: explicit tool loop (T‑2010, ADR‑029)
- **No migration.**
- **Behaviour:**
  - The model no longer runs tools inside the Gemini SDK; the app does, for at most 5 model calls per turn (`AI_MAX_TOOL_STEPS`).
  - Agent‑contact and audit replies are verbatim tool output on every provider.
  - Token usage now includes every round of a multi‑tool turn, so budgets fill faster than before: this is the true cost.
- **Watch after deploy:** `AIInteraction.output_data.tool_calls` (statuses `rejected` or `error`) and the `ai.tool` log lines. A rise in `rejected` / `invalid_args` points to a schema or prompt problem.

## 32. Session‑10 change: durable confirmations (T‑2012, ADR‑030)
- **Migration:** `ai 0004` (new table). `FIELD_ENCRYPTION_KEYS` must be set.
- **Behaviour:** agent hand‑off and literal audit requests now ask for YES; a bare YES counts only right after the summary. Proposals pending in the old cache are dropped at deploy.
- **Settings:** `AI_PENDING_ACTION_TTL_MIN` (30), `AI_PENDING_ACTION_RETENTION_DAYS` (90). Restart celery beat (`purge-pending-actions`).
- **API:** `GET /api/v1/pending-actions/`, `POST …/{id}/confirm/`, `POST …/{id}/decline/`.

## 33. Session‑10 change: AI traces and cost (T‑2011, ADR‑031)
- **Migration:** `ai 0005` (new tables).
- **Before relying on costs:** add a `ModelPrice` row in the admin for every model in use (`GEMINI_MODEL`, `AI_OPENAI_MODEL`, the local model at 0), from the provider's current price list.
- **API:** `GET /api/v1/ai/costs/`. In `/ai/token-usage/`, `estimated_usd_cost` and `estimated_savings_usd` can now be null.
- **Budgets:** Gemini thinking tokens now count as output, so budgets may fill faster.
- **Settings:** `AI_TRACE_RETENTION_DAYS` (400). Restart celery beat (`purge-ai-traces`).

## 34. Session‑10 change: grounding checker v2 (T‑2013, ADR‑032)
- **Migration:** `ai 0006` (two columns on `ai_traces`).
- **Behaviour:** a reply with wrong listing facts costs one extra model call; after a second failure the user gets our records only. Own inventory in the prompt no longer includes prices.
- **Watch after deploy:** `AITrace.grounding_result` (`corrected`, `fallback`, `error`) and `grounding_codes`; `ComplianceViolation` type `ungrounded_reply`. A high `fallback` rate points to false positives.
- **AML (KI‑060):** review WhatsApp sessions of buyers blocked earlier; the block may not have applied.

## 35. Session‑11 change: durable conversations (T‑2020, ADR‑033)
- **Migrations:** `conversations 0001`, `ai 0007` (additive). Existing Redis history is not copied: open chats lose their last 24 h of context once.
- **Settings:** `CONVERSATION_RETENTION_DAYS` (365; confirm per market with legal), `AI_DAILY_MESSAGE_LIMIT` (`200/day`). Restart celery beat (`purge-conversations`).
- **Encryption:** message text uses `FIELD_ENCRYPTION_KEYS`; losing the keys loses the chats.
- **Workers (KI‑065):** choose threaded or ASGI workers before exposing web chat; disable proxy buffering for `/api/v1/conversations/*/messages/`.
- **Privacy notice:** chats are now kept in the database; update the notice before launch.

## 36. Session‑12 change: search v2 (T‑2030, ADR‑034)
- **Migration:** `conversations 0002` (one column with a database default).
- **Behaviour:** the assistant uses the new search tools (system prompt v3); portal scraping no longer runs from chat even when enabled. Review replies with a real provider before launch.
- **API:** `POST /api/v1/search/` is public, 30/min per IP or user.
- **Optional:** set `Market.settings["ranking_weights"]` per market.
- **Security (KI‑067):** array JSON bodies no longer crash the security middleware.

## 37. Session‑13 change: public listing API (T‑2031, ADR‑035)
- **No migration.** New public endpoints under `/api/v1/public/listings/`.
- **Setting:** `PUBLIC_LISTINGS_RATE` (`120/min` per IP). A server‑rendered frontend shares one IP: raise it or cache in front.
- **Proxy:** per‑IP limits need the real client IP behind the proxy.
- **Before launch:** run `manage.py sanitize_images` for images from before T‑1110 (KI‑071) and have the field list reviewed for privacy.

## 38. Session‑14 change: enquiries, threads, email (T‑2050, ADR‑036)
- **Migrations:** `enquiries/0001`, `leads/0022` (adds a nullable column and index to `conversation_messages`; plan for a short lock on a large table).
- **Email:** set `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL`; configure SPF/DKIM/DMARC. Without `EMAIL_HOST` no email is sent. Port 587 with TLS is assumed.
- **`FRONTEND_URL` is now a real setting.** Before, code read it but no settings file defined it, so payment return links fell back to localhost. Check it in production.
- **Deploy workers with the web tier:** older workers do not know the `notification.email` outbox kind.
- **Frontend:** show the consent text and send `contact_consent: true`; pages for `/threads/<id>`.
- **Before launch:** audit old CRM messages (KI‑073), decide KI‑074, approve a WhatsApp template (KI‑075), have the consent text reviewed for each market.
- **Prompt:** `agent.system` is version 4; run the eval suite with a live model.

## 39. Session‑15 change: viewings (T‑2060, ADR‑037)
- **Migrations:** `leads/0023` (columns with database defaults, so old workers keep working), `viewings/0001`.
- **Behaviour change:** dashboard bookings that overlap another active appointment of the agent are refused with 409; durations are limited to 5–480 minutes.
- **Agents must enter their hours** (`PUT /api/v1/availability/`), or their listings show no slots.
- **Organization managers** now see visits by the lead's organization, not by the agent's current one.
- **Beat:** the existing 15‑minute `appointment-reminders` job also sends day‑before reminders and feedback requests.
- **Prompt:** `agent.system` is version 5; run the eval suite with a live model.

## 40. Session‑16 change: favourites, saved searches, preferences (T‑2040, ADR‑038)
- **Migrations:** `preferences/0001`, `notifications/0004` (column with a database default), `compliance/0004` (choices only).
- **Beat:** restart it: `saved-search-alerts` (15 min) and `purge-stale-preferences` (daily). Deploy workers before beat.
- **Settings:** `PREFERENCE_RETENTION_DAYS` (180). `FRONTEND_URL` is used in the stop link.
- **Frontend:** `/saved-searches/<id>?stop=<token>` must POST the token to `/api/v1/saved-search-stop/` (no sign‑in); send `alert_consent: true`; show the memory consent text.
- **Before launch:** legal review of the memory and alert consent texts per market; WhatsApp template (KI‑078).
- **Prompt:** `agent.system` is version 6; run the eval suite with a live model.

## 41. Session‑17 change: comparison and FX (T‑2041, ADR‑039)
- **Migration:** `markets/0005` (new table).
- **FX:** choose a source (KI‑081), then import daily: `manage.py import_fx_rates rates.csv --as-of YYYY-MM-DD --source NAME`. `FX_MAX_AGE_DAYS` is 7.
- **Frontend:** show "approximate" with the `fx` date and source next to converted prices.
- **Prompt:** `agent.system` is version 7; run the eval suite with a live model.

## 42. Session‑18 change: moderation, exports, CRM privacy (T‑2014, ADR‑040/041)
- **Migrations:** `moderation/0001`–`0002` (queues listings already waiting), `compliance/0005` (new table).
- **Staffing:** name moderators (super, ops or compliance admins) and agree the deadline (`MODERATION_SLA_HOURS`, 24). Private listings are not public without them.
- **Beat:** restart it: `moderation-overdue`, `purge-data-exports`.
- **Web tier:** `Procfile` now runs threaded gunicorn (2×8, 120 s); size the database connections for 16 web threads and load‑test before launch. The platform's own start command must match.
- **Cloudinary:** delete old `gdpr_exports/` files (KI‑084).
- **Frontend:** moderation screens, report button (`/api/v1/listing-reports/`), appeal form, export download; a lead's `phone` can be null (`contact_withheld`).
- **Prompt:** `agent.system` is version 8; run the eval suite with a live model.

## 43. Session‑19 change: FAQ answers (T‑2016, ADR‑042)
- No migration. `semantic_cache_enabled` stays off until the answers were reviewed with a live model per market; then it may be set to `true`.
- Market knowledge must be current: FAQ answers quote its rates.

## 44. Session-20 change: kill switch and evals (T‑2070, ADR‑043)
- **Migration:** `ai 0008` (new table; additive).
- **Runbook:** name who may stop the assistant (super, AI or ops admin). `POST /api/v1/ai/kill-switches/` or `python manage.py ai_kill_switch stop --market PK --reason "…"`; release with the id. Rehearse it on staging.
- **Before release:** grow and review the golden set, create the GitHub environment `ai-evals` with `EVAL_GEMINI_API_KEY`, run the "AI evals (live model)" workflow, review and commit `apps/ai/evals/baseline.json`, archive the reports.
- **Review:** have Urdu speakers check the paused notices (`apps/ai/kill_switch.py`) and the seed cases.
- **Frontend:** confirming an action returns 409 "This action is paused." during a stop.

## 45. Session-21 change: third-party text (T‑2071, ADR‑044)
- No migration. Nine prompts have new versions; run the live evals (T‑2072) before release.
- **Behaviour:** the assistant no longer reads out phone numbers or links found in a listing's text, including an organization's own. Listings that address the assistant wait for moderation.
- Watch traces for guard reason `indirect_injection` and grounding code `contact` during the beta.

## 46. Session-22 change: thread photos, block, report (T‑2051, ADR‑045)
- Migration `enquiries 0002` (three new tables, no data change).
- Proxy body limit: allow 16 MB on `/api/v1/threads/` (3 photos of 5 MB).
- Moderators: new queue `moderation/threads/`, same deadline (`MODERATION_SLA_HOURS`). Tell users in the privacy notice that reporting a thread lets a moderator read it.
- Decide a retention period for photos and reports (KI‑095).

## 47. Session-23 change: end-to-end journey (ADR‑046)
- **Worker queues (KI‑096):** confirm in the hosting console that the worker start command reads `default,high-resource,outbound` (or that separate workers do).
- Leave `WA_API_URL` unset in production: access tokens are sent to it.
- **Meta version (QA‑BE‑059, 2026‑12‑22):** the default is Graph API v25.0, which expires on 29 July 2028. On staging with the real Meta app: go live with one organization, list templates, send one message and one campaign. Raise the version in `config/settings/base.py` before it expires.
- **Scheduler (QA‑BE‑057):** Celery beat must run; it restarts a setup that stalled after payment.
- **Staging run (MVP 1):** `E2E_SEED_DATABASE=<db> E2E_AGENT_PHONE=<your phone> python scripts/e2e/seed.py`, then `scripts/e2e/consumer_journey.py` with the variables in its header, then `seed.py --remove`. The seeded listings are public while they exist.

## 48. Session-24 change: form masking and provider callbacks (ADR‑047)
- No migration. Text sent as a form is masked like JSON: check any client that posts forms with contact fields outside the allow-list.
- Stripe billing callbacks need `stripe_webhook_secret` in the system configuration; without it they are refused.
- Before enabling Stripe, Jumio or Onfido, wire their settings (KI‑098) and send a test callback from the provider's console.

## 49. Session-25 change: listing visibility (ADR‑048)
- No migration. Expired listings disappear at once. Set a market to `inactive` to hide its listings everywhere.
- `GET /properties/{id}/`: `owner_phone`, `raw_docs` and `ai_analysis` are `null` for consumers. Check the frontend does not need them (contact goes through enquiries).
- Alert on the log `saved_search.backlog`.

## 50. Session-26 change: data protection (ADR‑049)
- **Back up the database and the encryption keys first.** Six migrations encrypt stored values and re-key hashes (the re-keying cannot be undone). Stop the old web and worker processes while they run: old code cannot read the new columns.
- `FIELD_ENCRYPTION_KEYS` is required. Do not change `FIELD_HASH_KEY` on a system that already has data: WhatsApp verify tokens, recovery codes, the blacklist and sanction matching depend on it. If it is unset, it is derived from the first encryption key, so set it (to a fixed value) only on a new system, or before any key rotation with a plan to re-create those hashes.
- Afterwards run `python manage.py scan_plaintext` on production; it prints counts only and must find nothing. If the cache was unreachable, save each blacklist entry once.
- Deploy beat (new hourly `process_data_requests`). Alert on `data_request.overdue`.
- Confirm `DATA_REQUEST_SLA_DAYS` (30).

## 51. Session-27 change: SLO metrics, alerts and dashboards (ADR‑050)
- Migrations `notifications 0005` (column with a database default; additive) and `0006` (`CREATE INDEX CONCURRENTLY`, `atomic = False`: run it on a direct database connection, not through PgBouncer in transaction mode).
- **Workers serve metrics.** The worker image now sets `PROMETHEUS_MULTIPROC_DIR=/tmp/prometheus-multiproc` and `WORKER_METRICS_PORT=9808`. Prometheus must scrape every worker container on port 9808 (job `realtron_worker`) as well as `web:8000/metrics/` (job `realtron_api`). On ECS, add the port to the task definitions and a scrape target per task (service discovery or a managed Prometheus). Until this is done `WorkerMetricsAbsent` fires, and the AI reply, webhook and notification SLOs read nothing.
- **Several web processes** (gunicorn in the `Procfile`) need `PROMETHEUS_MULTIPROC_DIR` too; the `Procfile` sets one and empties it at start. Daphne (`entrypoint.web.sh`) is a single process and needs none.
- `PROMETHEUS_ALLOWED_IPS` now accepts CIDR ranges (`10.0.0.0/8`), as its comment always said.
- Load `ops/prometheus-alerts.yaml` (55 rules) and keep **at least 35 days** of Prometheus data: the SLO dashboard's 30-day figures need it.
- **Choose where alerts go** (KI‑108): `ops/alertmanager.yml` has no receiver yet, so alerts are only visible in Alertmanager and Grafana.
- Import `ops/grafana/dashboards/realtron-slo.json` and `realtron-overview.json`, or mount `ops/grafana/provisioning` as `docker-compose.yml` does. The dashboards use the data-source uid `prometheus`.
- Weekly, or before a release: `python manage.py notification_delivery_report --hours 168 --fail-under-objective` (MVP criterion 4; outbox rows are kept 7 days).

## 52. Session-28 change: monitoring stack, email alerts, export, file deletion (ADR‑051)
- **Monitoring stack:** copy `.env.monitoring.example` to `.env.monitoring` and fill it; create `ops/secrets/metrics_token` (a random value of at least 16 characters, the same as the app's `PROMETHEUS_METRICS_TOKEN`) and `ops/secrets/smtp_password`. Same host as the app: `docker compose --env-file .env --env-file .env.monitoring -f docker/docker-compose.prod.yml -f docker/docker-compose.monitoring.yml up -d`. Another host: list private `host:port` targets in `ops/targets.prod/*.yml` (add `labels: {__scheme__: https}` for HTTPS) and run the monitoring file alone. Publish Grafana only, behind HTTPS (`GRAFANA_COOKIE_SECURE=true`).
- **Worker port 9808 has no login:** reachable from the monitoring host only (same Docker network, VPN or firewall rule).
- **Check:** in Prometheus, *Status → Targets* shows `realtron_api` and `realtron_worker` up; send a test alert (`docker compose … exec alertmanager amtool alert add Test severity=critical --alertmanager.url=http://localhost:9093`) and confirm the email arrives.
- **Export:** consumers in every market can now request their data (`POST /api/v1/compliance/export/`); the frontend can show the button to everyone.
- **Erasure** now deletes Cloudinary files; the Cloudinary credentials must be set wherever the erasure worker runs, or erasures of people with files stay failed (and are reported overdue).

## 53. Session-29 change: runbooks (ADR‑052)
- No migration. Reload the Prometheus rules (alerts now carry `runbook`) and restart web and workers.
- **Before launch:** fill the roles in the runbooks: who is on call, who is the privacy owner (data incidents, 72-hour notification), who may stop the assistant. Rehearse on staging: an AI stop and release, a token check (`check_whatsapp_token_health`), and `rotate_field_keys --dry-run`.
- **Set `FIELD_HASH_KEY`** to a fixed value now, so a key rotation in an incident does not change the lookup hashes.

## 54. Session-30 change: deploys over SSH, production approval (ADR‑053)
- **Before the first deploy:** set up both servers and the GitHub environments as in [docs/runbooks/deploy.md](../runbooks/deploy.md): environment secrets, `PUBLIC_URL`, and **required reviewers on `production`**. CI refuses production without them.
- **Dependencies upgraded** (KI‑118): Pillow 13, Django 5.2.17, DRF 3.18.2, PyJWT 2.15, simplejwt 5.5.1, requests 2.33, urllib3 2.8, lxml 6.1 and others. The full suite passes; check image upload and PDF reports on staging.
- **`/health/` now reports `version`** and hides error details outside DEBUG. Add `localhost` to `ALLOWED_HOSTS`.
- **First run on GitHub:** the pipeline has been linted and rehearsed locally, not yet run on Actions. Watch the first `main` run, especially the production gate's access to the environment API.

## 55. Session-31/32 changes: chat viewing changes, stream masking, image without torch, agent performance, lead tasks (ADR‑054…057)
- **Image rebuild:** `sentence-transformers` and `numpy` were removed (KI‑087); the image no longer installs torch.
- **Prompt** `agent.system` v10 (viewing tools). Visit reminders say "reply here" while `feature_talk_to_agent` is on.
- **Migration `leads 0024`** (new table `lead_tasks`, additive, rolling-safe).
- **Beat job `lead-task-reminders`** (every 5 minutes): restart celery beat after deploy so it is scheduled.
- **New endpoints for the frontend:** `GET /api/v1/reports/agent-performance/`, `/api/v1/leads/tasks/`. Agent-room stream events may carry `phone: null`.

## 56. Session-33 change: listing analytics (ADR‑058)
- **Migration `properties 0050`** (new table `listing_daily_stats`, additive, rolling-safe). No backfill: counts start at deploy.
- **Staged contract migrations renumbered** to `0051_drop_listing_v1_columns` / `0052_drop_prop_fts_gin` (now on top of 0050); follow `apps/properties/contract_migrations/README.md` with the new names.
- **New endpoint for the frontend:** `GET /api/v1/reports/listing-performance/`.
- **Load:** one extra small write per search page, listing view, save and enquiry. If a CDN is put in front of `/api/v1/public/`, read KI‑122 first.

## 57. Session-33 change: AI listing assistant (ADR‑059)
- **Migration `ai 0009`** (choices only, no SQL change).
- **New endpoints for the frontend:** `GET /api/v1/properties/{id}/ai/missing-info/`, `POST …/ai/describe/`, `POST …/ai/extract/`. Drafts are never saved; the frontend applies the accepted parts with `PATCH /properties/{id}/`.
- **Paid model calls:** each describe or extract is one call. Rate `LISTING_ASSISTANT_RATE` (default 30/hour per user); turn it off with `feature_listing_assistant=false`. New prompts `listing.describe` v1 and `listing.extract` v1.

## 58. Session-33 change: unified audit trail (ADR‑060)
- **Migration `core 0004`**: new table `audit_events` with a trigger that refuses UPDATE (except erasure's redaction) and DELETE. Additive. History before the deploy is not copied; the trail starts at deploy.
- **Set a fixed `AUDIT_CHAIN_KEY`** (default `SECRET_KEY`): if the key changes, every older row fails verification.
- **Beat job `verify-audit-chain`** (daily 02:30 UTC): restart celery beat. Its log line `audit.chain.ok … head_hash=…` should reach the log store outside the database; an `audit.chain.broken` line is an incident ([data incident runbook](../runbooks/data-incident.md)).
- **Run once after deploy:** `python manage.py verify_audit_chain`.
- **Alerts (session 67, ADR‑110):** `AuditChainBroken`, `AuditChainUnchecked`, `AuditWriteFailures`. Deploy the `ops/` rules together with the app: the old metric `realtron_audit_chain_ok` is gone. On staging, check that both `realtron_audit_chain_last_*` series are scraped from a worker after the 02:30 UTC check.
- **Payment callbacks (session 68, ADR‑111):** on staging, send one sandbox payment per configured gateway and check `realtron_webhook_events_total{result="ok"}` rises; send one with a wrong signature and check `invalid_sig`.
- **New endpoint for the frontend:** `GET /api/v1/audit-events/` (organization owners and admins see their organization's trail).

## 59. Session-33 change: AI ops console (ADR‑061)
- **Migration `ai 0010`**: new table `ai_eval_runs`. Additive.
- **Roles:** give operators `platform_role` `ai_admin` (changes prices, runs evals) or `ops_admin` (reads). Nothing else to configure.
- **Enter model prices** at `POST /api/v1/ai/ops/model-prices/` from the providers' price lists before launch; until then turns are `unpriced` (unchanged since T‑2011).

## 60. Session-33 change: pipeline stages (ADR‑062)
- **Migration `leads 0025`**: new table `lead_pipeline_stages`, nullable `leads.stage_id` and `leads.stage_changed_at`. Additive; no backfill (a lead without a stage is in the first stage).
- **Frontend:** the lead board moves to `/api/v1/leads/pipeline/board/` and `POST /api/v1/leads/<id>/move-stage/`; `status` stays the AI's qualification badge.
- **Reports:** leads moved to a won or lost stage now get `routing_state = closed`, so "closed leads" counts start to rise from deploy.

## 61. Session-34 change: team assignment rules (ADR‑063)
- **Migration `leads 0026`**: new tables `lead_assignment_rules` and `lead_agent_routing`. Additive; no backfill. Organizations without rules keep the old matching.
- **Behaviour changes:** `bulk-assign` and `assign` refuse agents who do not work for the lead's organization (also for platform admins); bulk assign takes at most 200 leads and now writes activity rows and `routing_state`; every assignment sets `routing_state = agent_assigned` and raises `Agent.total_leads`.
- **Frontend:** team routing settings at `/api/v1/leads/assignment/rules/` and `/assignment/team/`; `suggest-agents` items carry `assignment` (why this agent).

## 62. Session-34 change: unified contact and messages (ADR‑064)
- **Migration `leads 0027`**: `crm_contacts` gains `user_id` and `updated_at` (nullable), `phone` may be blank, the `(organization, phone)` unique becomes partial; old phone-only rows are linked to registered people; creates the view `unified_messages`. Additive; run before new pods serve the contacts API.
- **Later migrations** that alter or drop columns of `conversation_messages`, `whatsapp_messages`, `whatsapp_sessions`, `leads` or `enquiries` must drop and re-create the view (ADR‑064).
- **Frontend:** the person view at `/api/v1/leads/contacts/…`; the lead's chat at `/api/v1/leads/<id>/messages/` (paged with `next`); `/conversations/` is deprecated. Summaries and suggested replies now include WhatsApp messages that were not mirrored before.

## 63. Session-34 change: one message log (ADR‑064 phase B)
- **Migration `leads 0028`**: drops and re-creates the view `unified_messages`; adds nullable `session_id`, `organization_id`, and `msg_type`/`media_id`/`media_url` with defaults to `conversation_messages`; `lead_id` becomes nullable; adds a partial unique index on `(session_id, wa_message_id)`. Additive. Run it with the new code: old pods would keep writing the old WhatsApp log (the view still shows those rows, so nothing is lost, but run the backfill again afterwards).
- **After rollout:** `python manage.py backfill_contact_messages` (re-runnable; `--batch`, `--limit`), then `--check` must print `pending=0`. Keep the output for T‑3100c.
- **Behaviour:** the re-engagement prompt now only sees the chat with the lead's own organization; raw webhook payloads are no longer stored.

## 64. Session-34 change: investment calculator (T‑4010, ADR‑065)
- **Migration `ai 0011`**: choices only (no SQL change).
- **New endpoints:** `POST /api/v1/investment/calculate/` (public; `INVESTMENT_RATE`, default 60/min) and `POST /api/v1/investment/commentary/` (signed in; `INVESTMENT_COMMENTARY_RATE`, default 20/hour; paid model call).
- **Owner:** legal review of the disclaimer and the commentary label; only then set `feature_investment_commentary=true`. Optional `INVESTMENT_MIN_COMPARABLES` (default 5).

## 65. Session-34 change: indicative price context (T‑4020, ADR‑066)
- No migration. New public endpoint `GET /api/v1/price-context/` (`PRICE_CONTEXT_RATE`, default 60/min); optional `PRICE_CONTEXT_MIN_SAMPLE` (default 8).
- Audit reports (JSON and PDF) gain a "Comparable asking prices" section beside the benchmarks.
- **Owner:** legal review of the price-context disclaimer wording (PRD Phase 4 criterion 2); decide whether the audit's benchmark score should later be driven by these figures.

## 66. Session-34 change: comparison narrative and running costs (T‑4030, ADR‑067)
- **Migration `ai 0012`**: choices only.
- `compare/` and `public/listings/compare/` items gain `running_costs` (additive field; frontend can show it).
- New `GET /api/v1/compare/narrative/` (signed in; `COMPARISON_NARRATIVE_RATE`, default 30/hour; paid model call). Flag `feature_comparison_narrative` is **on** by default; turn it off in SystemConfig to stop the spend.

## 67. Session-34 change: offers register (T‑4060, ADR‑068)
- **Migration `leads 0029`**: new table `lead_offers` (partial unique index, check constraint) and a new activity choice. Additive.
- **New beat job** `lead-offer-expiry` (`apps.leads.tasks.expire_lead_offers`, every 15 min): make sure the beat schedule is reloaded on deploy.
- New API `/api/v1/leads/offers/` (frontend: lead page offer list, counter and decide). Recording an offer moves the lead into the `offer` pipeline stage when it is earlier.

## 68. Session-34 change: duplicate clusters and fraud signals v2 (T‑4050, ADR‑069)
- **Migration `properties 0051`**: adds `duplicate_key` (indexed), `duplicate_cluster_id`, `duplicate_distinct` to `properties`, `dhash` (indexed) to `property_images`, and table `listing_duplicate_clusters`. Additive; the index on `properties` is built in the migration (size of the table decides the lock time).
- **After deploy:** `python manage.py rebuild_duplicate_clusters` once (hashes old photos from storage, then clusters; `--limit` for batches, `--skip-images` to only cluster). Nightly beat `duplicate-clusters-rebuild` (03:40 UTC) keeps them current.
- **Moderation:** two new flags may send listings to review (`image_reused`, `reposted_after_takedown`); brief moderators. New queue view `/api/v1/moderation/duplicates/`.
- **Renumbered staged contract migrations** (T‑1070g‑2, not yet released): `contract_migrations/0051_drop_listing_v1_columns` → `0052_…` (now on top of `0051_duplicate_clusters`) and `0052_drop_prop_fts_gin` → `0053_…`. Earlier sections that name 0051/0052 for the listing contract mean these files.

## 69. Session-35 change: duplicates shown once in search (T‑4051, ADR‑070)
- **No migration.** New setting `SEARCH_COLLAPSE_DUPLICATES` (default **on**). Takes effect only once clusters exist, i.e. after §68's `rebuild_duplicate_clusters`.
- **API (additive):** each search hit (`POST /api/v1/search/`, `GET /api/v1/public/listings/search/`) gains `also_listed` (up to 5 other copies: id, ref no, slug, price, lister type, organization name) and `also_listed_count`; `total` now counts properties, not listings. `collapse_duplicates=false` returns every listing. Frontend: show "also listed by …" on the card.
- **Behaviour:** a listing whose copy ranks higher, or which a moderator did not choose as canonical, no longer appears as its own result. Agencies may ask why their listing "disappeared": it is under another copy's card. Moderators can split a wrongly clustered listing (`/api/v1/moderation/duplicates/`).

## 70. Session-35 changes (continued): alerts and error codes (KI‑126, T‑1092)
- **No migration.** Saved-search alerts no longer announce another copy of a property already announced, saved or dismissed (only while `SEARCH_COLLAPSE_DUPLICATES` is on).
- **API (additive):** about 35 refusals in verification, auth/users, lead bulk-assign, listing rescore/compare and audit benchmarks now answer with `detail` beside the unchanged `error`, and a specific `error_info.code` (e.g. `verification.not_found` instead of `not_found`). Clients that switch on `error_info.code` for these endpoints should use the new codes.
- **API (T‑1091):** `PATCH`/`DELETE` on `/api/v1/auth/users/` and `GET`/`POST` on `/api/v1/auth/users/{id}/` now answer 405 instead of 500. About 54 more endpoints appear in the OpenAPI schema (verification, auth/users, compliance, reports); regenerate the frontend client. Batch 2 adds about 70 more (organizations, external API, agents, payments, WhatsApp, billing, deal locks, voice), and `DELETE /api/v1/organizations/me/config/` (no key) and `GET`/`PATCH` on `…/config/{key}/` now answer 405 instead of 500. Batch 3 completes the schema (every endpoint described) and renames five generated enum types (`OrgMemberRoleEnum`, `UserRoleEnum`, `AppointmentStatusEnum`, `ListingStatusEnum`, `CommissionTypeEnum`); regenerate the client once after this.

## 71. Session-35 change (continued): database backups and restore drills (T‑6010, ADR‑071)
- **Migration `core 0005`** (additive): table `backup_runs`. Nothing else changes for users.
- **On each server (staging and production), once** — `docs/runbooks/backups.md` "One-time setup": install `gnupg`; create the backup passphrase and **store a copy off the server**; create `/var/backups/realtron`; write `<DEPLOY_DIR>/backup.env`; install and enable `realtron-backup.timer` and `realtron-restore-drill.timer` (the deploy copies them to `<DEPLOY_DIR>/ops/systemd/`); run one backup and one drill by hand and note the drill's time and row counts (launch checklist "Backup restore drill completed").
- **Owner decision:** where backups go off the server (`BACKUP_UPLOAD_CMD`: an S3-compatible bucket, another server, …) and its retention; until then every run is recorded as "NOT copied off this host" (KI‑127). Also the RPO/RTO targets (daily dumps: up to 24 h of data loss).
- **Alerts:** `BackupMissing` fires on any server whose API is scraped and that has no successful backup in 26 hours, including one that has never had one. Set the timers up before the monitoring stack watches the server, or expect the alert.

## 72. Session-36 change: release check (T‑6040, ADR‑072)
- **No migration.** New command `manage.py check_release` (`--environment`, `--json`, `--strict`, `--verbose-ok`); exit 1 on any `FAIL`. Output names settings, never their values.
- **The deploy now runs it** after migrating and before the new containers start; a `FAIL` stops the deploy with the running build unchanged. **Before the first deploy with this change, run it on each server** (`docs/runbooks/deploy.md`, one-time setup step 5) and fix what fails.
- **New required settings in `.env`:** `ENVIRONMENT=production` or `staging` (was optional, default `development`). Already required by earlier sections and now enforced: a 50+ character `SECRET_KEY`, `FIELD_ENCRYPTION_KEYS`, a fixed `FIELD_HASH_KEY` (§53), an `AUDIT_CHAIN_KEY` different from `SECRET_KEY` (§58), https `FRONTEND_URL` and `BASE_URL`, `PROMETHEUS_METRICS_TOKEN` of 16+ characters (§52), no `0.0.0.0` in `PROMETHEUS_ALLOWED_IPS`, a key for every provider in `AI_PROVIDER_ORDER`, and the WhatsApp/Gemini platform settings.
- **Fails in production, warns on staging:** `feature_deal_lock`, `feature_voice_calls`, `feature_syndication`, `scraper_search_enabled` on (MVP_SCOPE §4.2; launch checklist "Feature flags verified").
- **Warnings (do not block):** `feature_investment_commentary` or `semantic_cache_enabled` on; organization overrides that switch a frozen flag on (no effect: the gates read the platform value); regional database URLs set; active Zameen/Bayut/Rightmove/PropertyFinder/Zillow connections (confirm a signed agreement); no `EMAIL_HOST`, `SENTRY_DSN`, Cloudinary credentials or `APP_VERSION`; public OpenAPI schema in production; Django `check --deploy` warnings.
- **Launch checklist:** "Feature flags verified: frozen modules off in production" = `check_release` passes on production (keep the output with the release record).

## 73. Session-37 change: security review pass (T‑6030, ADR‑073)
- **No migration, no setting.** Review results and the pentest scope: [SECURITY_REVIEW](SECURITY_REVIEW.md).
- **CI:** the bandit step now fails on **medium** findings too, not only high. Annotate a reviewed false positive with `# nosec <id> - <reason>`.
- **Audit PDFs:** the org logo is read through the storage backend (local disk or Cloudinary), not fetched by URL, and only logos up to 2 MB are used. Logos now also appear when media is on local disk. The WhatsApp delivery downloads the stored report over https only (≤ 20 MB).
- **On staging and production:** run `manage.py scan_plaintext` once (it prints counts only; exit 1 means something is stored in plain text) and keep the output with the release record (MVP §6 criterion 10).
- **Owner:** choose the pentest vendor and window and fill in the placeholders in SECURITY_REVIEW §4. Criterion 12 is met when the report has no open high/critical findings.
- **Dev data:** `manage.py seed_data` works again (its listings were refused by `property_ownership_consistency`).

## 74. Session-38 change: load test and a faster search (T‑6020, ADR‑074)
- **No migration.** Search with duplicate collapsing no longer ranks every match (KI‑131): broad searches are faster, and results are unchanged.
- **New optional setting:** `DB_CONN_MAX_AGE` (seconds a worker thread keeps its DB connection). Default 60, the same as before, so leave it unset under gunicorn. Under daphne/ASGI, set it to `0`.
- **Owner decision before launch (KI‑132):** the web container runs daphne. It does not bound concurrent requests, and under overload it runs out of Postgres connections and returns 500s. Choose A (gthread for HTTP plus daphne for `/ws/`; recommended), B or C (see KI‑132).
- **Capacity measured:** on 2 CPUs, gthread 2×8 meets both NFRs up to 100 req/s (session 42; it was tested to 40 before) and daphne at 30 req/s (`docs/runbooks/load-test.md`). Re-run the load test against staging-sized hardware before launch.

## 75. Session-39 changes: web servers, Redis eviction, recovery targets (KI‑132, KI‑133, KI‑128, T‑6050, ADR‑075)
- **No migration.**
- **Proxy change, required before this deploy (otherwise WebSockets break):** a new `ws` container (daphne) listens on `WS_PORT` (default 8001). On each server, make the HTTPS proxy send every `/ws/` path to `WS_PORT` with the WebSocket upgrade headers, and everything else to `WEB_PORT` as before ([deploy.md](../runbooks/deploy.md) step 1 has nginx and Caddy rules). Keep 8001 closed to the public. Check after the deploy: the agent inbox connects (browser dev tools → WS → 101).
- **The `web` container now runs gunicorn gthread 2 × 8** (was daphne). Requests beyond 16 at once wait instead of failing. `GUNICORN_WORKERS` and `GUNICORN_THREADS` in compose now take effect; they were unused before, and their old values 4/2 are now 2/8. Size them for the server ([capacity.md](../runbooks/capacity.md)).
- **Monitoring:** `ops/targets.prod/api.yml` gains `ws:8000`. Reload Prometheus; `MetricsTargetDown` now also covers the WebSocket server.
- **Redis:** the eviction policy is now `volatile-lru` (KI‑133). Recreate the container so it takes effect (`up -d` does this when the command changed). Queued Celery tasks are no longer evictable.
- **Restore procedure:** stop `ws` too (`stop web ws worker worker-hr beat`, backups.md step 2).
- **API (additive, KI‑128):** `GET …/organizations/me/config/` and `…/{id}/config/` gain `platform_only_keys` (`["feature_deal_lock"]`). PATCH with `true` for such a key answers 400 `organizations.platform_only_key`, and nothing in that body is written. The frontend settings page should disable the toggle for these keys.
- **Recovery targets (owner, 2026‑11‑30): RPO 24 h, RTO 4 h.** They hold only with off-host backups (KI‑127), secrets kept off the server, DNS TTL ≤ 300 s and a passing monthly drill (capacity.md "RTO budget").
- **Before launch:** set the Postgres settings for the chosen server size on the `db` service (capacity.md "Sizing a server"; image defaults today), then re-run the load test on staging.

## 76. Session-40 changes: document and WhatsApp photo hardening (KI‑058, KI‑135, ADR‑076)
- **No migration. No new dependency** (Pillow and zlib only).
- **Behaviour (WhatsApp):** document photos and chat images are re-encoded before they reach the LLM (EXIF/GPS dropped, longest side at most `IMAGE_MAX_SIDE`). A file whose content does not match its type gets a short refusal instead of being read. PDFs with scripts, attachments, launch/submit actions, XFA forms or encryption are refused, and so are documents over 10 MB (`DOCUMENT_MAX_BYTES`; WhatsApp allows 16 MB). Watch the volume of refusals on staging with real fard/registry PDFs and photos.
- **Behaviour (listing photos over WhatsApp):** they are now sanitised like web uploads: thumbnail, hashes, and a duplicate photo is refused. Rows stored before this change have `sha256=''`; run `manage.py sanitize_images --dry-run`, then `sanitize_images --limit 500` until 0 remain (T‑1110 backfill, KI‑071).
- **Archive:** `wa-media/` in Cloudinary now receives only clean images and checked PDFs. Older raw objects there still carry their metadata; delete or re-process them if the privacy owner asks.
- **New container `clamav`** (`clamav/clamav:1.4`, up to 2 GB RAM; signatures download on first start into the `clamav_db` volume). It is pulled on the first `up`. Size the server for it ([capacity.md](../runbooks/capacity.md)). Do **not** set `CLAMAV_HOST` in `.env` (an empty value turns scanning off). PDFs are refused with "try again later" while clamd starts or is down. Check after the deploy: `docker compose exec clamav clamdscan --version`; and send the EICAR test string as a PDF on staging: it must be refused.
- **API (KI‑055):** `PUT`/`PATCH /api/v1/properties/{id}/` now also succeed for the listing agent (and staff), the same people who may change status and photos. `DELETE` is unchanged (owner or admin).

## 77. Session-40 change: newest first for an empty search (KI‑134, ADR‑077)
- **Migration `properties 0052`** builds `prop_newest_idx` with `CREATE INDEX CONCURRENTLY` (non-atomic). Run it **on a direct DB connection** (not through PgBouncer), off-peak; at 100k listings it takes seconds. If it fails halfway, drop the invalid index (`DROP INDEX CONCURRENTLY prop_newest_idx`) and run it again.
- **Behaviour:** a search with no criteria besides the market (`POST /api/v1/search/` with `{}` or public search with no filters) now lists the **newest** listings first, not the best-scored. Any filter or query keeps relevance.
- **API (additive):** both search responses gain `sort`, the sort applied (`newest` for such a search). The frontend may show "Newest first" when `sort` differs from what it asked for.
- **Staged contract migrations renamed** to `0053_drop_listing_v1_columns` and `0054_drop_prop_fts_gin`. When T‑1070g‑2 is released, move those two (contract_migrations/README.md).

## 78. Session-40 changes: org admins, account deletion, off-host backups (KI‑136, KI‑112, KI‑127, ADR‑078)
- **No migration.**
- **Permissions (KI‑136):** organization owners and `org_admin` members can now edit, change the status of and add photos to **all** their organization's listings, and they see those listings in any status (`/properties/`, `mine`). Platform staff still moderate. An org admin who is also a platform moderator cannot decide on their own organization's listings.
- **Account deletion (KI‑112):** `DELETE /api/v1/compliance/my-data/` now works in every market (it was 404 outside GDPR markets). Calling it again while a request is open returns that request (200). Give the frontend a delete-account button with a clear warning: erasure runs through the existing pipeline (30-day SLA).
- **Off-host backups (KI‑127), on each server:** owner decision 2026‑12‑12: **Cloudinary**. Check the plan's raw file size limit against the dump size, create a backups‑only API key and the credentials file, and set `BACKUP_UPLOAD_CMD` and `BACKUP_CLOUDINARY_*` in `backup.env` ([backups.md](../runbooks/backups.md) step 4b; retention by hand monthly). (S3 alternative: step 4a.) Then run one backup by hand and check that the record says `uploaded`. KI‑127 closes when production records say `uploaded`.

## 79. Database image with pgvector (T‑4040b, ADR‑079)
- [ ] The first deploy after this change restarts the `db` container once. It is a seconds-long restart, in the deploy window, with no data conversion. Before that deploy, take a backup (`ops/backup.sh`) and confirm it is recorded.
- [ ] After the deploy: `docker compose -p realtron --env-file .env -f docker/docker-compose.prod.yml exec db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "select default_version from pg_available_extensions where name='vector'"` prints `0.8.0`.
- [ ] The server's read-only registry token (`REGISTRY_TOKEN`) can pull the new `db` package, the same as `web` and `worker`. On GHCR, a new package may need the repository linked or access granted once.
- [ ] After that deploy: the log shows `deploy: knowledge` with `embedded=` counts for PK, AE, GB and US. If it shows `pending_embedding`, the Gemini key is missing; after setting it, run `ingest_knowledge --embed-pending` (runbook `knowledge.md`).
- [ ] Owner: name a content owner per market to review the market packs and set review dates (KI‑137).

## 80. Session-41 changes: seller code hash, listing text redaction, org knowledge API (KI‑104, KI‑101, T‑4040d, ADR‑081/082)
- [ ] **Migration `escrow 0009`** (rolling-safe): it widens `escrow_deals.seller_confirmation_token` to 64 characters and replaces any stored seller codes with their keyed hash. `FIELD_HASH_KEY` must be set and stable (§72 already checks it); changing it later invalidates open deals' codes.
- **Behaviour (KI‑101):** on `/api/v1/properties/` (list and detail), phone numbers and emails typed into a **private seller's** title, description or photo captions show as `[contact hidden]` to anyone who does not manage the listing. Organization listings are unchanged. Deal locks (API and assistant) refuse sandbox, expired and inactive-market listings with 400 `property_id`.
- **New API (T‑4040d):** `GET/POST /api/v1/ai/knowledge/` and `GET/DELETE /api/v1/ai/knowledge/<source>/` for organization owners and admins, to add FAQs and project notes as Markdown or text. Uploads are rate-limited (`KNOWLEDGE_UPLOAD_RATE`, default 30/hour) and limited per organization (`KNOWLEDGE_ORG_MAX_*`). They are embedded by a Celery task on the default queue, and each upload makes Gemini embedding calls. Organizations on a regional cluster get 409.
- **Release check:** `check_release` now warns when `CLAMAV_HOST` is empty (documents not scanned).
- **Metric:** `realtron_documents_rejected_total{reason}` counts refused document uploads. Optional alert: a rise in `scanner_unavailable` means clamd is down (§76).

## 81. Session-43 changes: owner decisions round 4, PDF knowledge, Arabic search (ADR‑084, ADR‑085)
- [ ] **New dependency `pypdf==7.1.0`** (in `requirements/base.txt`): the next image build installs it. CI's pip-audit covers it.
- [ ] **Migration `properties 0053`** (non-atomic): creates `realtron_fold_arabic()`, replaces the `search_tsv` trigger function and recomputes the document of listings with Arabic-script text in batches. Run it on a direct DB connection like 0052. Seconds at today's size.
- [ ] **Staged contract migrations renamed again** to `0054_drop_listing_v1_columns` and `0055_drop_prop_fts_gin` (T‑1070g‑2, not yet released).
- [ ] **Server sizing in `.env`** (optional): `PG_SHARED_BUFFERS`, `PG_EFFECTIVE_CACHE_SIZE`, `PG_WORK_MEM`, `PG_MAINTENANCE_WORK_MEM`, `PG_MAX_CONNECTIONS`, `GUNICORN_WORKERS`, `GUNICORN_THREADS` (values per host in [capacity.md](../runbooks/capacity.md)). Unset keeps today's behaviour. A change to a `PG_*` value restarts the `db` container on the next `up`: do it in the deploy window.
- **API (KI‑140):** `POST /api/v1/deals/lock/<id>/seller-confirm/` from the deal's agent or an org developer without `token` now returns 400 `{"code": "seller_code_required"}`. Deal lock is frozen in the MVP, so no client sees this until `feature_deal_lock` is on.
- **API (KI‑141):** `POST /api/v1/ai/knowledge/` accepts a text PDF as `file`. Scans without a text layer, PDFs with scripts or over 300 pages are refused with 400. ClamAV must be running for PDFs to be accepted when `CLAMAV_HOST` is set.
- **Privacy (KI‑142):** org knowledge text keeps emails and phone numbers (allow-listed). Tell org admins not to upload customers' personal data in FAQs.
- **Behaviour (KI‑101):** fraud reports for people outside the listing's organization show `support_review` and "contact support" instead of the owner's blacklist result. Staff and the listing's organization still see `owner_blacklisted`.
- **Behaviour (T‑5011):** Arabic search finds listings whatever the harakat, hamza or alef/yaa/ta-marbuta spelling, and Arabic-Indic digits match Western digits.
- [ ] **Migration `locations 0004`** (T‑5012): re-derives match keys of Arabic-named places and adds Arabic aliases to the seeded AE places. Small and quick; no lock concerns. The Arabic spellings are part of the Arabic copy review (T‑5013).
- **Behaviour (T‑5012):** place search and autocomplete accept Arabic names and spelling variants, and English aliases such as "JVC" now resolve to their locality without naming the city.
- **Behaviour (T‑5013a, KI‑143):** Arabic messages now get the same fairness policy, injection guard, listing-text cleaning and fact check as English and Urdu. Arabic requests such as "for Muslims only" or "no bachelors" are no longer turned into filters. Arabic wording that reads as an attack is refused, and Arabic orders inside listing text are removed before the model sees them.
- **API (T‑5015, additive):** listing summaries (search results, cards, chat rows) gain `price_display` (e.g. "AED 120,000 per year · 4 cheques") and `rent_terms` (`cheques`, `chiller_free`, `deposit`, or null). Public search accepts `min_cheques`. The frontend should show `price_display` instead of formatting AE rents itself.
- **Behaviour (T‑5015):** in AE a rent budget with no period counts as yearly, and monthly AE rents are shown per year. PK and other markets are unchanged.


## 82. Session-44 changes: global launch backlog (ADR‑089)
- **Migrations (all additive / data, rolling-safe):** `organizations 0029`, `moderation 0003`, `preferences 0002`, `billing 0003`, `verification 0010`, `geo 0002`, `notifications 0007`, `locations 0005`/`0006` (US/CA place seed), `markets 0006` (US/CA schemas, AE Arabic, **CA inactive → beta**). The staged org contract migration is now `organizations/contract_migrations/0030_drop_admin_user.py`.
- **New beat tasks:** `resend-buffered-replies` (2 min), `import-ecb-fx-rates` (16:30 UTC), `expire-manual-plans` (03:10 UTC), `import-osm-pois` (Sundays 01:40 UTC).
- **Settings to set per environment** (see `.env.example`): Stripe key, webhook secret and prices per currency (AE/GB/US/CA), `FCM_PROJECT_ID` + `FCM_SERVICE_ACCOUNT_JSON`, `OSM_POI_AREAS`, `LICENCE_REQUIRED_MARKETS=AE` at the AE launch. Enter a PKR rate with `import_fx_rates` (the ECB has none).
- **Behaviour:** an OCR reading no longer passes a verification; staff confirm or reject it (`POST /verification/documents/<id>/review/`). The prompt has no static tax/fee facts while `get_market_info` is on. GB stamp duty uses the April 2025 bands.
- **API (additive):** `lister.licences`, `nearby` on public listing detail, `near` search filter, `/me/preferences/activity/`, `/notifications/devices/`, `push_enabled` preference, `/viewings/<id>/calendar.ics`, invoice terms in the PK checkout answer, `organization.license_number`, review fields on document scans.
- **Before launch:** `python manage.py seed_staging --market all` on staging, then `check_release --market all --strict`; every `content.market_pack.*` warning needs a named content owner (KI‑137); the Arabic sheet (`docs/reviews/arabic_review_sheet.csv`) back from the reviewer.

## 83. Session-45 changes: non-owner backlog and AI specialist reviews (ADR‑090)
- [ ] Migrations: `properties 0054_image_content_checks`, `ai 0014_image_content_checks`, `markets 0007_pk_tax_system_fa2026`, `locations 0007_arabic_alias_review` (all additive or data-only).
- [ ] The staged contract migrations are now `0055_drop_listing_v1_columns` and `0056_drop_prop_fts_gin` (renumbered; still release-gated, T‑1070g‑2).
- [ ] New beat task `review-unchecked-images` (02:20) — needs a vision provider; without one images stay unchecked (no failure).
- [ ] Run once in production: `manage.py purge_cloudinary_exports` (dry run) then `--apply` (KI‑084); `manage.py queue_unreviewed_listings` (KI‑086).
- [ ] Re-ingest the reviewed market packs: `manage.py ingest_knowledge --market-packs` (runbook `knowledge.md`).
- [ ] Behaviour change: cookie-authenticated unsafe requests without a valid CSRF token now get **403** `CSRF Failed` (were 401). Web client must send `X-CSRFToken`.
- [ ] Pakistan figures now follow the Finance Act 2026 (no 7E annual tax; 236C/236K advance tax; Punjab stamp duty 1%). Confirm the FBR rate card; override any rate with `SystemConfig` keys `fbr_236c_*`, `fbr_236k_*`, `fbr_cgt_new_filer_rate`.
- [ ] Market packs and the Arabic sheet carry an **AI specialist review** label, not a legal sign-off: the legal review (§ owner items) is still required before launch.

## 84. Session-46 changes: frontend backend gaps FBG‑001…061 (ADR‑091)
- [ ] **Migrations:** `users 0016`, `leads 0030`, `leads 0031`, `whatsapp 0014`, `notifications 0008`, `organizations 0030`, `reports 0003`. All are additive or choice changes, except `leads 0030`: it builds two lead indexes with `CREATE INDEX CONCURRENTLY` (non‑atomic). Run it **on a direct DB connection** like `properties 0052`; if it fails halfway, drop the invalid index and run it again.
- [ ] **Staged contract migration renumbered** to `organizations/contract_migrations/0031_drop_admin_user.py` (now depends on `0030_fbg_session46`; still release‑gated, T‑1032b‑2).
- [ ] **Backfill personal organizations (FBG‑011):** `python manage.py create_personal_orgs --dry-run`, then without `--dry-run`. New approved solo agents get one automatically.
- [ ] **Settings** (see `.env.example`):
  - `WHATSAPP_AGENT_TEMPLATES`: the Meta‑approved template names team members may send from a lead. **Empty = every template send is refused** (409 `whatsapp.template_not_approved`).
  - `PLAN_PRICES_JSON` (and optionally `PLAN_LIMITS_JSON`): until set, `GET billing/plans/` shows every price as "to be announced".
  - `AUTH_COOKIE_DOMAIN` and `ALLOWED_FRONTEND_ORIGINS` when the web app and the API are on different subdomains (`app.` / `api.`); the WebSocket origin check allows the same origins.
  - `PUBLIC_API_URL` only when media is served locally (absolute image links in WhatsApp listing cards). `LINK_TOKEN_MAX_AGE` (default 7 days).
  - `OPENAPI_SCHEMA_PUBLIC=True` on **staging only** (the frontend CI generates its typed client from it); `check_release` warns in production.
- [ ] **Platform roles (KI‑144):** give every platform admin account a `platform_role`. Accounts without one still have full access until the fallback is removed.
- **Behaviour changes:**
  - `POST leads/{id}/send-message/`: a refused WhatsApp send now returns 409 `whatsapp.window_closed` or 502 `whatsapp.send_failed` and records nothing (it used to be stored with an empty `wa_message_id`). `Idempotency-Key` de‑duplicates.
  - `GET whatsapp/config/`: owner and org admin only, and it no longer creates a config row (`configured: false`).
  - STOP / START (English, Urdu, Arabic) on WhatsApp pause and resume alerts and marketing; campaigns skip opted‑out people.
  - Organization viewers and managers can read reports and the dashboard; billing usage stays owner/org admin only.
  - Lead and listing CSV exports (`leads_csv`, `listings_csv`) are streamed on download and never uploaded; each download is audited.
- **API (additive):** see the frontend API map §15 and the OpenAPI schema. New public endpoints: `markets/`, `markets/{code}/`, `billing/plans/`, `auth/link-token/exchange/`.

## 85. Session-47 changes: frontend backend gaps FBG‑063…085 (ADR‑092)
- [ ] **Before migrating:** check that no two organizations share `wa_phone_number_id`. The migration stops and names them.
- [ ] Migrate: `users 0017`, `organizations 0031`–`0032`, `leads 0032`.
- [ ] **Right after the deploy:** `python manage.py confirm_wa_numbers`. Until a number is confirmed, webhooks signed with that organization's own secret answer 403.
- [ ] Rotate the WhatsApp access tokens of organizations whose provisioning ever failed (they may be in old logs).
- [ ] Review memberships that agents may have given themselves (FBG‑079).
- **Behaviour changes:** WhatsApp AI and auto-reply switches and consents now take effect; `GET compliance/export/` only lists; inviting an unknown number is 201.

## 86. Session-48 changes: frontend backend gaps FBG‑086…109 (ADR‑093)
- [ ] Set `WHATSAPP_PUBLIC_NUMBER` (E.164) if public listings should offer "Ask on WhatsApp" for organizations without a confirmed number. Empty = no button for them.
- [ ] Optional: `LOGIN_ACCOUNT_RATE` (default `20/hour`) and `LOGIN_IP_RATE` (default `100/hour`).
- [ ] Assign platform roles to admin accounts (KI‑144): billing, AI, support and compliance admins lose listing, organization-write and agent-approval access with this release; admins with no role keep everything until then.
- [ ] Check that each organization's agent templates are approved in its own Meta account: `whatsapp/templates/` no longer lists names from `WHATSAPP_AGENT_TEMPLATES` alone.
- **Behaviour changes:** `auth/users/` and `verification/queue/` are paged; user hard delete is gone (405); organization suspend/activate need a reason; WebSocket refusals open, then close with 4003; `error_info.code` for token refusals is the specific simplejwt code.
- No migrations.

## 87. Session-49 changes: frontend backend gaps FBG‑110…124 (ADR‑094)
- [ ] Run migrations: `compliance 0007_screening_review` (three nullable/defaulted columns; no backfill).
- [ ] Leave `CONFIG_UNFROZEN_FLAGS` empty for the MVP. Listing a frozen module there lets super/ops admins switch it on from the config page; production `check_release` still fails while it is on.
- [ ] Assign platform roles (KI‑144, §86): `config/` is now super/ops only, so billing, AI, support and compliance admins lose the platform configuration page.
- **Behaviour changes:** fraud blacklist POST needs `reason` and accepts phrases of up to six words; `config/` adds `sources` and `read_only` and refuses frozen modules; `ai_backend` and `gemini_model` are shown from the environment and skipped on PATCH; outage `updated_at` is ISO 8601; `security/chain-verify/` checks the newest events.

## 88. Session-51 changes: frontend backend gaps FBG‑136…156 (ADR‑096)
- [ ] Run migrations: `reports 0004_report_organization` (nullable column; CSV export rows are backfilled from their stored organization) and `leads 0033_lead_saved_listings` (new table).
- [ ] Optional env: `REPORT_EXPORT_RATE` (CSV exports per person, default `30/hour`; AI reports keep `report_generate`) and `SEARCH_PARSE_RATE` (`search/parse/`, default `60/hour`).
- **Behaviour changes:**
  - `reports/bot/` answers the caller's active organization unless they are a platform report admin.
  - The copilot socket admits only the person who holds the chat (admins included).
  - A listing's `assigned_agent` must work for the listing's organization.
  - CSV exports with a bad filter are refused with 400 at the start.
  - Investment `total_return` now counts the loan repaid and the purchase costs, so figures change.
  - Hand‑off requests are recorded as lead activity from this deploy on; `handoffs_requested` before it is 0.

## 89. Session-52 changes: frontend backend gaps FBG‑157…161 (ADR‑097)
- [ ] Run migration `agents 0017_freelance_licence_to_agent` (data only). It copies freelance profile licences onto agents that have none.
- [ ] After a release, check the copied licences, then drop `freelance_agent_profiles` (nothing reads it).
- **Behaviour changes:**
  - `agents/{id}/stats/` counts the active organization's leads only. Managers and viewers can now read it, and CRM operators get 403.
  - Owners, org admins, team managers and CRM operators can list and merge their organization's duplicate leads.
  - `agents/freelance-profile/` POST answers 200 with the agent's id.

## 90. Session-53 changes: frontend backend gaps FBG‑162, FBG‑163 (ADR‑098)
- No migration and no setting.
- **Behaviour change:** merging leads moves everything to the kept lead. Work deleted by earlier merges is not restored.

## 91. Session-54 changes: frontend backend gaps FBG‑164…168 (ADR‑099)
- No migration and no setting.
- [ ] Have Arabic and Urdu readers review the word lists in `apps/ai/copy_checks.py` before drafts in those languages are offered.
- [ ] Confirm where each market reports fraud (`_REPORT` in `apps/verification/services.py`).

## 92. Session-56 changes: KI‑145, KI‑146 (ADR‑100)
- No migration and no setting.
- **Behaviour changes:**
  - Agent responses outside `agents/me/` and the platform admin endpoints no longer carry `national_id_number` or `tax_id_number`.
  - `agents/available/` answers an empty list to consumers and to freelancers without an organization.
  - Organization staff and agents no longer see a person's WhatsApp chats with other organizations' numbers in the inbox or the session endpoints.

## 93. Session-60 changes: UG‑022, KI‑150, KI‑151 (ADR‑104)
- No migration and no setting.
- [ ] Stripe dashboard (test mode): send `invoice.payment_failed` and check the webhook answers 200 and the owner is notified. Check the endpoint was not disabled by earlier failures.
- **Behaviour change:** Property Analysis reports now complete (they always failed before).

## 94. Session-69 changes: KI‑126, KI‑158 (ADR‑112)
- No migration and no setting.
- **Behaviour change:** admin accounts see the audit trail, compliance data, AI costs and reports only with the platform role the matrix names; only super and compliance admins erase any person. Check that each platform admin has the right role before deploying.
- **KI‑159 (ADR‑113), behaviour change:** leads = super, ops, compliance, billing, support; WhatsApp chats, platform enquiries, calls and viewings = super, ops, support; deals and deal payments = super, ops; AI and role‑less admins none. Changes to organizations' data: super and ops.

## 95. Session-70 changes: KI‑160, KI‑161 (ADR‑114), KI‑162, KI‑123
- No migration and no setting. Deploy the backend before the web app (the audit trail page uses the new filter).
- **Behaviour change:** property audits, benchmarks and organizations' portal connections answer only super and ops admins.
- **Behaviour change:** a portal connection whose address is not on the public internet stops syncing ("The platform address was not found."). The workers must reach portals directly: an egress proxy set by environment variable is not used for these calls.
- Anyone erased before this version: their entries in `audit_logs` were not emptied. Production starts on a fresh database, so nothing to do there.

## 96. Session-71 changes: KI‑123, KI‑163, KI‑164, KI‑165
- No migration and no setting. `FIELD_HASH_KEY` must be set and never change (already required, §72).
- A fresh database (production) needs nothing.
- **Behaviour change:** erasing a person empties the address and request details of their security events.
- A server that already holds data: people erased before this version keep those details in `api_security_events`. Security events from before the audit trail are not listed. The privacy log and the organizations' erasure list start from what the audit trail has, and erasure requests from before this version are not linked to their organization there. Sanction records with an ID number: run `sync_sanctions` again, and remove and re‑add the ones entered in the console.

## 97. Organization AI providers (ADR‑115)
- [ ] Migration `ai 0015` (new table; two columns and an index on `ai_interactions`). `FIELD_ENCRYPTION_KEYS` must be set: the providers' keys are encrypted with it.
- [ ] Web **and** worker servers need outbound https to `api.openai.com`, `api.anthropic.com`, `api.deepseek.com`, `generativelanguage.googleapis.com` and to organizations' own servers. A proxy set by environment variable is not used.
- Optional settings (`.env.example`): `AI_LOCAL_ALLOWED_HOSTS` (leave empty in production unless you host a shared model), `AI_REASONING_HEADROOM`, `AI_PROVIDER_CHANGE_RATE`, `AI_ORG_OPENAI_TRANSCRIPTION_MODEL`, `AI_ORG_OPENAI_EMBEDDING_MODEL`.
- [ ] Before announcing it, test one real key per provider: Settings → AI provider → Test connection, then a WhatsApp message, a photo and a voice note.
- Limits (QA‑BE‑045): `AI_OWN_WEB_CALLS` (default half of `GUNICORN_THREADS`), `AI_OWN_WEB_CALLS_PER_ORG` 3, `AI_OWN_WEB_LIMIT_S` 110 (keep it below the proxy's 130 s), `AI_OWN_WORKER_LIMIT_S` 240.
- Workers (QA‑BE‑051): set `CELERY_CONCURRENCY` to 2 or more on the `high-resource` worker, so one process always serves organizations on the platform's AI (`AI_OWN_WORKER_CALLS`, default concurrency − 1).
- Nothing changes for an organization until its owner or an admin switches.
- **Rollback:** to send everyone back to the platform's AI without a deploy: `AIProviderConfig.objects.update(is_active=False)`. Reversing the migration deletes the stored keys.
