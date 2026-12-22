# Security Audit — QA engagement (from 2026‑12‑15)

Reference: OWASP ASVS 5.0, tailored. Earlier reviews: `docs/development/SECURITY_REVIEW.md` (KI‑144…165 fixed; endpoint permission matrix of 427 endpoint × method pairs in the suite). This file records what this engagement checked again, how, and the result. "Code" = read the implementation; "Test" = automated test; "Live" = against the local throw‑away stack (`scripts/dev/e2e.sh`, no published ports, stub model and Meta).

## Findings this engagement

| ID | Area | Sev | Result |
|---|---|---|---|
| QA‑BE‑001 | Anti‑automation (OTP limits per number bypassed by formatting; throttle 500 on list body) | P2 | Fixed + test |
| QA‑BE‑002 | OTP attempt limit raced (parallel guesses), single use raced | P2 | Fixed + test |
| QA‑BE‑003 | Reset signed in deactivated accounts | P3 | Fixed + test |
| QA‑BE‑004 | Public webhook 500 on unsigned junk (pre‑signature parse) | P3 | Fixed + test |
| QA‑BE‑005 | Non‑object JSON → 500 across 86 raw `request.data` reads | P3 | Fixed + test |
| QA‑BE‑006 | Django 5.2.17: 9 CVEs | P1 | Pinned 5.2.20; `pip-audit` clean |
| QA‑BE‑007 | Integer params beyond bigint → `DataError` 500 (`offset`, unbounded `int_param`) | P3 | Fixed + test |
| QA‑BE‑010 | Business logic: Stripe subscription status ignored, so paid plan without payment (incomplete / unpaid / expired) | P1 | Fixed + test |
| QA‑BE‑011 | Business logic: Checkout activated before `payment_status` was paid | P2 | Fixed + test |
| QA‑BE‑012 | Business logic: one‑off Safepay / bSecure payment never lapsed | P2 | Fixed + test |
| QA‑BE‑013 | Business logic: plan from metadata not price; stale subscription end downgraded current one | P2 | Fixed + test |
| QA‑BE‑014 | Race (ASVS V2.3 business logic): duplicate deal‑lock deliveries both acted | P3 | Fixed + test |
| QA‑BE‑015 | Authorization not re‑checked at export download (removed admins kept live lead data) | P2 | Fixed + test |
| QA‑BE‑016 | CSV formula injection in compliance exports | P3 | Fixed + test |
| QA‑BE‑017 | Predictable public URL of monthly report PDFs | P2 | Fixed + test |
| QA‑BE‑018 | Confidential PDFs public without expiry; file links in WhatsApp | P2 | Private + signed expiring links (owner decision); live Cloudinary check pending |
| QA‑BE‑019 | Audit PDF unreachable in production (401 from WhatsApp, 404 signed in) | P2 | Fixed + test (functional, found in the file review) |
| QA‑BE‑020 | Client WhatsApp media (ID documents) at public URLs | P2 | Private + signed links (owner decision) |
| QA‑BE‑021 | Reviewer phone number on the public trust certificate | P3 | Fixed + test |
| QA‑BE‑022 | Document scans readable by any admin account (no platform‑role check) | P2 | Fixed + test |
| QA‑BE‑023 | Any admin account deleted any organization's listing | P2 | Fixed + test |
| QA‑BE‑024 | Any admin account transferred any organization's ownership (takeover) | **P1** | Fixed + test (view and membership rule) |
| QA‑BE‑025 | Listing private fields (seller phone, deeds, exact point) to any admin | P2 | Fixed + test |
| QA‑BE‑026 | Agent figures, verification requests, marketplace ledger to any admin | P3 | Fixed + test |
| QA‑BE‑027 | Demoted former owner kept owner rights without the organization header | P2 | Fixed + test |
| QA‑BE‑028 | Phone numbers, emails and message text in production logs | P3 | Fixed + test (masking at the log record) |
| QA‑BE‑029 | WebSocket: handshake skipped sign‑out / MFA / link‑scope / inactive checks; chat events to every member (viewers included); open sockets never re‑checked | P2 | Fixed + test |
| QA‑BE‑030 | Org owners got the platform agent serializer: agents' national / tax ids, move an agent into another organization, set ratings | P2 | Fixed + test |
| QA‑BE‑031 | API‑key inventory push skipped review markets, trial cap and listing expiry | P2 | Fixed + test |
| QA‑BE‑033 | Scheduled campaign dispatch overwrote a cancel; duplicated dispatch sent every message twice | P2 | Fixed + test |
| QA‑BE‑034 | Stored names / texts interpreted as reportlab markup in PDFs (links on the public trust certificate; PDF build aborted) | P3 | Fixed + test |
| QA‑BE‑035 | Sentry error events carried frame locals (phone numbers, message text, ID numbers); breadcrumbs and extra unmasked | P2 | Fixed + test |
| QA‑BE‑036 | Per‑IP rate limits and the auth‑failure block keyed on client‑supplied `X-Forwarded-For` (`NUM_PROXIES` unset; leftmost entry read) | P2 | Fixed + test |
| QA‑BE‑037 | Session (ASVS V7): concurrent refresh in two tabs — the loser's refusal cleared the winner's rotated cookies (signed out everywhere) | P2 | Fixed + test (backend and web) |
| **QA‑BE‑038** | Anti‑automation misfire (availability): every 401/403 fed a 5‑minute address block (lapsed cookie, permission refusal, CSRF) | **P1** | Fixed + test (only forged JWTs, wrong API keys and threat hits count) |
| QA‑BE‑039 | Authentication (ASVS V6.3): Django admin sign‑in without an attempt limit; right password confirmed before the second factor | P2 | Fixed + test |
| **QA‑BE‑040** | Anti‑automation misfire (availability): threat detector's SQL patterns matched ordinary text (`;`, `--`, "select … from", "and (") → 403 and the address block; passwords scanned | **P1** | Fixed + test (high‑confidence signatures only; secret fields skipped) |
| QA‑BE‑041 | V14.3 Data protection: personal API answers without `Cache-Control` (browser disk cache after sign‑out) | P3 | Fixed + test (`private, no-store` default on `/api/`) |

