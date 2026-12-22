# Backend QA Bug Tracker (QA engagement, from 2026‑12‑15)

IDs `QA-BE-nnn`. Older defects stay in `docs/development/KNOWN_ISSUES.md` (KI‑nnn). Statuses: NOT STARTED · IN PROGRESS · BLOCKED · FIXED — PENDING VERIFICATION · VERIFIED · ACCEPTED RISK · NOT APPLICABLE. VERIFIED means the regression test passed on the new code, failed on the old code, and the full suite passed with the fix in place.

Regression tests: `tests/test_qa_auth_hardening.py` unless stated.

---

### QA‑BE‑001 — OTP limits bypassed by reformatting the phone number; list body crashed throttles
- **Severity:** P2 (security: anti‑automation, ASVS V2.2.1 / V11) · **Module:** `apps/core/throttles.py`
- **Root cause:** `OtpSendThrottle` and `OtpDailyThrottle` built their cache key from the raw `request.data['phone']`. The serializers normalise the number afterwards (strip spaces and dashes, add `+`), so `+923001234567`, `923001234567`, `+92 300 1234567` and `+92-300-1234567` are one account but four separate limits. Throttles run before validation, and `request.data.get()` on a JSON list raised `AttributeError`: an unauthenticated 500 on `otp/send`, `otp/verify`, `login`, `password/reset/*`.
- **Fix:** `otp_phone()` normalises exactly like the serializers; `_field()` reads a body field only when the body is a mapping and the value is text. `LoginAccountThrottle` uses the same helper.
- **Tests:** `OtpThrottleKeyTest` (3). On the old code: 4th variant answered 200 (expected 429); list body → 500.
- **Status:** VERIFIED (full suite 3536 passed, 0 failed, 2026‑12‑15)

### QA‑BE‑002 — OTP attempt limit could be exceeded by parallel guesses
- **Severity:** P2 (security: brute force of a 6‑digit code) · **Module:** `apps/users/services.py` `OTPService.verify`, `apps/users/models.py`
- **Root cause:** `verify()` read the row, checked `attempts < 5` in Python, compared the code, then incremented `attempts` with `F()`. N concurrent requests all read the same `attempts` and all got a guess: the limit only held for sequential requests. Single use had the same read‑then‑write shape (`otp.save(is_used=True)`), so two requests with the right code could both sign in.
- **Fix:** each check first spends an attempt in one conditional `UPDATE … WHERE is_used = false AND attempts < MAX_ATTEMPTS AND expires_at > now()`; zero rows updated → refused. Marking used is a conditional `UPDATE … WHERE is_used = false`. `OTPCode.MAX_ATTEMPTS = 5` replaces the literal.
- **Tests:** `OtpAttemptRaceTest` (3); the stale‑read test simulates the race (a request that read the row before the fifth wrong guess). Evidence on old code is weaker: those tests error on the missing `MAX_ATTEMPTS` constant rather than on the race itself.
- **Status:** VERIFIED on the new code (full suite 3536 passed). Old‑code evidence partial: the race is simulated (stale read), not reproduced with real parallel requests

### QA‑BE‑003 — Password reset signed in a deactivated account
- **Severity:** P3 · **Module:** `apps/users/views.py` `PasswordResetConfirmView`
- **Root cause:** password and OTP sign‑in refuse inactive accounts with 403; reset‑confirm set the new password and called `login_response()` without the check, creating a session row and cookies (later requests were refused by the JWT authenticator, but the session and the password change happened).
- **Fix:** after the code is verified, an inactive account gets 403 `auth.account_deactivated`; the password is not changed and no tokens are issued.
- **Tests:** `PasswordResetDeactivatedTest`. Old code: 200 with cookies.
- **Status:** VERIFIED (full suite 3536 passed, 0 failed; fuzz run 2: 0 server errors)

