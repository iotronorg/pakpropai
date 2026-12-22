# Backend Test Results — QA engagement (from 2026‑12‑15)

History before this engagement: `docs/development/TESTING_STATUS.md`.

## QA session 1 — 2026‑12‑15

| Check | Command | Code | Result |
|---|---|---|---|
| Full suite (baseline) | `scripts/dev/test.sh -q -p no:cacheprovider` (Docker: PostGIS + pgvector, Redis) | clean tree `cb9d1d3`, Django 5.2.17 | **3518 passed, 1 skipped, 0 failed**, 1204 subtests (17:38) |
| `pip-audit -r requirements/prod.txt` | in the test image | Django 5.2.17 | **9 vulnerabilities, all Django** (QA‑BE‑006) |
| New regression tests | `tests/test_qa_auth_hardening.py` (18), with `test_otp_hashing`, `test_auth_password`, `test_fbg_session48`, `test_whatsapp_multitenant` | fixes | all pass; each new test class fails on the old code (QA‑BE‑002 partly, see tracker) |
| `manage.py check` | test settings | final | no issues |
| `makemigrations --check --dry-run` | | final | no changes |
| `spectacular --validate --fail-on-warn` | | final | clean; schema byte‑identical to the web app's `openapi/openapi.yaml` |
| `pip-audit` + `pip check` | | Django 5.2.20 | **no known vulnerabilities**; no broken requirements |
| Local journey | `KEEP=1 scripts/dev/e2e.sh` (daphne, Celery workers, Postgres, Redis; stub model and Meta) | final, 5.2.20 | **PASSED: 94 checks** |
| API fuzz run 1 | `scripts/qa/api_fuzz.sh` (first version, daphne) | before QA‑BE‑007…009 | ≈100 failing operations; 692 server errors (435 environment, see API_TESTING) |
| API fuzz run 2 | same, gunicorn gthread | final | 34,685 requests; **0 server errors**; 1 designed 502 |
| Web app role suite against this backend | web app `E2E_ROLES=1 …` (isolated stack, `:8011`) | final | **375/375**; backend log 0 server errors |
| Full suite (auth/fuzz fixes) | `scripts/dev/test.sh` | final, Django 5.2.20 | **3536 passed, 1 skipped, 0 failed**, 1204 subtests (18:38) |
| Billing review: new tests on the old code | `tests/test_qa_billing.py` with billing / escrow / payments code stashed | old | **10 of 12 failed** as expected (2 positive controls passed) |
| Billing + payments suites | `qt.sh` on billing, deal‑lock, escrow, payments, FBG‑170 tests | fixed | **126 passed** |
| Full suite, first try | `scripts/dev/test.sh` | fixed | 3547 passed, **1 failed**: `test_form_masking` sent a checkout session without `payment_status` (real sessions always carry it); fixture corrected, not the rule. (An earlier attempt deadlocked against a stopped run's container: environment, discarded) |
| Full suite (billing fixes) | `scripts/dev/test.sh` | billing fixes, Django 5.2.20 | 3548 passed, 1 skipped, 0 failed, 1204 subtests (18:03) |
| Reports review: new tests on the old code | `tests/test_qa_reports.py`, each fix stashed in turn | old | the 4 defect tests failed (200 instead of 403; raw formula; predictable path); 2 positive controls passed |
| Full suite (reports fixes) | `scripts/dev/test.sh` | reports fixes | 3554 passed, 1 skipped, 0 failed, 1204 subtests (18:20) |
| Private PDFs: new tests on the old code | `PrivatePdfTest`, change stashed | old | **7/7 failed** |
| Schema | `spectacular --validate --fail-on-warn`, compared with the web client's copy | private PDFs | clean; **byte‑identical** |
| Full suite (private PDFs) | `scripts/dev/test.sh` | private PDFs (QA‑BE‑018) | 3561 passed, 1 skipped, 0 failed, 1204 subtests (17:13) |
| Audit PDF (QA‑BE‑019) reproduced before the fix | probe with `DEBUG` off | old | signed in: 302 → `/media/audits/…` → **404**; WhatsApp tap: **401** |
| QA‑BE‑019 / ‑020 new tests on the old code | `AuditPdfReachableTest`, `PrivateClientMediaTest` | old | **3/3** and **3/3 failed** |
| Schema | `spectacular --validate --fail-on-warn`; web copy and generated client updated | QA‑BE‑019 | clean; web `api:check` matches (1009 files) |
| **Full suite (final)** | `scripts/dev/test.sh` | QA‑BE‑019, ‑020 | **3567 passed, 1 skipped, 0 failed**, 1204 subtests (17:49) |
| New CI steps run locally (`KEEP=1 scripts/dev/e2e.sh`, `scripts/qa/api_fuzz.sh`, removal) | as in `.github/workflows/e2e.yml` | reports fixes | journey **94/94**; fuzz 467 operations × 4 roles, **0 failing, 0 server errors**, exit 0; stack removed. Not run on GitHub Actions |


## Not run

- AI live evals (no model key), real Meta / Stripe / storage / email / push (no credentials), staging deploy and `check_release --strict` (no server), backend load test on the target host. All owner‑side (PRODUCTION_READINESS_STATUS).
| After QA‑BE‑021…026 (verification, admin sub‑role sweep) | **3583 passed, 1 skipped, 0 failed** (23 min, under `caffeinate -i`). An intermediate run had 2 failures: old tests in `test_agent_dashboard.py` used a no‑role admin for agent figures; fixed to an ops admin (the rule stays). Schema identical to the web copy. New tests fail on old code (each checked with the old file restored). |
| After QA‑BE‑027 (2026‑12‑16, in‑organization roles) | **3586 passed, 1 skipped, 0 failed** (18 min). First run: 1 failure, a viewer expectation 403 → 404 (stricter, consistent); updated. Schema identical. New tests fail on old code. |
| After QA‑BE‑028 (2026‑12‑16, log masking) | **3592 passed, 1 skipped, 0 failed** (23 min). `check --deploy` on production settings: no issues. |
| Journey + API fuzz after QA‑BE‑019…028 (2026‑12‑16, as CI runs them) | journey **94/94 passed**; fuzz **0 failing operations, 0 server errors**; stack removed. Frontend tsc, lint, `api:check` (1009 files) pass. |
| Session 3 first full run (2026‑12‑16, QA‑BE‑029 in) | **13 failed, 3590 passed**: 12 file tests failed because the test settings had read the owner's new `.env` (Cloudinary storage selected: QA‑BE‑032); 1 was QA‑BE‑029's (a KI‑083 test built the room without a viewer). Both fixed. |
| After QA‑BE‑029…032 (2026‑12‑16) | **3612 passed, 1 skipped, 0 failed** (19 min, `caffeinate -i`). New tests: `test_qa_websocket.py` 11, `test_qa_agent_admin.py` 5, `test_qa_inventory_push.py` 4; on old code 8 + 3 + 4 failed (controls passed). Schema validates and is byte‑identical to the web copy. Journey **94/94**; API fuzz **0 failing operations, 0 server errors**; stack removed. |
| Session 4: new tests on old code (2026‑12‑16) | `tests/test_qa_background_jobs.py` with the session's files from HEAD | old | 11 of 14 failed (3 positive controls passed); QA‑BE‑036 block test failed (the named victim was blocked). Old Sentry settings shown in a container to send `phone` and message text as frame locals |
| After QA‑BE‑033…036 (2026‑12‑16) | **3630 passed, 1 skipped, 0 failed**, 1204 subtests (17 min, `caffeinate -i`). Journey **94/94**; API fuzz **0 failing operations, 0 server errors**; stack removed. `spectacular --validate --fail-on-warn` clean, schema **byte‑identical** to the web copy. Production settings load with `NUM_PROXIES` 1. One earlier full run was stopped after 4 minutes (started before the last edits; discarded) |
| Session 5: new tests on old code (2026‑12‑16) | `test_qa_session_refresh.py` (old view), `test_qa_auth_block.py` (old handler), `test_qa_admin_login.py` (old form + constants) | old | 2 of 7, 6 of 8 and 4 of 5 failed; every control passed. API‑key control added after the fix (passes) |
| Session 5 first full run | `scripts/dev/test.sh` | QA‑BE‑037…039 | **1 failed, 3650 passed**: `test_error_envelope` asserted that a signed‑out 401 feeds the address block, the behaviour QA‑BE‑038 removes; updated (signed‑out 401 not counted, forged token counted). An earlier run was ruined by a second test run started against the same test database (environment, discarded) |
| **After QA‑BE‑037…039 (2026‑12‑16)** | `scripts/dev/test.sh` under `caffeinate -i` | final | **3651 passed, 1 skipped, 0 failed**, 1204 subtests (18 min). `spectacular --validate --fail-on-warn` exit 0, schema **byte‑identical** to the web copy. Journey **94/94**; API fuzz 1868 jobs, **0 failing operations, 0 server errors**; stack removed |
| Session 6: new tests on old code (2026‑12‑16) | `test_qa_threat_detection.py` (old detector), `test_qa_cache_headers.py` (no middleware) | old | 5 of 7 and 2 of 3 failed (403 on ordinary text and a `;` password; empty `Cache-Control`); every control passed |
| Session 6 targeted runs | detector, pentest, search, analytics, MFA, auth‑block, error‑envelope tests | QA‑BE‑040 | first: 1 old assertion (`test_mfa`: bare `;` / `--` as attacks) updated; 1 genuine miss (`') OR ('1'='1`, from `test_security_pentest`) fixed in the rule; then 115 passed |
| After QA‑BE‑040 (2026‑12‑16) | `scripts/dev/test.sh` under `caffeinate -i` | intermediate | **3658 passed, 1 skipped, 0 failed** (18 min) |
| **After QA‑BE‑040…041 (2026‑12‑16)** | `scripts/dev/test.sh` under `caffeinate -i` | final | **3661 passed, 1 skipped, 0 failed**, 1204 subtests (26 min). `spectacular --validate --fail-on-warn` exit 0, schema **byte‑identical** to the web copy. Journey **94/94**; API fuzz 1868 jobs, **0 failing operations, 0 server errors**; live check on the journey server: `auth/me` 401 `private, no-store`, `markets/` `public, max-age=3600`; stack removed |
| Session 7: resilience drill (2026‑12‑16, isolated `pakpropai-e2e` stack) | Redis stop/start, Postgres stop/start, journey 65 s after each; lost report (worker stopped, Redis SIGKILL) | old + new | `/health/` and API 500/503 while down, 200 within 1 s of return; workers reconnect by themselves; journey **94/94** after each; lost report still `pending` after 45 s, sweep re‑queued it and it ran once (`failed` at the upload: no Cloudinary key in e2e) |
| Session 7: new tests on old code | `test_qa_redrive.py` (old report / campaign / verification tasks, views, settings), `test_qa_health.py` (old view, throttles, settings) | old | **13 of 13** failed (duplicate report delivery: `2 != 1` uploads); 3 of 4 failed, the fail‑closed control passed |
| Session 7 live check, QA‑BE‑044 | e2e stack, Redis stopped; 45 probes in a burst | new | `503 degraded` naming `redis`, `celery_broker` (was 500); 45 × 200 (old limit: 429 after 30) |
| Session 7 intermediate full run | `scripts/dev/test.sh` (started before the certificate sweep) | intermediate | **3675 passed, 1 skipped, 0 failed** (18 min) |
| **After QA‑BE‑043…044 (2026‑12‑16)** | `scripts/dev/test.sh` under `caffeinate -i` | final | **3678 passed, 1 skipped, 0 failed**, 1204 subtests (26 min). `spectacular --validate --fail-on-warn` exit 0, schema **byte‑identical** to the web copy. Bandit (CI step, clean container) **0 medium/high**. `test_runbooks.py` 14 passed (new runbook). Fresh journey **94/94**; API fuzz 1868 jobs, **0 failing operations, 0 server errors**; stack removed |

### Session 8 (2026‑12‑22)
| Run | Result |
|---|---|
| Baseline at `9f39ce8` | 3849 passed, 1 skipped, 0 failed |
| New tests on old code | both races failed (3 of 4 `IntegrityError`; 4 of 4 took 1 seat); 1 of the 2 wall‑clock cases failed (slow headers); overlay read `.env` |
| **Final code (QA‑BE‑045…048, 050)** | **3861 passed, 1 skipped, 0 failed**; journey 94/94; fuzz 1912 jobs, 0 failing, 0 server errors; role suite 375/375; no missing migration |

### Session 9 (2026‑12‑22)
| Run | Result |
|---|---|
| New tests on old code | consent, both races, both worker‑queue cases, the query count and all four list orders failed |
| Worker drill, real Celery | other organization waited 7.0 s before, 0.0 s after |
| After QA‑BE‑051…053 | 3871 passed, 1 skipped, 0 failed |
| **Final code (QA‑BE‑051…055)** | **3873 passed, 1 skipped, 0 failed**; journey 94/94; fuzz 1912 jobs, 0 failing, 0 server errors; role suite 375/375; no missing migration |

### Session 10 (2026‑12‑22)
| Run | Result |
|---|---|
| New tests on old code | payments, going live, verification, Meta version: 8 of 9 failed (the ninth guards existing behaviour); lists: 6 failed |
| List scan with more data | 7 lists grew with their rows before, 0 after |
| **Final code (QA‑BE‑056…060)** | **3890 passed, 1 skipped, 0 failed**; journey 94/94; fuzz 1912 jobs, 0 failing, 0 server errors; role suite 375/375; schema same as the web copy; no missing migration; Bandit 0 medium/high (run just before the last list fix) |

### Session 11 (2026‑12‑22)
| Run | Result |
|---|---|
| New tests on old code | former members 7 of 9 written then failed (one only through a mistake in the test); media: 5 passed, the rest failed; sends 4 of 5 failed (the fifth guards existing behaviour) |
| **Final code (QA‑BE‑061…067)** | **3920 passed, 1 skipped, 0 failed**; journey 94/94 and fuzz 1912 jobs, 0 failing, 0 server errors (both started just before the last small change to `resend.py`); role suite 375/375; schema same as the web copy; no missing migration; Bandit 0 medium/high; `pip-audit` 1 (QA‑BE‑049) |

Faster full run: split the test files over 6 pytest containers, each with its own database name and its own Redis (shared Redis or database breaks both runs): 4–5 min instead of 17–26.
