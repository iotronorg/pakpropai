# Runbook: capacity and recovery

T‑6050 (M6), TR‑16, TR‑17. How much one server carries, how to size it, when to add PgBouncer, and how a lost server is brought back within the targets. Measurements are in [load-test.md](load-test.md); backups and restore steps are in [backups.md](backups.md).

## Targets (owner decision 2026‑11‑30)

| | Target | How it is met |
|---|---|---|
| **RPO** (data that may be lost) | **24 hours** | Daily encrypted `pg_dump` at 02:15 UTC, copied off the host (T‑6010). The worst case is a loss just before the next run. |
| **RTO** (time until service is back) | **4 hours** | The budget below. The database restore itself takes minutes; most of the time goes to the server, secrets and DNS. |
| Performance | REST p95 ≤ 300 ms, search p95 ≤ 400 ms at 100k listings (NFR‑PERF‑001/002) | Server sizing below. |

### RTO budget: the server is gone

| Step | Budget | Notes |
|---|---|---|
| Notice and decide to rebuild | 30 min | `MetricsTargetDown` and `DatabaseDown` page by email. Decide within 30 minutes whether to wait for the provider or rebuild. |
| New server with Docker, deploy user and proxy | 60 min | deploy.md "One-time setup". A provider image or a script for it shortens this step. |
| `.env`, backup passphrase, `backup.env`, and the proxy's TLS certificate from where they are kept off the server | 15 min | **Without `FIELD_ENCRYPTION_KEYS` and `FIELD_HASH_KEY` the restored personal data cannot be read, and without the passphrase the backup cannot be opened.** Keep all of them outside the server (KI‑028, backups.md step 2). |
| Deploy the last build on an empty database | 15 min | `remote_deploy.sh` with the tag from the Actions history. |
| Fetch the newest off-host backup, drill it and restore it | 30 min | backups.md "Restoring production" steps 1–6. At 100k listings (a 358 MB database) the dump is 38 MB: `pg_dump` took 2.3 s and `pg_restore` 6.2 s on the load-test machine. The drill on the real server reports the real time each month. |
| DNS or proxy switch, then checks | 45 min | Set DNS TTL to 300 s or less ahead of time. Then run the smoke test (deploy.md) and backups.md step 7. |
| **Total** | **3 h 15 min** | 45 minutes are left for surprises. |

The budget holds only if the monthly drill passes and the backups leave the host. Until `BACKUP_UPLOAD_CMD` is set (KI‑127), a lost disk means everything is lost, and neither target can be met.

Media: with Cloudinary set (`check_release` warns when it is not), uploads live outside the server. With local media, the `media_files` volume is **not in the database backup**. Back it up separately, or set Cloudinary up before launch.

### Less than 24 hours of loss: WAL archiving (not built)
If the owner lowers the RPO, add point-in-time recovery. Postgres ships its write-ahead log continuously to off-host storage. To restore, take the last base backup and replay the log to a chosen minute.
- **Tool:** pgBackRest or WAL‑G in the `db` container (or a sidecar), with `archive_mode=on`, `archive_command` set to the tool, and `archive_timeout=60` (RPO about 1 minute).
- **Storage:** an S3-compatible bucket, the same kind as the off-host dumps. Base backups weekly, WAL kept 14 days.
- **Drill:** the monthly drill restores to a timestamp instead of a dump. Keep the daily `pg_dump` as a second, independent copy.
- **Cost:** bucket storage and egress, and about a day of work, plus an alert for archiving falling behind (`pg_stat_archiver.failed_count`, `last_archived_time`).

## Web servers (KI‑132, owner decision 2026‑11‑30)

| Container | Server | Serves | Concurrency |
|---|---|---|---|
| `web` | gunicorn, gthread, `GUNICORN_WORKERS` × `GUNICORN_THREADS` (2 × 8), 120 s timeout | every HTTP path | at most workers × threads requests at once; more requests wait in the listen queue, so none fail |
| `ws` | daphne (ASGI) | `/ws/` only: agent inbox, copilot stream, hand-over | one process; each open socket costs memory, not a thread |

The HTTPS proxy routes `/ws/` to `WS_PORT` and everything else to `WEB_PORT` (deploy.md step 1).