### QA‑BE‑004 — Unsigned junk on the WhatsApp webhook answered 500
- **Severity:** P3 (availability / alert noise; public endpoint) · **Module:** `apps/whatsapp/views.py` `WhatsAppWebhookView.post`
- **Root cause:** the payload is parsed before the signature check (to find the org's secret) and assumed Meta's shape. `[]`, `{"entry": "x"}` and similar raised `AttributeError`/`TypeError` → 500 and an error report per request, for anyone on the internet.
- **Fix:** shape errors while reading `phone_number_id`s → 400 `bad_payload` (counted in `webhook_events_total`). Well‑formed unsigned payloads still get 403.
- **Tests:** `WebhookShapeTest` (2). Old code: `AttributeError`.
- **Status:** VERIFIED (full suite 3536 passed, 0 failed; fuzz run 2: 0 server errors)

### QA‑BE‑005 — Non‑object JSON bodies crashed views (86 raw `request.data` reads)
- **Severity:** P3 · **Module:** `apps/core/parsers.py` (new), `config/settings/base.py`, `apps/organizations/views.py`
- **Root cause:** 86 places read `request.data.get(...)`/`request.data[...]` before or without a serializer. A JSON list, string, number or `null` body raised `AttributeError` → 500 (e.g. public `POST /public/referral/convert/`).
- **Fix:** `ObjectJSONParser` (default JSON parser, and the three org views that list parsers explicitly) refuses any non‑object JSON body with 400 before view code runs. No operation in `openapi.yaml` takes a non‑object body (checked: 0 of all request bodies), so no client is affected; the schema is unchanged (same media type).
- **Tests:** `ObjectBodyTest` (2). Old code: `AttributeError` on the referral endpoint.
- **Status:** VERIFIED (full suite 3536 passed, 0 failed; fuzz run 2: 0 server errors)

### QA‑BE‑006 — Django 5.2.17 has 9 published vulnerabilities
- **Severity:** P1 (framework CVEs; `pip-audit -r requirements/prod.txt`) · **Module:** `requirements/base.txt`
- **Finding:** CVE‑2026‑111211, ‑111362 (fixed 5.2.19); CVE‑2026‑132092, ‑132809, ‑115868, ‑127929, ‑124827, ‑119642, ‑125673 (fixed 5.2.20).
- **Fix:** pin `Django==5.2.20` (latest 5.2 LTS patch; security releases only, no API change within 5.2.x).
- **Status:** VERIFIED (`pip-audit`: no known vulnerabilities; `pip check` clean; full suite and e2e journey 94/94 on 5.2.20)

### QA‑BE‑007 — Integer query parameters beyond bigint answered 500
- **Severity:** P3 · **Module:** `apps/core/query_params.py`
- **Root cause:** `int_param()` had no absolute bound, and `limit_offset()` none on `offset`. `?offset=99999999999999999999` reached SQL `OFFSET` → `DataError: bigint out of range` (Django guards filter lookups against overflow, not slices). Every list using the helper was affected (notifications, enquiry messages, audit, compliance, AI ops, billing admin, contacts).
- **Fix:** values beyond ±(2⁶³−1) → 400 `Too large.`; `offset` capped at 10⁹ (400 above).
- **Tests:** `HugeIntegerParamTest` (2). Old code: `NumericValueOutOfRange: bigint out of range`.
- **Status:** VERIFIED (full suite 3536 passed, 0 failed; fuzz run 2: 0 server errors)

### QA‑BE‑008 — NUL characters and invalid UUIDs in client input answered 500 (found by API fuzzing)
- **Severity:** P3 · **Modules:** `apps/core/middleware.py` (`NulByteMiddleware`, new), `apps/security/exception_handler.py`, `config/settings/base.py`
- **Root cause:** (a) Postgres text and jsonb cannot hold NUL. A `\x00` in a query parameter, or `\u0000` in a JSON body, reached a filter or a save → `DataError` on **33 endpoints** (incl. public listing search and `/public/verify/`) and 4 jsonb writes. (b) A malformed UUID in a filter or id (`?deal_id=abc`) raised Django's `ValidationError`, which DRF's handler does not translate → 500 at 8 sites (payments return, appointments, verification documents, campaigns progress/send, notification and verification id lists).
- **Fix:** (a) middleware right after the error envelope refuses NUL in the path, query string or a JSON body (an escaped `\u0000` is decided on the parsed value, so a literal backslash‑u0000 in text stays valid) → 400. (b) the API exception handler turns Django `ValidationError` into DRF's (400, field messages).
- **Tests:** `FuzzFindingsTest.test_nul_in_query_path_and_json`, `.test_invalid_uuid_filter`. Old code: `DataError … NUL (0x00)`, `ValidationError: “abc” is not a valid UUID`.
- **Status:** VERIFIED (full suite 3536 passed, 0 failed; fuzz run 2: 0 server errors)

### QA‑BE‑009 — Wrong‑typed JSON fields crashed views without serializers (found by API fuzzing)
- **Severity:** P3 · **Modules:** `apps/core/body.py` (new: `text()`, `uuid_list()`); `agents/views.py` (availability, Companies House `agent_id`), `billing/views.py` (checkout `plan`), `campaigns/public_views.py` (referral convert, public), `compliance/views.py` (RTBF initiate, sanctions add), `notifications/views.py` (mark‑read `ids`), `verification/views.py` (fraud check, bulk reject), `users/mfa.py` (`read_challenge` with a non‑text `mfa_token`)
- **Root cause:** `.strip()` on numbers, lists and objects; `x in set` with an unhashable dict; `id__in=1`; `signing.loads(1)`. Each a 500 for a malformed but otherwise harmless request.
- **Fix:** typed reads → 400 with the field name; `agent_id` must be an integer id.
- **Tests:** `FuzzFindingsTest.test_wrong_types_in_body`, `.test_valid_ids_still_mark_read`, `.test_body_helpers`. Old code: `TypeError: 'int' object is not iterable`, `AttributeError: … 'strip'`.
- **Status:** VERIFIED (full suite 3536 passed, 0 failed; fuzz run 2: 0 server errors)

### QA‑BE‑010 — Stripe subscriptions granted the paid plan whatever their status
- **Severity:** P1 (revenue: paid limits without payment) · **Module:** `apps/billing/stripe_service.py`
- **Root cause:** `handle_subscription_updated` called `_activate_plan` for every `customer.subscription.created/updated` event and wrote `org.plan` from the metadata, whatever `status` said. A subscription whose first payment fails is created `incomplete` and the org got the plan at once. When Stripe gave up (`incomplete_expired`) or dunning ended (`unpaid`), the next event re‑granted the plan instead of removing it; only `customer.subscription.deleted` downgraded.
- **Fix:** `active` / `trialing` grant the plan; `canceled`, `unpaid`, `incomplete_expired`, `paused` return the org to trial; others (`incomplete`, `past_due`) only record the status and keep the current plan (past_due: Stripe is still retrying, as before).
- **Tests:** `tests/test_qa_billing.py::StripeStatusTest` (`incomplete` does not grant; each ending state downgrades; `past_due` keeps). Old code: org on `professional` after `incomplete`; still `professional` after `incomplete_expired`.
- **Status:** VERIFIED (full suite 3548 passed, 1 skipped, 0 failed, 2026‑12‑15)

### QA‑BE‑011 — Stripe Checkout started the plan before the payment cleared
- **Severity:** P2 · **Modules:** `apps/billing/stripe_service.py`, `apps/billing/views.py`
- **Root cause:** `checkout.session.completed` activated the plan without checking `payment_status`. Delayed methods (bank debits) complete the session `unpaid` and pay later; a failed debit left the plan on. The later `checkout.session.async_payment_succeeded` was not handled.
- **Fix:** activate only when `payment_status` is `paid` or `no_payment_required`; handle `async_payment_succeeded` the same way. The plan must also be a known plan (it defaulted to `basic`).
- **Tests:** `StripeCheckoutPaymentTest` (3). Old code: `unpaid` session gave `basic`; the async event was ignored.
- **Status:** VERIFIED (full suite 3548 passed, 0 failed)
- **Owner decision 2026‑12‑15:** cards only at launch, so no dashboard change. If bank debits are added later, subscribe the webhook to `checkout.session.async_payment_succeeded` (the code handles it).

### QA‑BE‑012 — A Safepay / bSecure payment bought a plan that never ended
- **Severity:** P2 (revenue) · **Module:** `apps/billing/gateway.py`
- **Root cause:** `activate_from_order` set the plan with no `current_period_end`. The checkout sells "RealTron AI — Plan (monthly)" as a one‑off payment, and `expire_manual_plans` only lapses plans with an end date, so one payment kept the plan forever.
- **Fix:** each payment sets the end one month on (from the current end when the org pays early, so paid days are not lost); the existing expiry task returns the org to trial after `MANUAL_PLAN_GRACE_DAYS`, like an invoice‑paid plan.
- **Tests:** `GatewayMonthTest` (2). Old code: `current_period_end` None; nothing expired.
- **Status:** VERIFIED (full suite 3548 passed, 0 failed)
- **Note for the owner:** orgs that paid by Safepay / bSecure before this fix have no end date and keep their plan; a one‑off data fix (set an end date) is a business decision. None exist in a fresh production DB (release plan 2026‑12‑12).

### QA‑BE‑013 — Plan read from checkout metadata; an old subscription ending downgraded a paying org
- **Severity:** P2 · **Module:** `apps/billing/stripe_service.py`
- **Root cause:** (a) the plan came from the metadata written at checkout, so a plan change in the Stripe Customer Portal (which changes the price, not the metadata) never reached the org: an enterprise‑to‑basic downgrade kept enterprise limits. (b) Every `customer.subscription.deleted` downgraded the org, including one for an older subscription (e.g. an abandoned checkout expiring) while the org paid for a newer one.
- **Fix:** the plan is the one whose configured `STRIPE_PRICE_*` matches the subscription's price, else the metadata; an ending event for a subscription that is not the org's current one is ignored.
- **Tests:** `StripeStatusTest.test_plan_follows_the_price_after_a_portal_change`, `.test_older_subscription_ending_leaves_the_current_one`.
- **Status:** VERIFIED (full suite 3548 passed, 0 failed)

### QA‑BE‑014 — Concurrent payment deliveries locked a deal twice and messaged twice
- **Severity:** P3 (duplicate real WhatsApp messages; lock window restarted) · **Modules:** `apps/escrow/models.py`, `apps/payments/views.py`, `apps/payments/services.py`
- **Root cause:** each deal‑lock webhook read `status == INITIATED`, then locked in a separate write. Stripe sends `checkout.session.completed` and `payment_intent.succeeded` for one payment, both handled, often within milliseconds; both could pass the check.
- **Fix:** `EscrowDeal.claim_lock()` locks with one conditional update (`WHERE status='initiated'`); the losing delivery answers `activated: false` (`duplicate`) and sends nothing. Used by the Safepay, bSecure and Stripe deal‑lock webhooks and `PaymentService.handle_webhook`.
- **Tests:** `DealLockRaceTest` (2). Old code: the second delivery answered `activated: true`.
- **Status:** VERIFIED (full suite 3548 passed, 0 failed)

### QA‑BE‑015 — Removed or demoted admins kept downloading the organization's live lead export
- **Severity:** P2 (authorization, ASVS V8.2 / V8.3: access checked at each use) · **Module:** `apps/reports/exports.py`
- **Root cause:** `leads_csv` / `listings_csv` are built from live data when downloaded, but the owner/admin rule ran only when the report was created; the download checked only that the same user asked. Report rows never expire, so an admin removed from the organization (or made an agent) could keep downloading its current leads, names and phone numbers included, with an old report id.
- **Fix:** the download applies the creation rule again, for the report's own organization (as if selected by `X-Organization-ID`, so a member of several organizations is not refused because another one is active). Refused → 403 `permission_denied`.
- **Tests:** `tests/test_qa_reports.py::ExportRightCheckedAtDownloadTest` (4). Old code: removed / demoted admin got 200 and the CSV.
- **Status:** VERIFIED (full suite 3554 passed, 1 skipped, 0 failed)

### QA‑BE‑016 — Compliance CSV exports wrote spreadsheet formulas as they were
- **Severity:** P3 (CSV / formula injection, ASVS V1.2.10) · **Module:** `apps/compliance/views.py`
- **Root cause:** `compliance/screenings/export/` and `compliance/privacy-audit/export/` wrote cells raw. The screened name is the buyer's own profile name, so a buyer named `=HYPERLINK(...)` ran a formula in the compliance officer's spreadsheet. The organization exports already neutralised this (FBG‑143).
- **Fix:** the same `_safe()` for every cell (numbers, dates and phone numbers unchanged); `Cache-Control: private, no-store` as on the other personal‑data exports.
- **Tests:** `ComplianceCsvFormulaTest`. Old code: `=HYPERLINK(...)` written as is.
- **Status:** VERIFIED (full suite 3554 passed)

### QA‑BE‑017 — Monthly report PDFs at a URL anyone who knew the organization id could build
- **Severity:** P2 (confidential business data, ASVS V8 / V13) · **Module:** `apps/reports/tasks.py`
- **Root cause:** report PDFs are public at their Cloudinary URL (the existing design, as for audit PDFs, which use an unguessable path). Monthly reports were stored at `monthly_reports/{org id}/{month}`: every member, past or present, knows the organization id and the cloud name is in every photo URL, so any month's figures and named top agents could be read without signing in.
- **Fix:** a random part in the path, like audits: `monthly_reports/{org}/{uuid}/{month}`.
- **Tests:** `MonthlyReportUrlTest` (upload arguments; the upload itself is not exercised: no Cloudinary credentials). Old code: the predictable path.
- **Status:** VERIFIED (code); live upload not run (INT‑PRV‑001)
- **Owner decision 2026‑12‑15: private files with signed, expiring links** (implemented as QA‑BE‑018).

### QA‑BE‑018 — Confidential PDFs public for ever; links pasted into WhatsApp (owner decision)
- **Severity:** P2 (ASVS V8 / V13: access to confidential files not checked at use) · **Modules:** `apps/core/private_files.py` (new), `apps/reports/tasks.py`, `apps/reports/views.py`, `apps/audit/gateway.py`, `apps/audit/tasks.py`, `apps/compliance/cloud_files.py`
- **Before:** report, monthly report and property‑audit PDFs were public at their URL without expiry; the "report ready" message carried the URL; the audit fallback message promised "valid for 30 days" but the link never expired. Anyone who once had a link kept the file.
- **Now:** uploaded with Cloudinary `type='authenticated'` (the stored URL opens nothing). The API gives each reader a signed download link: 1 h in report lists (status, mine, monthly), 5 min behind `reports/{id}/download/` and for the server's own fetch, 30 days in the audit WhatsApp fallback (the message's promise is now true). The "report ready" message says to open Reports and links to the page, not the file. Erasure recognises private URLs and deletes them with their type. Files stored before stay readable as they were. Trust certificates stay public (their QR code must open for anyone). The API shape is unchanged; the web app needs no change.
- **Tests:** `tests/test_qa_reports.py::PrivatePdfTest` (7). Old code: all 7 failed (stored URL handed out, link in the message, erasure ignored private URLs, no expiry, public upload).
- **Status:** FIXED — PENDING VERIFICATION until a live Cloudinary upload and download is run (INT‑PRV‑001; key pending). Code verified with the SDK's own signing, offline.

### QA‑BE‑019 — A property audit's PDF could not be opened in production
- **Severity:** P2 (advertised feature broken; found reviewing file storage) · **Modules:** `apps/ai/tools.py`, `apps/audit/views.py`, `apps/audit/openapi.py`
- **Root cause:** the live audit path (the AI tool; `generate_audit_pdf_task` is never called) wrote the PDF to the local disk and replied on WhatsApp with a link to `audit/download/{id}/`. That endpoint needs the app's sign‑in, so a tap from WhatsApp got 401; signed in, it redirected to `/media/audits/…`, which production does not serve (only `DEBUG` does) → 404. With Cloudinary as default storage the recorded name was never uploaded either.
- **Fix:** the tool stores the PDF privately at Cloudinary and replies with a signed link valid 30 days (owner decision); without Cloudinary (development) it saves to the default storage. `audit/download/{id}/` answers the file itself (200 `application/pdf`, `no-store`; 502 `audit.pdf_unavailable` if the store cannot be read), so it works when opened as a link and by script, without a redirect to another origin. Schema and web client regenerated (only `auditDownloadPdf` typing changed; not used by a screen).
- **Tests:** `tests/test_qa_reports.py::AuditPdfReachableTest` (3); `test_fbg_session50.AuditDownloadTest.test_file_when_pdf` now asserts the file (was: a 302 to the unserved URL). Old code: 302 / 404, and the reply linked the signed‑in endpoint.
- **Status:** VERIFIED for the production failure (full suite 3567 passed, 0 failed); the live Cloudinary upload is checked with QA‑BE‑018

