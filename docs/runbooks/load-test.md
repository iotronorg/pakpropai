# Runbook: load test against the NFR targets

T‑6020 (M6). Targets: REST p95 ≤ 300 ms (NFR‑PERF‑001), search p95 ≤ 400 ms at 100k listings (NFR‑PERF‑002). AI first-token latency (NFR‑PERF‑003) depends on the model provider and is not measured here.

**Never against production.** The seed command refuses `ENVIRONMENT=production` and any database with listings that are not load-test data; `config.settings.loadtest` (production settings with rate limits lifted) refuses `ENVIRONMENT=production` too.

## What is in the repo

| File | What |
|---|---|
| `apps/properties/management/commands/seed_load_data.py` | `manage.py seed_load_data`: orgs (`Load Test Org NNN`, production mode), agents, N listings through `Property.save()` (reference numbers, sizes, public points, price history as production stores them), amenities, a year of ages, leads and enquiries. Deterministic per `--seed`. Phone numbers are in an unused range (`+92398…`, `+92399…`); nothing is sent. `--remove` deletes it all. |
| `config/settings/loadtest.py` | `prod` with every throttle at 1,000,000/min, so one k6 host measures the app, not DRF's per-IP limits. The throttles still run (their Redis round-trip is part of the cost). |
| `load_tests/nfr.js` | k6, open model (`constant-arrival-rate`): requests start at `RATE`/s whatever the latency. Mix: 30 % `POST /api/v1/search/`, 20 % public search, 20 % public listing detail, 5 % price context, 25 % agent REST (leads, lead stats, enquiries, notifications) when `TOKEN` is given. Thresholds: search p95 < 400 ms, REST p95 < 300 ms, < 1 % failures, < 10 dropped iterations; per-endpoint latency in the summary. |
| `load_tests/{smoke,load,stress}.js` | Older v1 scripts (one endpoint, p95 < 800 ms); kept, not the NFR check. |

## Run it

1. A throwaway stack on one Docker network: the production database image (`docker build -f docker/Dockerfile.db docker`: Postgres 15.20 Alpine + pgvector, ADR‑079), `redis:7-alpine`, and the app image with an env file that sets `DJANGO_SETTINGS_MODULE=config.settings.loadtest`, `ENVIRONMENT=loadtest`, `DATABASE_URL`, `REDIS_URL`, fresh `SECRET_KEY` / `FIELD_ENCRYPTION_KEYS`, and `REALTRON_PLATFORM_DOMAIN` = the host name k6 calls (otherwise the tenant-domain middleware answers 404).
2. `python manage.py migrate`, then `python manage.py seed_load_data --confirm-database <db name> --listings 100000 --orgs 50` (about 7.5 min on a laptop; 100k listings, 85k published, 20k leads, 10k enquiries, 350 MB).
3. Start the web server the way the server runs it, with the CPU it gets there (`docker run --cpus 2 …`).
4. A JWT for an agent (15‑minute lifetime; mint one per run) and k6:
   ```sh
   docker run --rm --network <net> -v "$PWD/load_tests:/scripts:ro" grafana/k6:0.54.0 run \
     -e BASE_URL=http://<web>:8000 -e TOKEN=<jwt> -e RATE=20 -e DURATION=2m /scripts/nfr.js
   ```
   Warm up for 20 s first. Step `RATE` up (20, 30, 40, …) until a threshold fails; the last passing rate is the capacity of that server size.
5. Slow queries: `ALTER SYSTEM SET log_min_duration_statement = 40; SELECT pg_reload_conf();` in the load database, run a minute of k6, read the Postgres log, `EXPLAIN (ANALYZE, BUFFERS)` the worst; `ALTER SYSTEM RESET …` afterwards.
6. `manage.py seed_load_data --confirm-database <db name> --remove`, or drop the database.

## Results (session 38, 2026-11-27)

Laptop (arm64), all containers native; web server limited to 2 CPUs and 2 GB; 100k listings; 2‑minute runs after a 20 s warm-up. p95 in ms.

| Server | Rate (req/s) | Search p95 | REST p95 | Failed | DB connections |
|---|---|---|---|---|---|
| **Before the search fix** | | | | | |
| daphne (as deployed, `CONN_MAX_AGE` 60) | 20 | 225 | 69 | 0 % | — |
| daphne (as deployed) | 40 | 4,590 | 2,270 | **17 %** (500: `too many clients`) | 100 (limit) |
| daphne, `DB_CONN_MAX_AGE=0` | 40 | 7,950 | 2,500 | **14 %** (same) | 100 (limit) |
| gunicorn gthread 2×8 | 40 | 1,380 | 920 | 0.08 % | 17 |
| gunicorn gthread 2×8 | 60 | 15,180 | 14,780 | 0 % (queued; 982 dropped) | 17 |
| **After the search fix** | | | | | |
| gunicorn gthread 2×8 | 20 | 126 | 34 | 0 % | 14 |
| gunicorn gthread 2×8 | 30 | 160 | 30 | 0.02 % (1 request, 38 s) | 15 |
| gunicorn gthread 2×8 | 40 | 143 | 31 | 0 % | 16 |
| daphne, `DB_CONN_MAX_AGE=0` | 20 | 164 | 68 | 0 % | 1 |
| daphne, `DB_CONN_MAX_AGE=0` | 30 | 180 | 66 | 0 % | 1 |
| **Session 39: the image's own entrypoint after KI‑132 (`web`, gunicorn gthread 2×8), freshly seeded data** | | | | | |
| gunicorn gthread 2×8 | 40 | 171 | 35 | 0 % (4,805 requests) | 19 (all clients) |

Both NFR targets are met with margin on 2 CPUs up to at least 40 req/s on gthread; above that, add CPUs or replicas. The single 38 s request at 30 req/s did not repeat at 40 req/s; watch for it in the next run.

**Fixed (KI‑131):** duplicate collapsing ranked every matching listing (a `ROW_NUMBER()` window and a disk sort over 63k rows for a broad query, 500 ms) although no listing was in a cluster. Only clustered listings are ranked now, and the collapsed total is one aggregate. Search max 710 → 305 ms at 15 req/s; gthread capacity on 2 CPUs about doubled.

**Resolved (KI‑132, owner chose option A on 2026‑11‑30):** `web` now runs gunicorn gthread 2×8 and a separate `ws` container runs daphne for `/ws/` (capacity.md). Before: the Docker web container ran **daphne** (one process, one core) with `CONN_MAX_AGE` 60, not gunicorn gthread 2×8 (ADR‑041). Daphne has no limit on requests in flight: each one holds a DB connection, so an overload ends in Postgres `max_connections` (100) and 500 errors instead of a queue; `DB_CONN_MAX_AGE=0` does not change that. WebSockets (`/ws/`) need ASGI. Options in KI‑132.

## Update (session 40, 2026-11-30): empty search (KI‑134, ADR‑077)
Measured in process (`listing_search.execute`, 2 CPUs, the same 100k DB), median of 7 runs:

| Search | Before | After |
|---|---|---|
| No criteria (relevance requested, now newest first) | 370 ms | 42 ms |
| The same with facets | 453 ms | 109 ms |
| No criteria, `sort=newest` | 238 ms | 41 ms |
| Cursor pages 2–5 | — | 40 ms each |
| `purpose=sale` (relevance, unchanged) | 278 ms | 264 ms |

The k6 HTTP mix was not re-run this session. Re-run `load_tests/nfr.js` with an image built from this tree before launch.