**Measured (load-test.md, 100k listings, `web` limited to 2 CPUs, Postgres on other cores; session 42):** 2 × 8 meets both NFRs up to **100 req/s** (search p95 254 ms, REST p95 116 ms) and saturates at about 104 req/s. Above that, requests queue (p95 about 10 s) and do not fail. That is about **50 req/s per web CPU** on the NFR mix, measured on laptop cores (Apple silicon). Cloud vCPUs are often slower per core, so plan with **about 25 req/s per vCPU** until the staging run measures the real server. (Session 39's "40 req/s" was the highest rate tested, not a ceiling.) Each gunicorn worker uses about 130 MB of resident memory.

**AI chat turns hold a thread.** A web chat turn (`POST …/conversations/{id}/messages/`, streamed or not) keeps its thread for the whole model call, which is up to 8 s at p95 and 30 s at most (`AI_TIMEOUT_S`). With 16 threads, 8 turns at once leave half the capacity for everything else. The `ai_query` throttle (10/min per person) limits one person, not a crowd. The threads mostly wait on the network, so if chat traffic grows, raise `GUNICORN_THREADS` (16 or 24) before adding workers. Watch `realtron_ai_request_duration_seconds` and the web p95 together.

## Sizing a server

Everything (Postgres, Redis, web, ws, two Celery workers, beat, the monitoring stack) runs on one host (ADR‑053). Give `web` about half the CPUs; Postgres and the workers need the rest.

| Host | `GUNICORN_WORKERS` × `THREADS` | Expected capacity at the NFR mix | Celery `worker` / `worker-hr` | Postgres settings |
|---|---|---|---|---|
| 4 vCPU, 8 GB (launch) | 2 × 8 | about 50 req/s planned (100 req/s measured on 2 laptop cores; confirm on staging) | 4 / 2 (compose default) | `shared_buffers=2GB`, `effective_cache_size=6GB`, `work_mem=16MB`, `max_connections=100` |
| 8 vCPU, 16 GB | 4 × 8 | about 100 req/s planned (estimate: re-measure) | 6 / 2 | `shared_buffers=4GB`, `effective_cache_size=12GB`, `work_mem=16MB`, `max_connections=150` |
| Above that | Move Postgres to its own server (or a managed one), then run more `web` replicas behind the proxy | — | — | PgBouncer (below) |

- Workers ≈ the CPUs given to `web` (the GIL limits one process to one core). Threads cover waiting on Postgres, Redis and the model.
- **Postgres and gunicorn sizes come from `.env`** (owner decision 2026‑11‑30, ADR‑085): `PG_SHARED_BUFFERS`, `PG_EFFECTIVE_CACHE_SIZE`, `PG_WORK_MEM`, `PG_MAINTENANCE_WORK_MEM`, `PG_MAX_CONNECTIONS`, `GUNICORN_WORKERS`, `GUNICORN_THREADS`. Unset means Postgres's own defaults (`shared_buffers` 128 MB) and gunicorn 2 × 8. Before launch, set the values from the table for the chosen host, restart `db` in the deploy window, check them with `docker compose … exec db psql -U "$POSTGRES_USER" -c 'show shared_buffers'`, then run the load test again on that server (load-test.md).
- **Redis** is limited to 256 MB with `volatile-lru` (KI‑133): when full, it evicts cache entries, throttle counters and channel messages, never Celery queues. There is no Redis exporter: check `docker compose … exec redis redis-cli info memory` (`used_memory_human`, `evicted_keys`) after a busy week, and raise `--maxmemory` if keys are being evicted.
- **ClamAV** (`clamav`, KI‑058) holds its signatures in memory: about 1.2 GB in steady state, and up to about 2 GB (`mem_limit`) briefly while it reloads updated signatures. Add 2 GB to the server's memory budget. When it is down, PDFs are refused (fail closed) and nothing else is affected.
- **Scale up** when web p95 goes above 200 ms (two-thirds of the target) at peak for a week, or web CPU stays above 70 %.

## Database connections and PgBouncer

Each web thread keeps one connection for `DB_CONN_MAX_AGE` (60 s), so the counts are fixed by the sizes above:

| Who | Connections |
|---|---|
| `web`: workers × threads | 16 (2 × 8) |
| `ws`: Channels runs database work in a shared thread, `DB_CONN_MAX_AGE=0` | 1–2 |
| `worker` (prefork) + `worker-hr` + `beat` | 4 + 2 + 1 |
| Deploys (`migrate`, `check_release`), backups, `manage.py` sessions, Grafana/admin | about 5 |
| **Total at the launch size** | **about 30 of 100** |

The load test saw at most 17 connections from 2 × 8 under overload: gthread does not grow past its threads.

**PgBouncer is not needed at the launch size.** Add it when the total reaches about 80 % of `max_connections`, which happens with several `web` replicas, a separate database server shared by more hosts, or 8 × 8 and up. Use transaction pooling. Then:
- set `DB_CONN_MAX_AGE=0` everywhere and `DISABLE_SERVER_SIDE_CURSORS: True` in the database settings (server-side cursors from `.iterator()` do not survive transaction pooling; `apps/core/audit.py` and `apps/compliance/tasks.py` use them);
- run migrations and `CREATE INDEX CONCURRENTLY` migrations on a direct connection, not through PgBouncer (the checklist already asks for that);
- session-level state does not survive transaction pooling. The audit chain uses `pg_advisory_xact_lock` (`apps/core/audit.py`), which is transaction-scoped and works. Any new session-level advisory lock, `LISTEN/NOTIFY` or `SET` (not `SET LOCAL`) must go to a direct connection.

## Before launch
1. Choose the server size and set `GUNICORN_*`, the Celery concurrency and the Postgres settings above.
2. Run the load test on staging with the same size (load-test.md) and write the numbers into the load-test results table.
3. Check the RTO budget items are in place: off-host backups (KI‑127), secrets kept off the server, a monthly drill that passes, DNS TTL ≤ 300 s.
4. Write the targets and the first drill's time into the launch record.
