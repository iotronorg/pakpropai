# Runbook: Redis or Postgres outage

**Alerts:** `DatabaseDown`; `MetricsTargetDown` when the web container itself stops answering. Redis has no alert of its own: it shows as the API failing (`api_availability` SLO) and as `GET /health/` → 503 with `"redis": {"status": "error"}`.

**What users see:** both are hard dependencies. While either is down, every API request fails (500): Redis holds the cache and the rate limits that every request reads; Postgres holds everything else. The web app shows its error state; WhatsApp messages from clients are not lost (see below).

Tested locally on 2026‑12‑16 (QA session 7) on the production container layout: stopping and starting Redis or Postgres needed **no manual step**: web and workers reconnected within seconds of the service returning and the full consumer journey passed afterwards.

## 1. Confirm (2 minutes)
1. `GET /health/` (from the server: `curl -s localhost:8000/health/`). It names the failing check: `database`, `redis`, `celery_broker`. Since QA‑BE‑044 it answers 503 with Redis down; a bare 500 means an older release.
2. `docker compose ps`: is `redis` or `db` restarting, unhealthy or stopped? `docker compose logs --tail 100 redis` / `db`.
3. Disk full is the usual cause for both (Redis AOF rewrite, Postgres WAL): `df -h` on the host.

## 2. Mitigate
- **Container stopped or crashed:** `docker compose up -d redis` (or `db`). Web and workers need no restart; they reconnect on their own.
- **Disk full:** free space first (old images: `docker image prune`; logs), then start the service. Do not delete Redis's `appendonly` files or Postgres's data directory.
- **Postgres will not start (corruption, lost volume):** stop here and follow [backups.md](backups.md) (restore) and [capacity.md](capacity.md) (rebuilding a lost server).
- **Redis data lost (volume gone):** start Redis empty. Lost: queued Celery messages, rate‑limit counters, cache, the IP block list, WhatsApp duplicate markers. Everything else is in Postgres. Then do step 3 at once.

## 3. Recover: work that was queued while it was down
Production Redis runs with AOF (`appendonly yes`), so a plain restart keeps queued work. What can still be lost is a message published in the instant the broker failed, or a task whose worker was killed mid‑run. These come back by themselves:

| Work | Comes back by |
|---|---|
| Notifications, reminders, offers, deal expiry, audit messages | outbox relay every 30 s (`relay-outbox`) |
| Inbound WhatsApp | Meta re‑delivers after our 500; parked messages: `python manage.py replay_whatsapp_dead_letters --count`, then without `--count` |
| On‑demand reports | `redrive-stalled-reports` (5 min): re‑queued after 10 min, failed with a "try again" notice after 1 h |
| Campaigns stuck in "sending" | `redrive-stalled-campaigns` (5 min): re‑queued after 15 min with no progress; nobody is messaged twice |
| Trust certificates | `redrive-missing-certificates` (30 min) |
| Data exports, deletions, erasure | `process-data-requests` (hourly) |
| Listing scoring, image moderation, inventory sync, duplicate clusters | their daily / 15‑minute / nightly sweeps |

Not re‑driven (ask the person to repeat it if they report it): provisioning after the first payment (an owner or admin starts it again from the WhatsApp settings), WhatsApp business profile push (save again), knowledge upload (upload again), analysis of a client's voice note, photo or document.

## 4. Afterwards
- Check beat is running (`docker compose ps beat`): every sweep above depends on it.
- Record the window: it counts against the `api_availability` objective.
- If Redis was lost: the IP block list and rate limits started empty; watch API security events (`ApiSecurityEvent`, Django admin) for a burst of sign‑in failures in the next hour.
