# Backend Remediation Log — QA engagement

Root cause and evidence per item: BUG_TRACKER.md. Every fix has a regression test in `tests/test_qa_auth_hardening.py` that fails on the old code (QA‑BE‑002: weaker evidence, see tracker).

| Date | ID | Files | Change |
|---|---|---|---|
| 2026‑12‑15 | QA‑BE‑001 | `apps/core/throttles.py` | OTP throttle keys use the serializers' phone normalisation; body fields read only from a mapping |
| 2026‑12‑15 | QA‑BE‑002 | `apps/users/services.py`, `apps/users/models.py` | OTP attempt spent and single use claimed in conditional UPDATEs; `OTPCode.MAX_ATTEMPTS` |
| 2026‑12‑15 | QA‑BE‑003 | `apps/users/views.py` | Reset‑confirm refuses deactivated accounts (403, no password change, no session) |
| 2026‑12‑15 | QA‑BE‑004 | `apps/whatsapp/views.py` | Webhook: malformed payload shape → 400 before the signature check |
| 2026‑12‑15 | QA‑BE‑005 | `apps/core/parsers.py` (new), `config/settings/base.py`, `apps/organizations/views.py` | `ObjectJSONParser`: non‑object JSON body → 400 |
| 2026‑12‑15 | QA‑BE‑006 | `requirements/base.txt` | Django 5.2.17 → 5.2.20 (9 CVEs) |
| 2026‑12‑15 | QA‑BE‑007 | `apps/core/query_params.py` | Integer params bounded to bigint; `offset` ≤ 10⁹ |
| 2026‑12‑15 | QA‑BE‑008 | `apps/core/middleware.py`, `apps/security/exception_handler.py`, `config/settings/base.py` | `NulByteMiddleware`; Django `ValidationError` → 400 |
| 2026‑12‑15 | QA‑BE‑009 | `apps/core/body.py` (new); agents, billing, campaigns, compliance, notifications, verification views; `apps/users/mfa.py` | Typed body reads (`text()`, `uuid_list()`) |
| 2026‑12‑15 | (tooling) | `scripts/qa/api_fuzz.sh`, `api_fuzz.py`, `fuzz_mint.py`, `fuzz_settings.py` | Repeatable API fuzz on a throw‑away stack |
| 2026‑12‑15 | QA‑BE‑010 | `apps/billing/stripe_service.py` | Subscription status decides the plan: active/trialing grant; canceled/unpaid/incomplete_expired/paused → trial; incomplete/past_due recorded only |
| 2026‑12‑15 | QA‑BE‑011 | `apps/billing/stripe_service.py`, `apps/billing/views.py` | Checkout activates only paid sessions; `checkout.session.async_payment_succeeded` handled |
| 2026‑12‑15 | QA‑BE‑012 | `apps/billing/gateway.py` | Safepay / bSecure payment sets a one‑month end (extends from the current end); existing expiry task lapses it |
| 2026‑12‑15 | QA‑BE‑013 | `apps/billing/stripe_service.py` | Plan from the subscription's price; an ended non‑current subscription leaves the org's plan |
| 2026‑12‑15 | QA‑BE‑014 | `apps/escrow/models.py`, `apps/payments/views.py`, `apps/payments/services.py` | `EscrowDeal.claim_lock()`: one conditional write; duplicate deliveries send nothing |
| 2026‑12‑15 | (test) | `tests/test_qa_billing.py` (new, 12 tests); `tests/test_form_masking.py` | Stripe fixture now carries `payment_status: paid`, as real sessions do |
| 2026‑12‑15 | QA‑BE‑015 | `apps/reports/exports.py` | Export right checked again at download, for the report's organization |
| 2026‑12‑15 | QA‑BE‑016 | `apps/compliance/views.py` | Compliance CSVs neutralise formulas; `no-store` |
| 2026‑12‑15 | QA‑BE‑017 | `apps/reports/tasks.py` | Monthly report PDF path gets a random part |
| 2026‑12‑15 | (CI) | `.github/workflows/e2e.yml`, `scripts/qa/api_fuzz.py` | Manual e2e workflow also runs the API fuzz; the one designed 502 is excused by name |
| 2026‑12‑15 | QA‑BE‑018 | `apps/core/private_files.py` (new); reports tasks / views; audit gateway / tasks; `apps/compliance/cloud_files.py` | Confidential PDFs private; signed links 1 h / 5 min / 30 days; no file link in "report ready"; erasure deletes private files (owner decision) |

