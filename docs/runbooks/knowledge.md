# Knowledge answers (`get_market_info`)

The assistant answers "how does it work here?" questions (taxes, fees, transfer process, documents) from cited passages in `ai_knowledge_chunks` (T‑4040c, ADR‑080). Listings are never answered from here.

## What runs by itself
- **Every deploy** re-ingests the market packs (`apps/markets/<cc>/knowledge.py`) after the release check. Unchanged passages cost nothing. If it fails, the deploy prints `WARNING knowledge refresh failed` and carries on.
- **Without the embedding provider** (no Gemini key, an outage), passages are stored without vectors and the tool uses full-text search alone. The answer still carries citations, but may match less well.

## Commands
Run these in the `migrate` service: `docker compose -p realtron --env-file .env -f docker/docker-compose.prod.yml run --rm --no-deps migrate python manage.py …`.

| Task | Command |
|---|---|
| Refresh the market packs, with review dates | `ingest_knowledge --market-packs --effective-date 2026-07-01 --review-by 2027-06-30` |
| Fill vectors stored during an outage | `ingest_knowledge --embed-pending` |
| Load an organization's FAQ (markdown) | `ingest_knowledge --file /data/faq.md --market PK --source org-faq --title "Agency FAQ" --org <org uuid> --language en` |
| Replace a source | Run the same command with the new text: changed passages are re-embedded, and passages past the new end are deleted |

**Org admins manage their own knowledge** through `/api/v1/ai/knowledge/` (ADR‑081): Markdown or text, list, view passages and delete. They do not need an operator. Uploads are embedded by a Celery task on the default queue. If the provider is down, the passages stay text-searchable and the task retries for about 25 minutes; after that, run `--embed-pending`. Limits are `KNOWLEDGE_ORG_MAX_CHARS`, `KNOWLEDGE_ORG_MAX_SOURCES`, `KNOWLEDGE_ORG_MAX_PASSAGES` and `KNOWLEDGE_UPLOAD_RATE`. Every change is in the audit trail as `ai.knowledge_saved` or `ai.knowledge_deleted`.

Org knowledge for an organization whose data lives on a configured regional cluster is refused (the API answers 409 `knowledge_region_unsupported`), because the corpus is on the primary database (ADR‑080, KI‑138).

## Checks
- **Passages and vectors per market:** `SELECT market, count(*), count(embedding) FROM ai_knowledge_chunks GROUP BY 1`. The two counts should match. If they don't, run `--embed-pending`.
- **The assistant says it has no information on a topic that is in a pack:** check that the topic is in the pack, then lower the match strictness by raising `KNOWLEDGE_MAX_DISTANCE` (default 0.55) in `.env` and redeploy. Raising it lets less related passages through.
- **Passages marked possibly outdated:** their `review_by` date has passed. Ask the market's content owner to review the pack (KI‑137), then re-ingest with new dates.
- **Turning it off:** set `feature_market_knowledge` to `false` in the admin (SystemConfig). The tool disappears from the assistant at once.
