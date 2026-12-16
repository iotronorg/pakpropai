# Backend QA Audit — QA engagement (from 2026‑12‑15)

## Architecture (verified in code)

Django 5.2 LTS + DRF; Channels/daphne for `/ws/` only, HTTP on gunicorn gthread (ADR‑041); Celery (default, outbound, high‑resource queues) + beat; Postgres 15 with PostGIS and pgvector; Redis (cache, throttles, channel layer, broker). Auth: JWT in httpOnly cookies (or bearer), refresh rotation with blacklist, per‑session rows, TOTP MFA, OTP over WhatsApp. Tenancy: organization memberships with `X-Organization-ID`; platform roles for admins. AI: provider‑agnostic `apps/ai` (tools behind confirmation, grounding checker, kill switches, token governor). Integrations: Meta WhatsApp Cloud API, Stripe / Safepay / bSecure, Cloudinary storage, portals (SSRF‑guarded), ClamAV. 31 Django apps, 467 API operations.

## Method this engagement

1. Baseline: full suite on the clean tree.
2. Code review of high‑risk areas (auth, OTP, sessions, uploads, webhooks, AI tool scoping, thread access, public search).
3. API fuzzing of every operation × 4 roles (API_TESTING.md).
4. Local journey (`scripts/dev/e2e.sh`, 94 checks) and the web app's role suite (375) against the fixed backend.
5. Dependency audit (`pip-audit`, `pip check`).

## Result

9 defects found and fixed (QA‑BE‑001…009: 2 × P2 security, 1 × P1 dependency, 6 × P3), each with a regression test. Fuzz: ≈100 failing operations before → 0 server errors after (34,685 requests). No authorization bypass or cross‑tenant leak found in the areas re‑reviewed; the existing 427‑pair permission matrix stays green.

## Areas not re‑audited in depth this session

Billing and payment provider flows (beyond fuzzing), reports, voice (frozen), escrow/deal lock (frozen), portal sync. Prior coverage: see `docs/development/TESTING_STATUS.md`.

## Later sessions

- Session 2 (2026‑12‑15/16): billing, reports and exports, private files, admin sub‑role and in‑organization sweeps, SSRF, production settings, cryptography, logging (QA‑BE‑010…028).
- Session 3 (2026‑12‑16): WebSockets, mass assignment over every write schema, all upload paths (QA‑BE‑029…031); local test tooling no longer reads `.env` (QA‑BE‑032). Still not re‑audited: background jobs (Celery tasks, beat), unauthenticated endpoints' abuse limits, frozen modules (voice, deal lock, syndication, portal scraping: confirmed off, not reviewed as if on).
- Session 4 (2026‑12‑16): background jobs (every beat entry and queued task: registration, scoping, idempotency under overlap and duplicate delivery, personal data in arguments, Sentry and logs; PDF builders) and public endpoints (abuse limits, client address, enumeration): QA‑BE‑033…036. Still not re‑audited: frozen modules (voice, deal lock, syndication, portal scraping: confirmed off, not reviewed as if on); the frontend was not changed or re‑audited this session.
- Session 5 (2026‑12‑16): frontend security pass (multi‑tab session handling, 429 handling, raw sinks) traced into the backend: QA‑BE‑037 (concurrent refresh), QA‑BE‑038 (address block fed by ordinary refusals, P1), web QA‑FE‑004 (cross‑tab sign‑out); Django admin: QA‑BE‑039 (attempt limit). Still not re‑audited: frozen modules (voice, deal lock, syndication, portal scraping).
- Session 6 (2026‑12‑16): threat detector (what else feeds the address block after QA‑BE‑038): QA‑BE‑040 (P1, ordinary text refused and counted; passwords scanned); client‑side storage of personal data in the web app (clean) traced into API caching: QA‑BE‑041. Still not done: voice sockets (frozen; need a design), pentest, real providers, staging.