### QA‑BE‑020 — Client WhatsApp media archived at public URLs (owner decision)
- **Severity:** P2 (personal data: clients send ID cards, deeds) · **Modules:** `apps/whatsapp/media_services.py`, `apps/whatsapp/views.py`, `apps/core/private_files.py`
- **Before:** photos, voice notes and documents were copied to `wa-media/{Meta media id}` with public delivery, no expiry.
- **Now:** uploaded private; the staff thread API (`whatsapp/history/{id}/`) returns a 1‑hour signed link; images and audio are signed with their format. Erasure deletes them (QA‑BE‑018 parser). No screen shows these links today.
- **Tests:** `PrivateClientMediaTest` (3). Old code: public upload; stored URL returned; no format.
- **Status:** FIXED — PENDING VERIFICATION until the live Cloudinary check (code: full suite 3567 passed, 0 failed)

### QA‑BE‑021 — The public trust certificate printed a reviewer's phone number
- **Severity:** P3 (personal data on a public, permanent document) · **Module:** `apps/verification/certificate.py`
- **Root cause:** "Reviewed By" was `reviewer.name or reviewer.phone`; a staff reviewer with no display name had their phone number printed on a certificate anyone can open through its QR code.
- **Fix:** an unnamed reviewer is shown as "RealTron AI reviewer".
- **Tests:** `tests/test_qa_verification.py::PublicCertificateNoPhoneTest` (2, read with `pypdf` from the real PDF). Old code: "Reviewed By +923001112233".
- **Status:** VERIFIED (full suite 3583 passed, 0 failed)

### QA‑BE‑022 — Any admin account read every organization's document scans
- **Severity:** P2 (authorization, KI‑159 decision) · **Module:** `apps/verification/views.py`
- **Root cause:** `verification/documents/` (list and detail) let every `role=admin` account through, including AI admins and admins with no platform role; the scans hold owner names, addresses and registration numbers. The verification queue already required the verification desk (super, ops, compliance), and the console offers these pages only to those roles.
- **Fix:** the same check as the queue.
- **Tests:** `DocumentScanAdminRoleTest` (2). Old code: an AI admin got 200.
- **Status:** VERIFIED (full suite 3583 passed, 0 failed)

### QA‑BE‑023 — Any admin account could delete any organization's listing, and pass the create check
- **Severity:** P2 (authorization, destructive) · **Module:** `apps/core/permissions.py` (`IsOwnerOrReadOnly`), `apps/properties/views.py` (`CanCreateListing`)
- **Root cause:** both let every `role=admin` account through. Editing already followed the listing‑staff rule (super, ops: FBG‑109); deleting, creating and photo changes did not. Found by the role sweep (below); an AI admin's `DELETE /properties/{id}/` answered 204 and the listing was gone.
- **Fix:** admins need the listing‑staff role for these too.
- **Tests:** `tests/test_qa_verification.py::ListingWritesAdminRoleTest` (2). Old code: 204 for an AI admin.
- **Status:** VERIFIED (full suite 3583 passed, 0 failed)

### QA‑BE‑024 — Any admin account could hand any organization to another owner
- **Severity:** P1 (account and data takeover) · **Module:** `apps/organizations/views.py` (`OrgOwnershipTransferView`), `apps/organizations/membership.py` (`actor_role`)
- **Root cause:** `POST /organizations/{id}/ownership/transfer/` only checked `role == 'admin'`, and `actor_role()` counted every admin account as a platform admin. An AI admin, a billing admin or an admin with no platform role made any org admin the owner (200, ownership moved). With an org admin they control, that is a takeover of the organization, its leads and its billing.
- **Fix:** the transfer needs `admin.orgs.write` (super, ops), and `actor_role()` counts only those roles as platform admins, so no other membership change can be reached by other admins either.
- **Tests:** `OwnershipTransferAdminRoleTest` (3). Old code: 200 for an AI admin; `actor_role` gave `platform_admin`.
- **Status:** VERIFIED (full suite 3583 passed, 0 failed)

### QA‑BE‑025 — Any admin account saw a listing's private fields
- **Severity:** P2 (personal data) · **Module:** `apps/properties/serializers.py` (`viewer_sees_exact_point`)
- **Root cause:** any admin, or any account with Django's `is_staff` flag, counted as staff: seller phone, raw documents (deeds), AI analysis and exact coordinates.
- **Fix:** listing staff (super, ops), the owner and the listing's organization, as `can_manage` already decides. The console's listing detail page is offered to the same roles.
- **Tests:** `ListingPrivateFieldsAdminRoleTest` (2). Old code: an AI admin got the raw documents.
- **Status:** VERIFIED (full suite 3583 passed, 0 failed)

### QA‑BE‑026 — Smaller admin‑role gaps (agent figures, verification requests, marketplace)
- **Severity:** P3 · **Modules:** `apps/agents/views.py`, `apps/properties/views.py`, `apps/marketplace/views.py`
- **Found:** any admin account read every agent's figures and the platform leaderboard; opened a verification request on any listing (marking it "pending"); read every organization's syndication leads and commission ledger (frozen feature, empty at launch); set any agent's availability (`PATCH agents/{id}/availability/`).
- **Fix:** agent figures for the people readers (super, ops, compliance, support: FBG‑108, the roles the console shows the agents pages to); verification requests by admins for the verification desk (super, ops, compliance); marketplace for super and ops (deals rule, KI‑159); another agent's availability for super and ops (people write, FBG‑108).
- **Tests:** `AgentFiguresAdminRoleTest` (4), `MarketplaceAdminRoleTest` (1). Old code: 200 / True for an AI admin. Two older tests used an admin with no platform role for agent figures; they now use an ops admin (`tests/test_agent_dashboard.py`).
- **Status:** VERIFIED (full suite 3583 passed, 0 failed)

**How these were found (2026‑12‑15):** an in‑process role sweep built an organization with a listing, lead, agent, member, scan and deal, then called every schema operation it could fill with a real id (353 of 467) as a client, an AI admin and an admin with no platform role, each call rolled back. It listed every answer an admin got that a client did not. The 88 operations it could not fill were classified by their permission classes and read. Writes that validate the body before checking permission answer 400 to everyone, which hides a gap; the 35 such writes were listed and read (one found: agent availability). A second pass called every operation with organization A's ids as organization B's owner and agent: nothing answered 2xx (tenant isolation holds for the 353 operations reached). The sweep script is kept outside the repo; re‑run on request.

### QA‑BE‑027 — A demoted former owner kept owner rights by leaving out the organization header
- **Severity:** P2 (privilege retention after demotion; same class as QA‑BE‑015) · **Modules:** `apps/core/scope.py` (`LEGACY_DASHBOARD`, `org_role`), `apps/escrow/views.py`, `apps/properties/views.py` (`request_verification`), `apps/whatsapp/control.py` (`release`)
- **Root cause:** with no `X-Organization-ID`, a `developer` account was treated as full staff (`org_role` → `'owner'`) of its active organization, whatever its membership role, and several views checked `role == 'developer'` plus "any membership in the organization". The previous owner keeps a developer account after an ownership transfer (ADR‑021: new owners must have one too); demoted to viewer or CRM operator, they could still change billing payment settings, start checkout and the billing portal, create API keys, cancel/confirm/release deal locks, read and edit every lead, and request verification. Client‑account staff were correctly refused (membership rules) — the in‑organization sweep showed the difference.
- **Fix:** `developer` is no longer a legacy dashboard type: developer accounts always act with their membership's role (an owner's is `owner`, no change for owners); `org_role` returns the membership role; escrow and verification‑request branches use `get_admin_org` (owner/org admin); the chat‑release "any developer" shortcut is removed (`is_manager` already covers owners).
- **Tests:** `tests/test_qa_membership.py::DemotedOwnerTest` (3: demoted owner refused, the new owner still allowed without the header, helper role). Old code: billing settings 200, helper `owner`.
- **How found:** in‑organization sweep — every operation with organization A's ids as its viewer and CRM operator (client and developer accounts) against its owner.
- **Status:** VERIFIED (full suite 3586 passed, 0 failed). One older test expected 403 for a developer‑account viewer moving a lead's stage; viewers no longer see the lead, so 404, as for client‑account viewers (`tests/test_pipeline_stages.py`).

### QA‑BE‑028 — Phone numbers, emails and message text written to production logs
- **Severity:** P3 (privacy; GDPR markets UK/EU) · **Modules:** `apps/core/log_filters.py`, `config/settings/base.py` (LOGGING, Sentry `before_send`), `apps/whatsapp/router.py`
- **Root cause:** ~35 log calls at INFO and above wrote full phone numbers (OTP delivery, AI guard, WhatsApp router, compliance engine, …); three wrote client message text (injection attempts, voice transcripts, a debug line). No redaction anywhere; logs cannot follow an erasure request. (The OTP code itself is logged only with `DEBUG`, which production forces off.)
- **Fix:** masking where every log line starts, the record (stdout JSON, Sentry breadcrumbs and events, Celery workers): 10–15‑digit numbers → `…` + last 3 digits (`id=<digits>` provider ids kept), emails → first letter + domain; traceback text masked by the handler filter; Sentry exception values masked in `before_send`; the three message‑text logs now log lengths. Records without personal data keep their message template (Sentry grouping unchanged).
- **Tests:** `tests/test_qa_logging.py` (6), including one through the configured LOGGING; it fails without the settings change.
- **Status:** VERIFIED (full suite 3592 passed, 0 failed; no existing test depended on unmasked log text)

### QA‑BE‑029 — The agent room socket followed weaker rules than the HTTP API
- **Severity:** P2 (in‑organization data exposure and access after revocation; same class as QA‑BE‑027) · **Modules:** `apps/whatsapp/middleware.py` (`JWTAuthMiddleware`), `apps/whatsapp/consumers.py` (`AgentRoomConsumer`)
- **Root cause:** (a) the socket handshake only decoded the access token. The HTTP authentication also refuses deactivated accounts, signed‑out sessions (FBG‑080), tokens without the second factor (T‑1011) and one‑page link tokens (FBG‑014); the socket accepted all four. (b) The older `agent_message` events (every inbound client message: text and phone number; take‑over and revert notices) and the chat list sent on connect went to every active member of the organization. A **viewer** or an agent who is not the lead's agent received every client's messages live, while the HTTP inbox (`visible_sessions`) shows them nothing. The newer `realtime_event` path already filtered. (c) An open socket was never checked again: a removed member, a deactivated account or a signed‑out device kept receiving until it disconnected.
- **Fix:** (a) `socket_token_acceptable()` applies the HTTP rules at the handshake (closed 4001, as for a bad token); a link token never opens a socket. (b) `agent_message` and the connect list go only to those `visible_sessions` allows, evaluated for the **room's** organization (the socket has no `X-Organization-ID`; a member of two organizations is judged by the room's). (c) At most every 30 s, on any event or client message, the room checks the account is active, its sign‑in not ended (database, not the 15‑minute cache flag) and the membership or chat‑admin role still holds; otherwise it closes with 4003 (the web app already treats 4003 as "refused"). A non‑UUID `session_id` in a presence message is ignored (it would have raised).
- **Tests:** `tests/test_qa_websocket.py` (11: 5 handshake, 6 room); `tests/test_owner_decisions.py` (KI‑083 room list test now names its viewer, the owner). Old code: 8 failed (deactivated, signed‑out, no second factor, link token connected; viewer and other agent got the list and the message; removed member and deactivated account kept receiving); the 3 controls passed on both.
- **How found:** session‑3 review of the two socket routes, which the HTTP fuzz and both role sweeps cannot reach.
- **Status:** VERIFIED (full suite 3612 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors)

