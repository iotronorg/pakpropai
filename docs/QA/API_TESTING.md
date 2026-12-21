# API Testing — QA engagement (from 2026‑12‑15)

## Coverage that already existed (re‑run this engagement)

| Layer | What | Where |
|---|---|---|
| Endpoint permission matrix | 427 endpoint × method pairs, every role | backend suite (`tests/test_permission_matrix.py`) |
| Contract | Generated schema byte‑identical to the web app's `openapi/openapi.yaml`; web client regenerated from it (`npm run api:check`) | `manage.py spectacular --validate --fail-on-warn` |
| Journey | 94 checks: sign‑up, search, enquiry, AI chat, WhatsApp search, viewing book/move/cancel with confirmation, on real daphne + Celery + Postgres + Redis, stub model and Meta | `scripts/dev/e2e.sh` |
| Browser ↔ real backend | Role suite (18 roles: sign‑in landing, allowed pages, refusals, tenant header) | web app `tests/roles`, `E2E_ROLES=1` |

## Added: API fuzzing (`scripts/qa/api_fuzz.sh`)

Every operation of the schema the code generates (467), as anonymous, client, organization owner and super admin. Per operation: random/odd path ids (`uuid4`, `0`, `abc`, 20 digits); each query parameter with `nan`, `inf`, `-1`, `1e400`, 23 digits, `abc`, quotes, NUL, `[]`, `{}`, an impossible date, Arabic‑Indic digits; bodies `[]`, `"x"`, `null`, `{}`, `{"_":1}`; each body field (first 15) with NUL, a 23‑digit number, `[]`, `{"x":1}`. Expectation: never a 5xx.

```bash
KEEP=1 scripts/dev/e2e.sh        # throw-away stack, no published ports
scripts/qa/api_fuzz.sh           # exit 1 on any 5xx
```

| Run | Code | Server | Requests | 5xx operations | Server errors in log |
|---|---|---|---|---|---|
| 1 (2026‑12‑15) | before QA‑BE‑007…009 | daphne | ~35,000 | ≈100 operations | 692 (435 were DB connection exhaustion from ASGI, see BUG_TRACKER "Not defects") |
| 2 (2026‑12‑15) | after QA‑BE‑001…009 | gunicorn gthread (as production) | 34,685 | 1 (`whatsapp/config/test-message/` 502 by design) | **0** |

Run 2 status mix: 400 × 10,136 · 404 × 7,934 · 401 × 7,301 · 403 × 6,454 · 200 × 2,827 · 201 × 16 · 204 × 6 · 429 × 6 · 502 × 5.

## Not covered

- Live providers (Meta, Stripe, model, storage, email, push, maps): no credentials (owner: "decide later").
- Staging over HTTPS behind the real proxy: no server yet (PROD‑ENV‑001).