## Re‑checked, no defect found

| ASVS area | What was checked | How | Result |
|---|---|---|---|
| V6 Authentication | Password login (generic 401, inactive 403 after correct password), validators on reset/change, reset revokes all refresh tokens, change revokes all sessions (frontend tells the user) | Code, Test | OK |
| V6 / V7 Session | Refresh rotation + blacklist, `sessions.refused` (signed out elsewhere), MFA claim required to renew, inactive user refused on refresh, httpOnly cookies, CSRF enforced for cookie auth | Code | OK |
| V6 OTP | Codes stored as keyed HMAC, constant‑time compare, 5‑minute life, 10/hour issue cap per number | Code, Test | OK after QA‑BE‑001/002 |
| V8 Authorization | Enquiry threads: side resolved per user, non‑participants 404; responder scope by membership role (viewer none; agents only assigned leads) | Code | OK |
| V5 Files | Listing images: sniffed, decoded under a pixel budget, re‑encoded (metadata stripped), SHA‑256 de‑dup, per‑listing cap under a row lock; `can_manage` on upload/edit/delete; image PATCH can change caption/alt only | Code | OK |
| V1 Encoding / XSS | Frontend: only three raw‑HTML sinks: tenant CSS (hex‑validated, converted to numbers), JSON‑LD (`<` escaped), manuals (repo Markdown only) | Code | OK |
| V1 Redirects | `safeNext()`: same origin, no `//` or `/\`, no control characters, never back to `/login` | Code | OK |
| V4 API / webhooks | WhatsApp: HMAC‑SHA256 with per‑org secret, constant‑time compare, a payload mixing numbers with different secrets refused, no secret → reject (unless DEBUG) | Code, Test | OK after QA‑BE‑004 |
| V4 Payment webhooks | Stripe (subscriptions, deal lock), Safepay, bSecure (billing, deal lock): signature first, secret required, constant‑time compare; idempotency by event / order id; amounts fixed server‑side at order creation with the merchant secret; deal‑lock signatures use the deal's own org secret (only the seller can sign for its own deal) | Code, Test | OK after QA‑BE‑010…014 |
| V8 Billing authorization / V1 Redirects | Checkout, portal, invoices, payment settings need an org owner / admin; return URLs only from `ALLOWED_FRONTEND_ORIGINS`; `payments/return/` buyer or deal admin only | Code | OK |
| V12 Search input | Public search: strict ints, pydantic `allow_inf_nan=False`, unknown sort/limit refused | Code | OK |
| AI | Side‑effect tools behind `@guarded` confirmation; listing lookups scoped to the conversation's org; grounding checker re‑reads every listing fact from the DB; untrusted text neutralised | Code (existing offline evals) | OK in code; **not validated against a real model** (no key, owner deferred) |
| V13 Configuration | `check --deploy` on production settings: no issues; fails closed without the field‑encryption key; HSTS preload, secure cookies, CORS/CSRF origins | Tool, Code | OK |
| V12 SSRF | Customer URLs only through the socket‑level public‑address guard (KI‑161); all other calls to fixed provider hosts or operator settings | Code | OK |
| V11 Cryptography | Field encryption: Fernet/MultiFernet, versioned `enc1:` prefix, newest key first, fails closed in production; OTPs, recovery codes, escrow codes and fraud tokens stored as keyed HMAC (blind index); release check and the rotation command require a fixed `FIELD_HASH_KEY` so rotation cannot break lookups | Code | OK |
| V16 Logging | Personal data masked at the log record (QA‑BE‑028) | Code, Test | OK after QA‑BE‑028 |
| V5 Files (all upload paths) | Organization logo and agent photo (`SanitizedImageField`), listing images and enquiry photos (`sanitize_image`: decode, pixel budget, re‑encode), knowledge PDFs and WhatsApp documents (`sanitize_document`: type sniffing, active content, ClamAV; pypdf within page and character budgets); no other `FileField` or `request.FILES` reader | Code | OK |
| V4 WebSockets | Origin allow‑list (API hosts + web‑app origins); copilot socket: chat holder only, re‑checked per update (FBG‑154); agent room after QA‑BE‑029 | Code, Test | OK after QA‑BE‑029 |
| V8 Mass assignment | Every write operation's request schema checked for ownership, organization, status, role, plan, rating and verification fields; each one traced to its guard (BUG_TRACKER "Not defects") | Schema, Code | OK after QA‑BE‑030/031 |
| Background jobs | 41 beat entries resolve to registered tasks; no caller‑controlled ids; outbox idempotency keys for reminders and notices; compliance tasks idempotent; Celery task args redacted in Sentry (`send_default_pii=False`), not stored in results (`result_extended` off) | Tool, Code, SDK source | OK after QA‑BE‑033/035 |
| V2 / V11 Anti‑automation | Public endpoints: dedicated limits on OTP, login, reset, search, enquiries, referral; account existence visible at registration by design (login message kept) | Code | OK after QA‑BE‑036 |
| V7 Session (browser, multi‑tab) | Single‑flight refresh per tab; concurrent tabs after QA‑BE‑037; sign‑out and sign‑in reach other tabs (QA‑FE‑004); a different person signing in reloads the app | Code, Test | OK after QA‑BE‑037 / QA‑FE‑004 |
| V1 Encoding (web, session 5) | Raw HTML sinks, Markdown renderers, `href`/`src` from stored URLs (React 19.2 neutralises `javascript:`), `window.open` targets | Code | OK |
| Admin console (`/admin/`) | Second factor (T‑1011), `is_staff` only via `create_superuser`/seed, attempt limit after QA‑BE‑039 | Code, Test | OK after QA‑BE‑039 |
| Threat detector (session 6) | SQL patterns vs. 5,452 strings of product text (old 702 hits, new 0) and 16 attack payloads; tampering rule inert for API users (DRF authenticates after the middleware); header and JWT rules vs. our own tokens and `rtk_` keys | Tool, Code, Test | OK after QA‑BE‑040 |
| Client‑side storage (web, session 6) | localStorage / sessionStorage / IndexedDB / Cache Storage / service worker / React Query persistence / cookies; sign‑out cleanup; browser Sentry replay masking | Code | OK; API caching gap QA‑BE‑041 |
| V14 Dependencies | Frontend `npm audit --omit=dev`: 0; backend `pip-audit -r requirements/prod.txt`: 0 after QA‑BE‑006; `pip check` clean | Tool | OK |

## Not done (needs an environment or the owner)

- External penetration test (SEC‑PEN‑001): needs staging.
- TLS, headers and proxy settings on a real host: needs a server (PROD‑ENV‑001). Local header/CSP specs pass (frontend `tests/security/csp.spec.ts`).
- Prompt‑injection resistance against a real model (KI‑093): needs a model key.
- Load and abuse testing beyond the local run: needs staging.
- **Before the voice freeze is lifted:** `ws/voice/stream/{call_sid}/` admits any signed‑in user who knows a call id and cannot authenticate Twilio (no JWT); `ws/voice/room/{org}/` admits any member, viewers included. Inert while `feature_voice_calls` is off (no call rows); needs its own design.

### Joining without consent (2026‑12‑22)
`POST agents/team/` let an organization add any unaffiliated agent and read their phone, email and licence number (QA‑BE‑052). Retired; invitations are the only way in, apart from an applicant's own registration.

### Admin sub‑role sweep (2026‑12‑15, ASVS V8.2 / V8.3)
Every schema operation that could be filled with a real id (353 of 467) was called as a client, an AI admin and an admin with no platform role; the other 88 were read. Four defects (QA‑BE‑023…026), one of them P1. Root pattern: `role == 'admin'` treated as "platform admin" without the sub‑role the matrix requires (the same pattern as KI‑159). Remaining `role == 'admin'` checks were each traced to a sub‑role gate or a harmless answer (BUG_TRACKER, "Not defects").

### In‑organization role sweep (2026‑12‑16, ASVS V8.2)
Every operation with organization A's ids, as its owner, a viewer and a CRM operator, each with a client account and with a developer account. Client‑account staff: membership rules held everywhere. Developer‑account staff: owner rights without the header (QA‑BE‑027). After the fix the remaining 2xx/400 answers for viewers are self‑service, public, or refused further in.

### People who left an organization (session 11, 2026‑12‑22, ASVS V8.2)
Removed, moved, demoted and erased agents were checked with and without the organization header on leads and viewings, and on what is sent to them. Without the header the old assignment still opened the old agency's leads, and WhatsApp alerts kept carrying client numbers (QA‑BE‑061, P1). Fixed.