### QA‑BE‑030 — Organization owners got the platform admin's agent record (identity numbers, organization move, rating)
- **Severity:** P2 (personal identity numbers against owner decision ADR‑100; cross‑organization write) · **Module:** `apps/agents/views.py` (`AgentListView`, `AgentAdminDetailView`)
- **Root cause:** both views used `AgentAdminSerializer` for everyone they admit, and `IsAdminOrDeveloper` is `IsAdminOrOrgAdmin`, so an organization's owners and admins got the platform serializer. They **read** each agent's national ID and tax number (KI‑145 / ADR‑100: the agent and platform admins only; the KI‑145 tests covered `agents/available/`, `team/` and `suggest-agents/`, not these two). They could also **write** platform‑owned fields: `organization` (an agent moved into another organization becomes one of its `org_agents`, so that organization's leads can be routed to a person it never hired), `rating`, the identity numbers, `employment_type` and `registration_status` (bypassing `approve/` / `reject/`).
- **Fix:** `AgentOrgSerializer` for non‑admins: no identity numbers; `organization`, `employment_type`, `rating`, `is_verified`, `registration_status`, `rejection_reason` read only (sent anyway, ignored, as `agents/me/` does). Platform admins keep the full serializer. The schema still documents the admin shape (unchanged; the web client needs no regeneration). The legacy organization pages only list agents and create pending ones; nothing they send changes.
- **Tests:** `tests/test_qa_agent_admin.py` (5: ids hidden in detail and list, organization move refused, platform fields ignored; controls: owner still edits bio / featured, ops admin keeps the full record). Old code: the 3 defect tests failed, the 2 controls passed. Schema regenerated: byte‑identical to the web copy.
- **How found:** mass‑assignment review (every write operation's request schema checked for ownership, status, role, plan, rating and organization fields).
- **Status:** VERIFIED (full suite 3612 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors)

### QA‑BE‑031 — The API‑key inventory push skipped the listing rules (trial cap, review markets, expiry)
- **Severity:** P2 (moderation bypass in review markets; plan limit bypass) · **Modules:** `apps/organizations/external_api.py` (`POST external/inventory/`), `apps/properties/views.py`
- **Root cause:** the push validated with `PropertyCreateSerializer` and then called `save()` itself. The listing API's create path (`perform_create`) does more: the trial plan's 10‑listing cap, `initial_status` (a market that reviews listings turns `published` into `pending_review`), `on_create` (publication date, expiry from the market's listing period, new‑listing alerts, audit actor), the location link and scoring. Through an API key a trial organization could pass its cap, a listing went live unreviewed in a review market, and a published listing never expired.
- **Fix:** the create steps moved into `save_new_listing()` (and `_check_trial_limit()`), used by both paths; the push saves with the key's organization (not the owner's primary one), the owner as listing owner, under a row lock so parallel pushes cannot pass the cap together; a constraint failure is a 400, not a 500. Response shape unchanged (`{id}`).
- **Tests:** `tests/test_qa_inventory_push.py` (4: a published push gets its publication date; review market → `pending_review`; expiry set; trial cap → 403). Old code: all 4 failed (no publication date was ever set either).
- **How found:** mass‑assignment review: the push accepts `status`, which the viewset alone turns into a reviewed status.
- **Status:** VERIFIED (full suite 3612 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors)

### QA‑BE‑032 — The test suite, journey and fuzz stacks read the developer's `.env` (real provider keys)
- **Severity:** P2 (test tooling acting on a real provider account; false failures) · **Module:** `config/settings/base.py`
- **Root cause:** `base.py` read `.env` for every settings module, and the local runners (`scripts/dev/test.sh`, `scripts/dev/e2e.sh`, `scripts/qa/api_fuzz.sh`) bind‑mount the repository. Once the owner put provider settings in `.env` (file changed 2026‑12‑16 11:32), the test settings selected Cloudinary storage with the owner's cloud name and key (checked as booleans only; values not read). The full run that followed had 13 failures in file tests (`Must supply api_key`, missing static manifest, `varchar(100)` from Cloudinary file names), and tests that save files were directed at the real account (the over‑long stored names suggest some uploads succeeded; not confirmed, the account was not opened). CI has no `.env`, so CI was not affected.
- **Fix:** the throw‑away settings (`config.settings.test`, `config.settings.e2e`, `fuzz_settings`) no longer read `.env`; development and production settings read it as before. Keys a workflow needs (e.g. the live AI evals) come as real environment variables, unchanged.
- **Evidence:** in a container, each of the three settings modules now reports no Cloudinary cloud name and `FileSystemStorage` (before: set, `MediaCloudinaryStorage`); the 12 file tests pass again (the 13th was QA‑BE‑029's, see there).
- **Owner action:** files the 2026‑12‑16 run may have uploaded to the Cloudinary account (test images, PDFs, logos under test paths) can be deleted from the Media Library; nothing outside test names was addressed. Rotate the key if in doubt.
- **Status:** VERIFIED (full suite 3612 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors)

### QA‑BE‑033 — A cancelled campaign could still go out; a duplicated dispatch messaged every client twice
- **Severity:** P2 (marketing sent against the organization's cancel; duplicate paid WhatsApp messages to clients) · **Modules:** `apps/campaigns/tasks.py`, `apps/campaigns/campaign_manager.py`, `apps/campaigns/views.py`
- **Root cause:** `dispatch_scheduled_campaigns` (beat, every 5 min) loaded the due SCHEDULED campaigns, then saved each as SENDING unconditionally. A cancel that landed between the read and the write was overwritten and the cancelled campaign was sent. A "send now" in the same gap queued the campaign twice. Separately, `dispatch_one` sent to any recipient row its run had read as PENDING and marked it SENT afterwards, so two runs of the dispatch task (a duplicate or redelivered broker message, or the double queueing above) sent every message twice.
- **Fix:** the dispatcher moves each campaign SCHEDULED → SENDING in one conditional UPDATE and queues only what it moved. `dispatch_one` claims the row PENDING → SENT in one conditional UPDATE before sending; only the run that moved it sends. A Meta 429 returns the row to PENDING for the retry; other failures are FAILED as before. A worker crash after the claim leaves the row SENT with no message id: a missed marketing message, never a doubled one. Cancel is also conditional: a cancel that loses to the dispatcher answers 400 instead of reporting "cancelled" for a campaign that is going out.
- **Tests:** `tests/test_qa_background_jobs.py` `CampaignDispatchRaceTest` (3), `CampaignRecipientClaimTest` (3). Old code: the cancel race, the double queueing and the two‑runs test failed; the 3 positive controls (429, other failure, cancel of a SENDING campaign) passed.
- **How found:** background jobs review (beat tasks for idempotency under overlap and duplicate delivery).
- **Status:** VERIFIED (full suite 3630 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical)

### QA‑BE‑034 — Stored names and texts were read as markup in generated PDFs (public trust certificate included)
- **Severity:** P3 · **Modules:** `apps/verification/certificate.py`, `apps/reports/tasks.py`, `apps/audit/pdf.py`
- **Root cause:** reportlab's `Paragraph` parses its text as markup (`<a href>`, `<img src>`, `<font>`). Organization names, report content (listing and AI text), fraud flags and audit engine text were put into Paragraphs unescaped. An organization name such as `Acme <a href="https://…">verify here</a>` put a working link on the public, RealTron‑branded trust certificate (its QR code opens for anyone) and in monthly reports; a name such as `Smith & <Sons` stopped the PDF from being built (report FAILED, no certificate). Checked: reportlab 5.1.3 did not fetch an `http` `<img src>` (it treated it as a path and failed), so no SSRF was shown.
- **Fix:** every Paragraph that receives stored or computed text escapes it (`xml.sax.saxutils.escape`); table cells were already plain text and are unchanged.
- **Tests:** `PdfMarkupTest` (4: monthly report org name, report content values, trust certificate org name and flags, audit org name): no `/URI` link annotation in the PDF, and the `&`/`<` names build. Old code: 4/4 failed.
- **How found:** background jobs review (report and certificate tasks).
- **Status:** VERIFIED (full suite 3630 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical)

### QA‑BE‑035 — Sentry error events carried every frame's local variables (phone numbers, message text, ID numbers)
- **Severity:** P2 (personal data to a third party, outside erasure; completes QA‑BE‑028) · **Modules:** `config/settings/base.py`, `apps/core/log_filters.py`, `apps/whatsapp/tasks.py`, `apps/whatsapp/router.py`
- **Root cause:** QA‑BE‑028 masked log records and exception messages, but the Sentry SDK (2.78) also sends the local variables of each stack frame by default (`include_local_variables=True`), and `send_default_pii=False` does not remove them. In the WhatsApp worker, the router and the compliance tasks those locals are the client's phone number, message text and document fields. Shown with the old settings: an exception in a function holding an inbound message sent `phone: '+923001234567'` and `text: 'my CNIC is 35202-1234567-1'` in the event. Breadcrumbs and `extra` were not masked either. Also one warning logged a malformed inbound message whole (`%r`), text included.
- **Fix:** `sentry_privacy_options()` (used by settings): `include_local_variables=False`, `send_default_pii=False` (which also keeps Celery task arguments out of events, checked in the SDK source), `before_send` drops any frame `vars` and masks every string in the event (exception, message, breadcrumbs, extra, tags, request, contexts) with the QA‑BE‑028 masking, more body keys filtered (`code`, `cnic`, `national_id`, `tax_id`, `ntn`); `before_breadcrumb` masks too. The malformed‑message warning logs type and keys only; the transcript debug line logs a length.
- **Tests:** `SentryPrivacyTest` (2, through a real SDK client and an in‑memory transport: no frame `vars`, no phone number or CNIC anywhere in the event; breadcrumb and `extra` masked), `InboundLogTextTest` (1). Old code: 3/3 failed (the Sentry two by the missing options; the old behaviour shown separately as above).
- **Trade‑off:** Sentry events no longer show local variables when debugging. Stack traces, messages and tags remain.
- **Status:** VERIFIED (full suite 3630 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical)

### QA‑BE‑036 — Every per‑IP limit and the auth‑failure block trusted a client‑supplied header
- **Severity:** P2 (all anonymous and per‑IP rate limits bypassable: OTP and login per network, public search, enquiries, registration; a third party could get any address blocked) · **Modules:** `config/settings/base.py`, `config/settings/prod.py`, `apps/core/client_ip.py` (new), `apps/security/throttles.py`, `apps/security/middleware.py`, `apps/security/exception_handler.py`, `apps/core/models.py`
- **Root cause:** DRF's `NUM_PROXIES` was not set. With it unset, DRF keys every anonymous and per‑IP throttle on the **whole** `X-Forwarded-For` value, and the client writes the start of that header (nginx `$proxy_add_x_forwarded_for` appends; it does not replace). A new random value per request gave a fresh bucket each time. The project's own readers (IP block, auth‑failure counter, security events, audit rows, sessions) took the **leftmost** entry, which is the client's own text. So a client could (a) dodge the auth‑failure block, (b) claim `127.0.0.1` and be treated as internal (never blocked), (c) name a victim's address and get it blocked for 5 minutes after 3 failures, and (d) write any address into audit and security records.
- **Fix:** `NUM_PROXIES` from the environment, 0 by default (no proxy: the socket address) and **1 in production settings**, matching the documented single reverse proxy (nginx or Caddy). `apps.core.client_ip.client_ip()` takes the entry our proxy added (n‑th from the right), as DRF does with the same setting, and every hand‑written reader uses it. Deployment note in `prod.py`: set `NUM_PROXIES` to the real proxy count (2 behind a CDN or load balancer that also appends).
- **Tests:** `tests/test_qa_background_jobs.py` `ClientIpTest` (3: spoofed leftmost entry ignored; no proxy → socket; DRF anonymous throttle key identical for five spoofed values), `AuthFailureBlockTest` (1: a named victim is not blocked, a loopback claim does not exempt). Production settings loaded with dummy values: `NUM_PROXIES` 1 (not set in `.env`, checked by count). Old code (the four readers from HEAD): the block test failed, the named victim's address was blocked. DRF with `NUM_PROXIES` unset keys on the whole header (`BaseThrottle.get_ident`, read in the installed source).
- **How found:** public, unauthenticated endpoints review (abuse limits).
- **Owner action:** confirm the production proxy chain. One proxy (as documented): nothing to set. A CDN, load balancer or tunnel in front of it: set `NUM_PROXIES` accordingly; otherwise every user behind it shares one rate‑limit bucket.
- **Status:** VERIFIED (full suite 3630 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical)

### QA‑BE‑037 — Two tabs refreshing at the same moment signed the person out of every tab
- **Severity:** P2 (sessions lost in normal use: every open tab, typed work behind the session dialog) · **Modules:** `apps/users/views.py` (`CookieTokenRefreshView`), web `src/lib/api/interceptors.ts`
- **Root cause:** the access cookie is shared by all tabs and lapses for all of them at once (15 minutes). When a laptop wakes or the network returns, each tab refetches and each sends the same refresh cookie. The first refresh rotates it and blacklists the old one (`ROTATE_REFRESH_TOKENS` + `BLACKLIST_AFTER_ROTATION`); the others present the now‑blacklisted token, are refused, and the refusal carries **cookie deletions** (`_clear_auth_cookies`), which wipe the winner's new cookies. Result: signed out everywhere, though nothing was wrong. The web client's single‑flight refresh covers one tab only.
- **Fix (backend):** `_superseded_by_rotation()`: a refresh token with a valid signature, blacklisted **within the last 60 s**, whose session is still live under a **newer** token id, is answered 401 `auth.refresh_superseded` with **no cookie change and nothing issued**. Everything else keeps the old answer (401 `auth.refresh_invalid` and cleared cookies): reuse after the grace period, a signed‑out token (its session ended), a session ended elsewhere, a forged token, an access token in the refresh cookie. **Fix (web):** the interceptor treats `auth.refresh_superseded` as "another tab refreshed": waits 300 ms and replays; if the replay still gets a 401 it may refresh once more; losing twice fails that request but never opens the session‑ended dialog.
- **Security note:** the superseded answer issues no token, so a stolen old refresh token gains nothing inside the 60 s; it only learns that the session is live.
- **Tests:** `tests/test_qa_session_refresh.py` (7: loser leaves the cookies alone and the session goes on, nothing issued, wire JSON carries the code; 5 controls). Old code: the 2 defect tests failed (cookies cleared), the 5 controls passed. Web `src/__tests__/api-core.test.ts` › "refresh lost to another tab" (4; old interceptor: 3 failed, the control passed). Existing auth, session, MFA and envelope suites: 145 passed.
- **How found:** frontend session handling review (multi‑tab refresh race), traced into the backend's rotation.
- **Status:** VERIFIED (full suite 3651 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical)

### QA‑BE‑038 — Ordinary refusals blocked the client's address from the whole API for five minutes
- **Severity:** **P1** (production availability: every signed‑in person on a public address, and everyone behind the same office address) · **Module:** `apps/security/exception_handler.py`
- **Root cause:** the handler counted **every** DRF 401/403 as an authentication failure; three in 60 s blocked the address from every `/api/` path for 300 s (`ConsecutiveAuthFailureLimiter`), the token refresh included. Wrong passwords (plain 401 response) and wrong codes (`ApiError`) were never counted, so the block did not protect sign‑in (which has its own throttles). What it did count was ordinary traffic: the access cookie lapsing every 15 minutes (a page's parallel requests all answer 401 before the single refresh), a session signed out elsewhere, a second factor due, a one‑page link, any permission refusal, a stale CSRF token. Then the refresh itself got 429, so the page failed for five minutes, again at the next lapse. Never seen locally because private and loopback addresses are exempt; in production every client address is public. Not caused by QA‑BE‑036: before it, the leftmost forwarded entry was the client's real address in ordinary traffic too.
- **Reproduced (old code):** signed in from 81.2.69.142, access cookie dropped, 3 requests → 401, the 4th → **429**; five signed‑out visits → a colleague on the same address got 429 at sign‑in; 3 permission refusals, 3 stale‑CSRF posts, 3 genuine expired tokens, a "sign out everywhere": each blocked the address.
- **Fix:** `_is_credential_guess()` decides what feeds the block: a JWT whose **signature** fails (forged, tampered, malformed: checked again with expiry ignored, so a genuine expired token does not count) and a wrong **API key** (`invalid_api_key`). Not counted: no credentials, expired genuine tokens, `session_ended`, `mfa_required`, `link_scope`, `user_inactive`, any `PermissionDenied`. The threat detector's hits still count (unchanged).
- **Tests:** `tests/test_qa_auth_block.py` (9: the five ordinary cases plus an expired genuine token do not block; forged tokens, wrong API keys and injection probes still do). Old code: 6 failed (429), the controls passed. Existing `test_security_rate_limiter`, `test_security_pentest`, `test_qa_background_jobs`: pass.
- **How found:** 429 handling review in the web client (does a refusal storm feed the block?), traced into the handler.
- **Status:** VERIFIED (full suite 3651 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical)

### QA‑BE‑039 — The Django admin sign‑in had no attempt limit
- **Severity:** P2 (unlimited online password guessing against superuser accounts; until `MFA_ENFORCE` is turned on after launch, a staff account without a second factor is protected by its password alone) · **Module:** `apps/users/admin_mfa.py`
- **Root cause:** `/admin/login/` is outside `/api/`: neither the API's login throttles nor the address block reach it. The admin form (T‑1011) asks for the second factor, but checks the password first, and its answer "Enter the code from your authenticator app" confirms a right password. The go‑live plan deploys with `MFA_ENFORCE=false` until staff enrol (GO_LIVE_CHECKLIST), and the operations runbooks use the admin, so it is reachable in production.
- **Fix:** the admin form counts wrong sign‑ins (password or code) per submitted account (10) and per client address (30, QA‑BE‑036 address) in 15 minutes; at the limit it refuses **before** checking the password, with one answer for right and wrong passwords. A right sign‑in clears the account's count. Keys hold a hash, not the phone number. The authenticator code keeps its own 5‑try lockout.
- **Tests:** `tests/test_qa_admin_login.py` (5: one account guessed, the limit follows the account across addresses, spraying many accounts from one address, typos then a right sign‑in, wrong codes count). Old code: 4 failed, the control passed. `tests/test_mfa.py` (admin form included): pass.
- **How found:** Django admin exposure review.
- **Status:** VERIFIED (full suite 3651 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical)

### QA‑BE‑040 — The threat detector refused ordinary text and blocked the sender's address
- **Severity:** **P1** (production availability and core use: listing descriptions, client messages, notes and searches refused; some passwords could not sign in; an office address blocked for five minutes) · **Module:** `apps/security/threat_detection.py`
- **Root cause:** `ApiSecurityMiddleware` ran six "SQL injection" patterns over every top‑level JSON string and query value of every `/api/` request (passwords included). They matched ordinary writing: any `;` ("Plot 12; Block C"), any `--`, "Select a time from the list", "please update me … set a viewing", "delete from my favourites", "buy or (if possible) rent", "cast (", "convert (", "sleep (". A hit answered 403 "security policy violation" and counted towards the address block (3 in 60 s → 5 minutes, every API path). Across 5,452 strings of the product's own text (user manuals, web UI copy, seed data) the old patterns flagged **702 (13 %)**, e.g. the manual's "Tick a task to mark it done; **Undo** appears briefly." Never seen in the local runs: the journey and fuzz texts carry no `;`, and private addresses are exempt from the block. The patterns protected nothing: every query goes through the ORM, and the three raw SQL sites interpolate module constants only. They also missed the probes that matter on Postgres (`pg_sleep(…)`, `' AND 'a'='a`).
- **Reproduced (old code):** sign‑in from 81.2.69.142 with the password `Tr0ub;ador--9x!` → 403; a listing description "3 bed apartment; sea view; 2 parking spaces" → 403; all 17 sample sentences flagged.
- **Fix:** only high‑confidence injection signatures count: `UNION [ALL] SELECT`; a quoted tautology (`' or '1'='1`, `" or 1=1`, `') or ('1'='1`); a closed quote then a stacked statement (`'; drop …`) or a comment ending the value (`admin'--`); time‑delay probes (`waitfor delay`, `pg_sleep(`, `sleep(5)`, `benchmark(n,`); catalogue names (`information_schema`, `pg_catalog`, `xp_cmdshell` …). Fields named like a password or secret are not scanned. Hits still answer 403 and feed the block (unchanged).
- **Tests:** `tests/test_qa_threat_detection.py` (7: 17 ordinary sentences pass as body and query; 16 attack payloads still caught; list values; secret fields; password with `;` signs in; listing text saved and searched from a public address without a block; an injection probe still refused and blocks after three). Old code: 5 failed, the 2 controls passed. `tests/test_mfa.py` `test_token_with_double_dash_is_not_taken_for_sql` updated (it asserted a bare `;` / `--` is an attack). Existing `test_security_pentest` (10 payloads incl. `') OR ('1'='1`), `test_listing_search`, `test_qa_auth_block`: pass. Corpus check: new rule 0 of 5,452.
- **How found:** follow‑up from QA‑BE‑038 (what else feeds the address block?).
- **Status:** VERIFIED (full suite 3661 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical)

### QA‑BE‑041 — Personal API answers carried no Cache‑Control
- **Severity:** P3 (privacy on shared computers; ASVS V14.3) · **Module:** `apps/core/middleware.py` (`ApiNoStoreMiddleware`, new), `config/settings/base.py`
- **Root cause:** apart from downloads (exports, PDFs, comparisons), DRF answers had no `Cache-Control`: the sign‑in answer (the user), `auth/me`, leads, client messages, notifications. Browsers may keep such answers in the HTTP disk cache, where they outlive sign‑out on a shared or office computer; an intermediate cache may also store them.
- **Fix:** every `/api/` answer without a policy of its own gets `Cache-Control: private, no-store`; answers that choose one (public listings and markets `public, max-age`, downloads) keep it. The middleware sits outside the error envelope and security middleware, so 400 / 403 / 429 short‑circuit answers are covered.
- **Tests:** `tests/test_qa_cache_headers.py` (3: signed‑in answers incl. sign‑in, a 401 and a security‑middleware 403, public policy kept). Old code: 2 failed (empty header), the control passed.
- **How found:** client‑side storage review (what survives sign‑out), followed into the API's headers. Web pages already send `private, no-cache, no-store` (checked on the production build).
- **Status:** VERIFIED (full suite 3661 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical)

### QA‑BE‑042 — The CI security gate failed on a migration, so no image would build or deploy
- **Severity:** P2 (release pipeline: `build` needs `test` and `security`; staging and production deploy from those images) · **Module:** `apps/properties/migrations/0053_arabic_search_fold.py`
- **Root cause:** the CI Bandit step fails on any MEDIUM/HIGH finding (T‑6030). `0053` (session 84) builds its backfill `SELECT` with an f‑string of module constants (`ARABIC_ROW`, `BATCH`) and passes the id as a parameter: safe, but B608 (MEDIUM) without the `# nosec B608 - <reason>` the convention requires (SECURITY_REVIEW §1). CI has never been run on GitHub, so it went unnoticed; the local suite does not run Bandit.
- **Reproduced:** the CI step verbatim (`bandit[toml]==1.8.*`, `-r apps/ -ll`, gate script) in a clean `python:3.12-slim` container: `MEDIUM B608 …0053_arabic_search_fold.py:61`, gate exit 1.
- **Fix:** the annotation on that line (comment only; the migration's SQL is unchanged).
- **Tests:** same container after the fix: **0 medium/high**, gate passes. `pip-audit -r requirements/prod.txt` (the job's other step): no known vulnerabilities.
- **Status:** VERIFIED (local reproduction of the CI job; GitHub run still pending)

### QA‑BE‑043 — Reports, campaigns and trust certificates stuck for ever when their queued task was lost
- **Severity:** P2 (user‑visible work never finishes and cannot be retried; no data loss) · **Module:** `apps/reports/tasks.py`, `apps/campaigns/tasks.py`, `apps/campaigns/views.py`, `apps/verification/tasks.py`, `config/settings/base.py` (beat)
- **Root cause:** these three are queued with a direct `.delay()`, outside the outbox, and nothing re‑drives them. If the message never runs (broker restart without the latest write, a worker killed mid‑task: these tasks are not `acks_late`), an on‑demand report stays `pending` (the Reports page spins; the 5/hour quota stays used); a campaign stays `sending` for ever, and "send" refuses a `sending` campaign, so it cannot be retried; a passed verification's certificate (`verification/{property}/certificate/`) answers 202 "being generated" for ever, so the public PDF and its QR never exist (a failed upload has the same end, the task only logs it). Independently of any outage, a large campaign that hits the rate limit 10 times exhausts its retries and also stays `sending`.
- **Fix:** beat sweeps. `redrive_stalled_reports` (5 min): `pending` for 10 min → queued again; `pending`/`generating` for 1 h → `failed` and the person is told to try again. `generate_report_task` claims `pending → generating` in one conditional write, so a re‑queued copy or duplicate delivery does nothing (one PDF, one notification). `redrive_stalled_campaigns` (5 min): `sending` with no dispatch run for 15 min → queued again (conditional on the heartbeat read, so two sweeps queue once); each dispatch run, "send now" and the scheduled dispatcher set `updated_at` as a heartbeat; recipients are already claimed one by one (QA‑BE‑033), so nobody gets a message twice. `redrive_missing_certificates` (30 min): passed in the last 7 days, no certificate after 10 min → queued again (task idempotent: fixed public id, overwrite). No schema change.
- **Tests:** `tests/test_qa_redrive.py` (13: lost report re‑queued and completes, fresh one left alone, re‑queued copy + original notify once, give‑up fails and says so once, generating within the age left alone; stalled campaign re‑queued once, re‑driven run sends only the rest and closes the campaign, dispatch heartbeat, scheduled and send‑now start the clock; certificate re‑queued and completes, certificate endpoint 202 → 200, schedules). Old code: **all 13 failed** (10 report/campaign, 3 certificate: sweeps absent; the duplicate‑delivery test uploaded the PDF twice, `2 != 1`).
- **Live drill** (isolated `pakpropai-e2e` stack): worker stopped, report queued, Redis killed (SIGKILL) and restarted, worker restarted: after 45 s the report was still `pending` (the old behaviour, for ever). The sweep re‑queued it (`{'requeued': 1}`); the task ran once and reached a final state (`failed` at the PDF upload: the e2e stack has no Cloudinary key, the same limit as QA‑BE‑018) with the person notified.
- **How found:** background‑job resilience drill (session 7), from the list of direct `.delay()` calls.
- **Status:** VERIFIED (full suite 3678 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical; Bandit 0 medium/high)

### QA‑BE‑044 — `/health/` crashed (500) instead of reporting Redis down; frequent probes would be throttled
- **Severity:** P3 (operations: diagnosis during an outage; load‑balancer health) · **Module:** `apps/core/throttles.py` (`HealthThrottle`), `apps/core/views.py`, `config/settings/base.py` (`health` rate, `HEALTH_RATE`)
- **Root cause:** `HealthCheckView` used the default throttles; DRF's anonymous throttle reads Redis before the view runs. With Redis stopped the endpoint answered a bare 500 (seen in the drill), never its own 503 naming `redis` and `celery_broker`. The same 30/min per‑address limit applies to probes: a load balancer polling every 2 s, or several probes sharing an address, would get 429 and mark a healthy instance down.
- **Fix:** `/health/` has its own limit (600/min per address, `HEALTH_RATE`) that fails open when the cache is unreachable. Every other endpoint keeps failing closed without Redis (tested).
- **Tests:** `tests/test_qa_health.py` (4). Old code: 3 failed (500 with Redis down; 429 within 61 probes; no own limit); the fail‑closed control passed. **Live:** e2e stack with Redis stopped → `503 degraded {database: ok, redis: error, celery_broker: error}` (was 500); 45 probes in a burst → all 200.
- **How found:** resilience drill (session 7).
- **Status:** VERIFIED (full suite 3678 passed, 1 skipped, 0 failed; journey 94/94; API fuzz 0 failing operations, 0 server errors; schema byte‑identical; Bandit 0 medium/high)

### Not defects (recorded so they are not re‑investigated)
- Resilience drill (2026‑12‑16, session 7, isolated `pakpropai-e2e` stack): Redis stopped → API answers 500 (Redis is a hard dependency: cache and throttles), workers log "Cannot connect" and reconnect by themselves within seconds of Redis returning; Postgres stopped → `/health/` 503, API 500; both recover with **no manual step**, and the journey passes **94/94** after each (run 65 s apart: back‑to‑back journeys hit the per‑user API limit, a test artefact). Production Redis has AOF (`appendonly yes`) and `volatile-lru`, so queued work survives a Redis restart; the remaining loss paths are a worker killed mid‑task (non‑`acks_late` tasks) and a broker failure between a commit and its `.delay()`.
- Direct `.delay()` flows after QA‑BE‑043 (36 sites): **re‑driven** by a sweep or by the sender: compliance export / deletion / erasure (hourly `process_data_requests`), reports, campaigns, certificates (QA‑BE‑043), image moderation (daily), scoring (daily rescore), inventory sync (15 min), duplicate clusters (nightly), monthly reports (hourly on day 1), inbound WhatsApp (webhook answers 500 → Meta re‑delivers; dead‑letter replay). **Not re‑driven, accepted for now (low impact or a manual retry exists):** provisioning after the first payment (an organization owner or admin can start it again, `provisioning/start/`, until the organization is live), WhatsApp business‑profile push (saving again re‑queues), knowledge embedding (re‑upload), verification status notice, audit "report ready" WhatsApp, WhatsApp media sub‑tasks (voice / image / document analysis), copilot suggestions, token‑usage metering, security alert, new‑listing notice, search cache warm. Recommended later: move the notices to the outbox (ADR‑014) when next touched.
- CI parity (2026‑12‑16, session 6): `scripts/dev/test.sh` installs what the CI test job installs (`requirements/prod.txt` = `base.txt`, plus pytest, pytest‑django, pytest‑cov), uses the same project database image and scope (`tests/ apps/`); so a green local suite predicts the CI test job. CI's schema step omits `--fail-on-warn` (the local check is stricter). Frontend CI steps (Node 24, `npm ci`, tsc, lint, Jest, `api:check`, build, Playwright on the production server) all have local equivalents that pass; the lockfile is consistent (`npm ls` clean). Not reproducible locally: TruffleHog (needs history and the action), Codecov upload, image push, deploy, the production approval gate.
- Threat detector, other rules (2026‑12‑16): the parameter‑tampering rule compares body / query `organization`, `user_id` … with the signed‑in user, but at `process_view` `request.user` comes only from a Django session (API users authenticate later, in DRF), so for API traffic it never fires; the web client sends none of the "internal" or tenant‑override headers; JWT rules (`alg=none`, HS with `kid`, undecodable header, > 8 KB) do not match our own tokens or `rtk_` API keys. Kept.
- Frontend security pass (2026‑12‑16, session 5): raw HTML sinks unchanged (tenant CSS from hex‑validated colours, JSON‑LD with `<` escaped, manuals from the repo only; Markdown is rendered for the manuals and nothing else); stored URLs in `href`/`src` are neutralised by React 19.2 for `javascript:`; the two `window.open(url)` calls open server‑generated URLs (certificate file, payment provider checkout). Throttled answers: the auth screens, the AI assistant and listing compare show the wait from `retry_after`; other screens show the backend's message. The shared client retries a failed query once, 429 included; DRF does not record refused requests, so the retry does not extend a limit, and after QA‑BE‑038 refusals no longer feed the block: kept.
- Django admin (2026‑12‑16): second factor on the admin form already (T‑1011; `MFA_ENFORCE` refuses non‑enrolled staff); `is_staff` only through `create_superuser` and the seed command; clickjacking and secure cookies as for the API. Attempt limit was missing: QA‑BE‑039.
- Public endpoints review (2026‑12‑16): OTP send / verify, password reset request (same answer whether registered), reset confirm, registration verify and login carry dedicated per‑phone and per‑IP limits (now keyed on the real address, QA‑BE‑036). Password login answers "No password set" for a passwordless account and checks the password only for an existing one (a timing difference): both reveal that an account exists, but organization and agent registration must answer "an account with this phone already exists" anyway, so nothing new is exposed; kept (tested UX, `test_auth_password`). Voice webhook: Twilio signature with the organization's own credentials, fails closed outside `DEBUG`. Identity, billing and payment webhooks: see above. Referral click and convert: own throttles. Platform stats: aggregate counts, cached 60 s. Agent self‑registration has only the default anonymous limit (30/min per address) and notifies the chosen organization's owner: acceptable now that the address is real; a dedicated limit is optional.
- Background jobs review (2026‑12‑16): all 41 beat entries resolve to a registered task (checked by loading the app in the test image); none passes caller‑controlled ids (scheduled tasks query by state; queued tasks get ids the server chose, and reload the row and its organization). Reminders, offers, deal expiry and audit messages go through the outbox with idempotency keys (T‑1022), so overlapping beat runs do not send twice. Compliance export and erasure tasks are idempotent and re‑driven hourly. Inbound WhatsApp processing is `acks_late` with answered‑message markers (ADR‑050). Results go to `django-db` without `result_extended`, so task arguments are not stored. Task arguments in Redis do carry phone numbers and inbound message payloads (inherent to queueing the message; Redis is internal, no persistence beyond the queue).
- Inventory inbound webhook (`PropertyWebhookPipeline.handle_inbound`): accepted unsigned payloads when the connection had no secret. It has no URL route (unreachable), and the effect would only be a sync trigger; made fail‑closed anyway (`tests/test_qa_background_jobs.py` `InventoryWebhookWithoutSecretTest`).
- Voice sockets (2026‑12‑16): `ws/voice/stream/{call_sid}/` needs a call row, and none is created while `feature_voice_calls` is frozen (inbound hang‑up, outbound blocked), so it closes 4004; `ws/voice/room/{org}/` carries only call events, which do not occur. Both sit behind the same JWT middleware (so the QA‑BE‑029 sign‑in rules apply). **Before lifting the voice freeze:** the stream socket accepts any signed‑in user who knows a call id and cannot authenticate Twilio (Twilio sends no JWT), and the voice room admits any member including viewers; both need their own design (recorded in SECURITY_AUDIT "Not done").
- Mass‑assignment review (2026‑12‑16), no defect: organization profile (own staff get `OrganizationSelfSerializer`: plan, type, market, status, ownership read only; FBG‑073); listings (`owner` admin only, agent must work for the organization, FBG‑144; status read only on update, limited and market‑reviewed on create); appointments and manual / bulk lead assignment (agent and lead must be the caller's organization's); notifications mark‑read (caller's own only); agent self‑registration (`organization` names whom to apply to; the account stays inactive and pending until that organization approves; throttled); members (`role` changes: covered by the QA‑BE‑024 / 027 sweeps, not re‑read). Bulk assign also takes leads without an organization or agent; that needs a lead's UUID, which organization staff cannot list (low, not changed).
- Copilot socket: only the chat's current holder may connect, re‑checked at every update (FBG‑154); with the QA‑BE‑029 handshake rules no further gap.
- Fuzz run 1: 435 `too many clients already`. The fuzz server ran HTTP on daphne (ASGI), which keeps a DB connection per request thread. Production serves HTTP on gunicorn gthread (bounded connections, ADR‑041 / KI‑132) and daphne only for `/ws/`. Run 2 on gunicorn: none.
- `POST whatsapp/config/test-message/` → 502 when Meta refuses the send: designed (FBG‑060 `send_failed`).
- Billing review: every webhook verifies its signature first (Stripe `construct_event` with a required secret; Safepay / bSecure HMAC‑SHA256 with `compare_digest`, required secret); Stripe events are idempotent by event id (row removed on handler error so Stripe retries); gateway orders are idempotent by order id and saved with the plan (KI‑157).
- Checkout and portal redirect bases come from `ALLOWED_FRONTEND_ORIGINS` (`_safe_origin`); a foreign `Origin` is refused (400). No open redirect.
- Checkout, portal, invoices and payment settings require an org owner / admin (`_billing_admin_org`, FBG‑170). `payments/return/` requires sign‑in and the deal's buyer or a deal admin.
- Deal‑lock webhooks verify with the deal organization's own gateway secret. Only that organization (the seller) can sign a "paid" event for its own deal, which harms only itself; amounts are fixed server‑side when the gateway order is created with the merchant secret.
- Reports review: lead, agent, property, deal, bot, monthly, agent‑performance and listing‑performance reports all scope to the caller's organization (platform admins need a reports role, KI‑158); agent filters apply inside the organization; non‑managers see only themselves.
- `/media/` is served only with `DEBUG` (`config/urls.py`) and no proxy in the repo serves it, so local media files (audit PDFs from tests or development) are not public in production.
- Identity webhooks: Stripe Identity (the Stripe library refuses an empty secret, checked offline), Onfido (HMAC with a required token), Jumio (unsigned callback only triggers reading the result from Jumio's API with our credentials, KI‑097).
- Thread photos: decoded and re‑encoded on intake, size‑capped, served with a fixed image type, `nosniff` and `Content-Security-Policy: default-src 'none'; sandbox`; the other side's photos only while both share contacts.
- Admin‑role sweep, remaining answers: AI admins reach exactly their AI pages (ops, kill switch, costs); `billing/usage` gives admins a fixed empty answer; `campaigns/templates` gives an admin outside an organization an empty list; agent reject validates the reason before the ops gate, which then refuses; Companies House with no `agent_id` checks the caller's own (absent) agent profile; voice config gives admins 400 "No organization"; the WhatsApp socket admits only the chat roles (KI‑159); global search scopes leads and chats by KI‑159, only listing titles are searchable by any admin (accepted, low).
- SSRF review (2026‑12‑16): the one customer‑supplied URL our servers call (inventory `base_url`) goes through `apps/core/outbound.py`, which checks the peer address on the open socket (redirects and DNS rebinding included); every other outbound call goes to a fixed provider host (Meta, Onfido, Jumio, Stripe, Companies House, ECB, sanctions lists) or an operator setting; organization‑entered ids only fill the path of a fixed host; the organization `logo_url` is never fetched by the server.
- Production settings (2026‑12‑16): `manage.py check --deploy` with `config.settings.prod` and dummy values: no issues; it refuses to start without `FIELD_ENCRYPTION_KEYS` (fails closed). HTTPS redirect, HSTS 1 year + preload, secure/httpOnly/SameSite auth cookies, `nosniff`, `X-Frame-Options: DENY`, CORS/CSRF limited to the frontend origins.

## Session 8 (2026‑12‑22): changes since `8a3b9fd` (UX programme 2, organization AI providers)

### QA‑BE‑045 — A customer's own AI server could hold every web thread
- **Severity:** P1 (availability of the whole platform) · **Module:** `apps/core/outbound.py`, `apps/ai/backends/wire.py`, `apps/ai/providers.py`, `apps/ai/llm.py`
- **Root cause:** (1) `requests` applies its timeout to each socket read, so a server sending one header byte now and then was never cut off; the deadline in `bounded()` covered the body only. (2) Retries, refused parameters and tool steps each started a new timeout (`timeout_s` up to 120). (3) Nothing limited how many such calls ran at once: any organization owner may test 30 times an hour, and production serves HTTP with 16 threads.
- **Reproduced:** `timeout=2`, slow headers: held 30.1 s (as long as the server went on). Portal calls (inventory `base_url`) had the same fault.
- **Fix:** a watchdog closes the connection at the deadline (connect, headers, body; TLS too); one time limit for a whole operation (`AI_OWN_WEB_LIMIT_S` 110, `AI_OWN_WORKER_LIMIT_S` 240); per web process at most half of the threads for such calls, 3 per organization, else `ai_provider.busy` (new code, en/ar/ur). Portal answers limited to 60 s and 50 MB.
- **Left over:** in workers one organization's slow server can still occupy worker slots, up to 240 s per message; it needs a connected WhatsApp number.

### QA‑BE‑046 — Double‑clicked invoice request answered 500
- **Severity:** P3 · `apps/billing/manual.py`. The first request has no row to lock; parallel ones met the unique constraint (3 of 4 failed). Now locks the organization.

### QA‑BE‑047 — The last agent seat could be taken several times
- **Severity:** P2 (paid limit) · `apps/organizations/membership.py`. Counting and taking a seat were separate steps: 4 of 4 parallel joins got 1 free seat. Now one step under the organization's lock (join and role change).

### QA‑BE‑048 — Throw‑away stacks still read the owner's `.env`
- **Severity:** P2 (tooling) · `config/settings/base.py`. QA‑BE‑032 listed the settings that must not read it; `e2e_settings` and `ux_settings` (role suite, UX walks) were not on the list and ran with the real Sentry, Gemini, WhatsApp and Cloudinary settings. The list now names the settings that may read it.

### QA‑BE‑049 — Pillow 13.0.0: CVE‑2026‑137940, no fixed release (OPEN, owner decision)
- **Severity:** P3 here, but **the CI `pip-audit` step fails**, and with it every image build. The fault is in `ImageMath` divide / modulo; our code never uses `ImageMath`. Options: accept it in CI with `--ignore-vuln CVE-2026-137940` until a release fixes it, or wait.

### QA‑BE‑050 — Listing history looked up the same people again for every row
- **Severity:** P3 · `apps/properties/serializers.py`. One lookup per person and listing (up to 100 rows).

**Reviewed, no defect:** provider keys (encrypted, write‑only, never sent to a changed address, masked in logs, not kept in the browser), SSRF guard, Claude adapter against the 2026‑10‑21 API guide, two‑step move to a new phone, invitations, invoice requests, moderation additions, listing transitions, payment return page.
**Drill:** live‑chat socket (daphne) with Redis restarted, then stopped for 6 s and returned empty: closes with 1011, connects again about 1 s after Redis is back, events arrive.

## Session 9 (2026‑12‑22): leftovers of session 8, consent, plan limits, query counts

### QA‑BE‑051 — An organization's slow AI server held up WhatsApp for everyone (left over from QA‑BE‑045)
- **Severity:** P2 · `apps/ai/worker_room.py` (new), `apps/ai/providers.py`, `apps/whatsapp/tasks.py`, `config/settings/base.py`
- **Root cause:** production answers WhatsApp with two worker processes shared by all organizations; two messages to one slow customer server took both, up to 240 s each.
- **Fix:** per worker container all processes but one (`AI_OWN_WORKER_CALLS`, default `CELERY_CONCURRENCY` − 1, at least 1) may work on organizations' own providers. A WhatsApp message that finds no slot goes back to the queue for 5 s, up to 120 s, then the client gets the usual fallback answer. Slots are Redis keys that expire (540 s); without Redis messages are answered with no limit.
- **Drill (real Celery worker, 2 processes, 3 messages to an 8 s server, then one of another organization):** the other one waited **7.0 s** on the old code, **0.0 s** now.
- **Limits:** with `CELERY_CONCURRENCY=1` no process can stay free. Messages that went back to the queue may be answered in a different order.

### QA‑BE‑052 — An organization could add any independent agent without asking, and read their contact details
- **Severity:** P2 (consent, personal data) · `POST agents/team/` (`apps/agents/views.py`)
- **Root cause:** an older path around invitations (KI‑041, owner decision 2026‑11‑23: nobody joins before accepting). Agent ids are sequential; the answer held phone, email and licence number.
- **Fix:** the endpoint answers 410 `agents.team_add_retired`; invite with `organizations/me/members/`. No screen used it; the unused web client functions are removed.

### QA‑BE‑053 — Trial listing cap and seat check at approval passed by parallel requests
- **Severity:** P2 (paid limits) · `apps/properties/views.py`, `apps/agents/applications.py`. Counting and creating were separate steps (as in QA‑BE‑047). Both now happen under the organization's lock; approval is one transaction.

### QA‑BE‑054 — Leads list: one extra query per lead
- **Severity:** P3 · `apps/leads/list_filters.py`, `serializers.py`. The WhatsApp conversation id was looked up row by row (6 more leads: 6 more queries; now 0).

### QA‑BE‑055 — Marketplace lists paged without an order
- **Severity:** P3 · `apps/marketplace/views.py`. Listings, partnerships, submissions and ledger: rows could repeat or go missing between pages. Now newest first.

**Query scan:** the 152 list endpoints without parameters as super admin, owner and agent on seeded data. No other query repeated per row was seen; the seed has few rows, so lists that were empty are not proven. `auth/me/` repeats its configuration lookups with a cold cache only.
**KI‑056:** searched again; no code writes a listing's status in bulk.

## Session 10 (2026‑12‑22): payments and going live, verification notices, Meta version, lists with more data

### QA‑BE‑056 — A paid plan could be lost when the server stopped while handling Stripe's event
- **Severity:** P1 (money) · `apps/billing/views.py`, `stripe_service.py`
- **Root cause:** the event was saved as "seen" before its work was done. A process killed in between (deploy, out of memory) left Stripe's retry looking like a duplicate: paid, no plan, no error.
- **Fix:** the event and everything it changes are saved in one transaction; a failure answers 500 and leaves nothing, so the retry does the work. The organization row is locked during activation.

### QA‑BE‑057 — Going live could stay "in progress" for ever
- **Severity:** P2 · `apps/whatsapp/tasks.py`, `provisioning_views.py`, `config/settings/base.py`
- **Root cause:** setup after payment, or after Start, existed only as a queued task: with the queue down or the task lost, nothing started it again. An unexpected error on the last try left the status unfinished.
- **Fix:** the request is saved with the plan and queued after the save; the beat job `redrive-stalled-provisioning` (every 15 minutes) starts again whatever made no progress for 15 minutes, up to 3 days. After the last try the status is "failed", so the owner can retry.

### QA‑BE‑058 — Verification decisions: lost notices, and bulk reject could overwrite a decision
- **Severity:** P2 · `apps/verification/views.py`
- **Fix:** the decision and its notice are saved together (the notice no longer depends on the queue). Bulk reject takes one verification at a time under a lock and skips those decided meanwhile.

### QA‑BE‑059 — Meta Graph API versions v18.0 and v20.0 have expired
- **Severity:** P2 (launch) · `config/settings/base.py`, `apps/whatsapp/{numbers,production_provisioner,views}.py`, `apps/campaigns/campaign_manager.py`
- **Found:** Meta lists v18.0 as expired on 26 January 2026 and v20.0 on 24 September 2026. Meta moves such calls to an older version still in use, but an app that never used an old version cannot call it, which is the case for a new app. Four of the five places also ignored `WA_API_URL`, so a test stack could reach the real Meta.
- **Fix:** every call uses `WA_API_URL`, default v25.0 (expires 29 July 2028). A test refuses hard-coded addresses in `apps/`.
- **Not verified:** calls to the real Meta (no account here). The Graph changelogs v19–v25 list no breaking WhatsApp change; the separate WhatsApp Business Platform changelog was not read.

### QA‑BE‑060 — Seven more lists asked the database again for every row
- **Severity:** P3 · organizations (4 queries per row), marketplace submissions and ledger (2), voice calls (2), viewings, verification queue, AI statistics, WhatsApp conversations nobody answered (1)
- **Fix:** each list now uses the same number of queries whatever its length. A photo row without a file no longer fails the whole listings list with a 500.
- **Scan:** repeated with 6–18 more rows per table, tables that were empty filled with 8: 95 of 250 list answers (path and role) had 5 or more rows, and none grows with its rows. The rest stayed short or empty and are not proven.

## Session 11 (2026‑12‑22): people who left an organization, WhatsApp media, messages lost or sent twice

### QA‑BE‑061 — Former members kept seeing the old agency's leads and stayed on its records
- **Severity:** P1 (privacy) · `apps/leads/scope.py`, `assignment.py`, `pipeline.py`, `signals.py`, `views.py`; `apps/enquiries/services.py`; `apps/viewings/services.py`; `apps/organizations/membership.py`; `apps/compliance/erasure.py`
- **Found:** an agent removed from an organization, or moved to another, could still read its leads and viewings by leaving out the organization header: without it "assigned to me" decided, not membership. They also kept getting hot‑lead WhatsApp alerts with the client's number, and hand‑off notices. Their clients were offered no viewing times and listings still named them. The app tells the owner "They lose access to this organization at once".
- **Fix:** without the header, an agent sees only leads and viewings of organizations they still work for (or of none). When someone is removed, made a viewer, leaves or erases their account: open leads go back to the organization's queue with an activity row, open tasks and upcoming viewings lose their agent, listings lose the assigned agent, and the managers are told in the app. Closed leads and past viewings keep the name. A reopened lead or a returning client never goes back to someone who left.
- **Behaviour to know:** existing rows of people who left before this change are not rewritten; access is closed for them all the same.

### QA‑BE‑062 — Voice notes were never transcribed; media of organizations on their own number never fetched
- **Severity:** P1 · `apps/whatsapp/media_services.py`, `tasks.py`
- **Root cause:** WhatsApp sends voice notes as `audio/ogg; codecs=opus`, refused by an exact type match. Files were asked for with the platform's token, but a media id only answers to the account that received it.
- **Not verified:** a download from the real Meta (no account here).

### QA‑BE‑063 — Photos, voice notes and documents lost on a passing fault
- **Severity:** P2 · `apps/whatsapp/tasks.py`, `media_services.py`, `inbound_resilience.py`
- **Root cause:** Meta 5xx, 403 and cut‑off downloads were not caught; the last rate‑limit retry dropped the message; a killed worker lost the task; a message counted as answered before it was queued; a database outage was swallowed.
- **Fix:** passing faults are retried, then the client is answered; the task survives a killed worker; what cannot be queued goes to the dead‑letter list.

### QA‑BE‑064 — A message refused by the injection filter never appeared in the inbox
- **Severity:** P3 · `apps/whatsapp/router.py` · ordinary text such as "Security system: yes" could be refused with nobody on the team seeing it. It is now logged to the conversation.

### QA‑BE‑065 — Confirming a viewing could overwrite the client's cancellation
- **Severity:** P3 · `apps/leads/views.py` · the status is read again under a lock before it changes.

### QA‑BE‑066 — One organization without a WhatsApp number stopped every other organization's resends
- **Severity:** P2 · `apps/whatsapp/resend.py`
- **Root cause:** replies waiting to be sent again were taken out of the buffer before the organization's number was looked up. A disconnected number raised an error: its replies were lost and organizations after it in the list waited for the next run. Replies of a deleted organization would have gone out from the platform's own number.
- **Fix:** the number first; without one the replies stay until they expire (1 hour). One failing reply goes back to the buffer and the rest continue.

### QA‑BE‑067 — The same dashboard message could reach the client twice
- **Severity:** P3 · `apps/leads/messaging.py`
- **Root cause:** a repeat with the same `Idempotency-Key` was recognised only once the first was saved, after the send. A repeat during the send was sent too.
- **Fix:** the key is claimed before the send; a repeat meanwhile gets 409 `idempotency_request_in_progress`, later the first message. A failed send frees the key.
