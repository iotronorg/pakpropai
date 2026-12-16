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

### Not defects (recorded so they are not re‑investigated)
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

