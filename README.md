# RealTron AI — Backend API

Django REST API powering RealTron AI — the trust infrastructure layer for real estate (Pakistan first; AE, GB, US and CA markets).

WhatsApp-first · AI-powered · Modular Django monolith

**Stack:** Python 3.12 · Django 5 + DRF · PostgreSQL 15 with **pgvector** (and PostGIS in dev/test) · Redis 7 (Celery broker, cache, Channels layer) · Celery worker + beat · gunicorn (HTTP) + daphne (WebSockets) · ClamAV (upload scanning) · Prometheus/Grafana (optional).

---

## Table of Contents

- [Repository layout](#repository-layout)
- [Environment files](#environment-files)
- [Local development](#local-development)
  - [Option 1 — Docker Compose (recommended)](#option-1--docker-compose-recommended)
  - [Option 2 — Run Django on your machine](#option-2--run-django-on-your-machine)
  - [WhatsApp in local development](#whatsapp-in-local-development)
  - [Admin login](#admin-login)
  - [Useful commands](#useful-commands)
- [Testing](#testing)
- [Environment variables reference](#environment-variables-reference)
- [Production deployment](#production-deployment)
  - [How production is laid out](#how-production-is-laid-out)
  - [1. Prepare the server](#1-prepare-the-server)
  - [2. Create the production `.env`](#2-create-the-production-env)
  - [3a. Deploy through CI (recommended)](#3a-deploy-through-ci-recommended)
  - [3b. Deploy by hand](#3b-deploy-by-hand)
  - [4. HTTPS reverse proxy](#4-https-reverse-proxy)
  - [5. Backups and monitoring](#5-backups-and-monitoring)
  - [Updating and rolling back](#updating-and-rolling-back)
  - [About PaaS hosts (Render / Railway)](#about-paas-hosts-render--railway)
- [Post-deployment checklist](#post-deployment-checklist)
- [Further documentation](#further-documentation)

---

## Repository layout

| Path | What it is |
|---|---|
| `apps/` | Django apps (users, properties, leads, whatsapp, ai, billing, markets, …) |
| `config/settings/` | `base.py` (shared), `dev.py`, `test.py`, `prod.py`, `e2e.py`, `loadtest.py` |
| `Dockerfile` + `docker-compose.yml` | **Local development** image and stack (runserver, auto-reload) |
| `docker/Dockerfile.web`, `docker/Dockerfile.worker` | **Production** images (multi-stage, non-root) |
| `docker/Dockerfile.db` | Postgres 15 + pgvector (PostGIS base in dev/test) |
| `docker/docker-compose.prod.yml` | **Production** stack (db, redis, clamav, migrate, web, ws, worker, worker-hr, beat) |
| `docker/docker-compose.monitoring.yml` | Prometheus + Alertmanager + Grafana |
| `scripts/dev/test.sh` | Runs the test suite in Docker (mirrors CI) |
| `scripts/deploy/remote_deploy.sh` | Deploy script that runs on the server |
| `scripts/ops/` | Backup / restore-drill scripts |
| `.github/workflows/` | CI (`ci.yml`), deploy (`deploy.yml`), e2e, AI evals |
| `docs/runbooks/` | Deploy, backups, capacity, incident runbooks |
| `requirements/` | `base.txt`, `dev.txt`, `prod.txt` |

---

## Environment files

| File | Committed? | Purpose |
|---|---|---|
| `.env.example` | yes | Template for the app's `.env` (dev defaults; production notes inline) |
| `.env` | **no** (git- and docker-ignored) | Your real settings. Read by every app container through `env_file` |
| `.env.monitoring.example` | yes | Template for `.env.monitoring` (alert email, Grafana) |
| `.env.monitoring` | **no** | Only needed if you run the monitoring stack |
| `ops/dev-secrets/metrics_token` | yes | Dev-only, non-secret token for local Prometheus |
| `ops/secrets/` | **no** (empty in git) | Production monitoring secrets: `metrics_token`, `smtp_password` |

Never commit `.env`, `.env.monitoring` or anything in `ops/secrets/`.

---

## Local development

### Option 1 — Docker Compose (recommended)

You need only **Docker Desktop 24+** (Compose v2). Python, Postgres and Redis come from containers.

> **Apple Silicon:** the database image is `linux/amd64` (PostGIS base) and runs under emulation. The first build takes a few minutes. After that it works normally.

**1. Clone and create `.env`**

```bash
git clone git@github.com:iotronorg/pakpropai.git
cd pakpropai
cp .env.example .env
```

The defaults in `.env.example` already work with Docker Compose. Check these:

```env
SECRET_KEY=any-long-random-string-for-local-dev
DEBUG=True
DJANGO_SETTINGS_MODULE=config.settings.dev
ENVIRONMENT=development
DATABASE_URL=postgresql://realtron:realtron@db:5432/realtron   # host "db" = compose service
REDIS_URL=redis://redis:6379/0                                  # host "redis" = compose service
FRONTEND_URL=http://localhost:3000
```

Pick an AI backend:

- **Gemini (easiest):** `AI_BACKEND=gemini` and `GEMINI_API_KEY=<key from aistudio.google.com>`.
- **Fully offline:** keep `AI_BACKEND=local` and run [Ollama](https://ollama.com) on your machine (`ollama pull qwen2.5:7b && ollama pull llava:7b`). The containers reach it at `OLLAMA_BASE_URL=http://host.docker.internal:11434`.

Every other integration is optional in dev and switches off when its variables are blank: WhatsApp, Stripe, Safepay/bSecure, Cloudinary (falls back to `media/` on disk), Twilio, email (dev prints mail to the console), FCM push, ClamAV and OpenTelemetry. You don't need `FIELD_ENCRYPTION_KEYS` in dev, because a key is derived from `SECRET_KEY`.

**2. Start the stack**

```bash
docker compose up --build
```

| Service | Role | Port |
|---|---|---|
| `db` | Postgres 15 + PostGIS + pgvector (`docker/Dockerfile.db`) | 5432 |
| `redis` | Redis 7 | 6379 |
| `web` | `migrate`, then `runserver` (auto-reload, source bind-mounted) | 8000 |
| `worker` | Celery worker (queues `default,high-resource,outbound`) | — |
| `beat` | Celery beat (DB scheduler) | — |
| `prometheus` / `alertmanager` / `grafana` | Optional observability | 9090 / 9093 / 3001 (admin/admin) |

To skip the observability containers, start only the app: `docker compose up --build db redis web worker beat`.

> In dev settings, Celery tasks run **eagerly inside the web process** (`CELERY_TASK_ALWAYS_EAGER=True`), so the worker isn't strictly needed. It's included so the stack matches production.

**3. Check it's running**

```bash
curl http://localhost:8000/health/          # JSON with database / redis / AI checks
```

- API root: `http://localhost:8000/api/v1/`
- OpenAPI schema: `http://localhost:8000/api/v1/schema/` (open to staff unless `OPENAPI_SCHEMA_PUBLIC=True`)
- Django admin: `http://localhost:8000/admin/`

**4. Load demo data and an admin user**

```bash
docker compose exec web python manage.py seed_data          # platform staff, one organization with its members, clients, 5 listings, 10 leads
docker compose exec web python manage.py ingest_knowledge --market-packs   # AI knowledge base (needs an embedding provider)
```

Or create your own superuser (the login field is the phone number):

```bash
docker compose exec web python manage.py createsuperuser
```

See [Admin login](#admin-login) for how to log in with each of them.

**5. Stop**

```bash
docker compose down        # keep data
docker compose down -v     # delete DB / media volumes too (clean slate)
```

**WhatsApp:** it is off by default. See [WhatsApp in local development](#whatsapp-in-local-development) to try it without a Meta account, or to connect a real test number.

### Option 2 — Run Django on your machine

Use this if you want a local virtualenv (for IDE debugging, for example). You still need Postgres **with the `vector` extension** (and `pg_trgm`, which ships with Postgres) and Redis. The simplest way is to run just those two from compose:

```bash
docker compose up -d db redis
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements/dev.txt
```

In `.env`, point at `localhost` instead of the compose service names:

```env
DATABASE_URL=postgresql://realtron:realtron@localhost:5432/realtron
REDIS_URL=redis://localhost:6379/0
OLLAMA_BASE_URL=http://localhost:11434
```

Then:

```bash
python manage.py migrate
python manage.py runserver                 # http://localhost:8000
# optional, in other terminals (dev runs tasks eagerly anyway):
celery -A config worker -l info -Q default,high-resource,outbound
celery -A config beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler
# WebSockets: runserver serves /ws/ through Channels (daphne is installed)
```

If you use your own Postgres instead of the compose one, install pgvector first (`brew install pgvector` or your distro's `postgresql-15-pgvector`). The migrations run `CREATE EXTENSION vector`, which needs superuser rights on that database.

### WhatsApp in local development

The webhook is `POST /api/v1/whatsapp/webhook/`. Meta sends incoming messages there, and the app answers through the Cloud API (`WA_API_URL`, by default `https://graph.facebook.com/v20.0`).

These are the variables it uses, as they come in `.env.example`:

| Variable | Local dev value |
|---|---|
| `WA_VERIFY_TOKEN` | Any string. Meta sends it back when you register the webhook. |
| `WA_APP_SECRET` | Blank, or the app secret from Meta → App settings → Basic. When it's blank and `DEBUG=True`, the webhook **skips the signature check**. With a value, every POST must carry a valid `X-Hub-Signature-256`. |
| `WA_ACCESS_TOKEN` | Blank, or a token from Meta → WhatsApp → API Setup. The temporary token there expires after 24 hours. |
| `WA_PHONE_NUMBER_ID` | The **Phone number ID** from API Setup. This is not the phone number itself. |
| `WA_API_URL` | Leave it unset to send through Meta. Point it at the local stub (option A) to see replies without Meta. |
| `WA_OTP_TEMPLATE_NAME` | Blank in dev. With `DEBUG=True`, OTP codes are printed in the web logs. |
| `WHATSAPP_PUBLIC_NUMBER` | Optional, E.164 (e.g. `+923001234567`). It shows the "Ask on WhatsApp" button on listings. |
| `PUBLIC_API_URL` | Your tunnel URL when you use a tunnel, so that image links in WhatsApp cards can be reached from outside. |

> Values saved on the admin **Settings** page (`wa_access_token`, `wa_phone_number_id`, …) **take precedence over `.env`**. If a change in `.env` seems to have no effect, clear those values in Settings. After any change to `.env`, **recreate** the containers: `docker compose up -d --force-recreate web worker`. `docker compose restart` does not re-read `.env`. The app also caches these values for 60 seconds.

#### Platform WhatsApp number with Docker (step by step)

The platform has its own number, **+1 555-847-2883**, on the Meta app **pakpropai**. It's used only for platform traffic: login codes, user notifications, the "Ask on WhatsApp" fallback on listings, and people who write to that number. Organizations never send from it. Each one connects its own number (see *Per-organization numbers* under Troubleshooting below).

Meta's side is already done: the number is registered, its account is linked to the pakpropai app, the app is live, and the webhook listens for `messages`. You need these steps on your machine:

**1. Put the values in `.env`.** Copy the WhatsApp block from `.env.example`. The non-secret lines are already filled in:

```env
WA_PHONE_NUMBER_ID=1559244347270773
WHATSAPP_PUBLIC_NUMBER=+15558472883
WA_VERIFY_TOKEN=pick-a-long-random-string
```

Then add the two secrets. They go in `.env` only, never in `.env.example` or git:

```env
WA_APP_SECRET=<App Dashboard → pakpropai → App settings → Basic → App secret>
WA_ACCESS_TOKEN=<permanent System User token, see below>
```

To get the token, go to **Business Settings → Users → System users**, pick the system user, and use **Assign assets** to add the *pakpropai* app and the *iotronai* WhatsApp account, both with full control. Then choose **Generate token** for the pakpropai app with the permissions `whatsapp_business_messaging`, `whatsapp_business_management` and `business_management`. Don't use the token from the API Setup page, because it expires after 24 hours.

**2. Start the backend, or recreate it after editing `.env`:**

```bash
docker compose up -d --build db redis web worker beat     # first time
docker compose up -d --force-recreate web worker          # after changing .env
docker compose exec web python -c "from apps.config.services import SystemConfigService as S; print(S.get('wa_phone_number_id'))"
# prints 1559244347270773. If it prints something else, the admin Settings page holds an old value: clear it.
```

**3. Open a tunnel to port 8000.** Meta has to reach your laptop, so follow [Exposing port 8000 with ngrok](#exposing-port-8000-with-ngrok):

```bash
ngrok http --url=your-name.ngrok-free.app 8000
curl "https://your-name.ngrok-free.app/api/v1/whatsapp/webhook/?hub.mode=subscribe&hub.verify_token=<WA_VERIFY_TOKEN>&hub.challenge=ok"   # prints: ok
```

**4. Point Meta's webhook at the tunnel.** In the App Dashboard, open **pakpropai → WhatsApp → Configuration → Edit**:
- Callback URL: `https://your-name.ngrok-free.app/api/v1/whatsapp/webhook/`
- Verify token: the same `WA_VERIFY_TOKEN` as in `.env`

Click **Verify and save**, and keep the `messages` field subscribed.

> ⚠️ The app has **one** callback URL. While it points at your laptop, staging receives nothing from this number, so set it back when you're done. To avoid that, create a second Meta app for local testing.

**5. Test it.**
- **Incoming:** send "hi" from your own WhatsApp to **+1 555-847-2883**, and watch `docker compose logs -f web worker`. You should see the webhook POST, and the assistant's reply arrives on your phone. In dev, Celery tasks run inside `web`, so most of the log lines are there. You can also see each request Meta sent at `http://localhost:4040`.
- **Signature check:** with `WA_APP_SECRET` set, a POST that isn't from Meta gets `403`. That's expected: the curl test from option A only works while the secret is blank.
- **Login codes:** keep `WA_OTP_TEMPLATE_NAME` blank in dev, and the code is printed in the web logs. Sending real codes by WhatsApp needs an approved *Authentication* template on the iotronai account, whose name goes in `WA_OTP_TEMPLATE_NAME`. There isn't one yet.
- **Notifications from the platform:** free-form messages can only go to someone who wrote to the number in the last 24 hours. Outside that window, Meta accepts only approved templates.

**6. When you're done,** stop ngrok and point the callback URL back to staging, if staging uses this app.

#### Option A — Without a Meta account (stub API + curl)

This sends a fake incoming message to the real webhook. The replies go to a small local stub (`scripts/e2e/stub_server.py`, port 9000) instead of Meta, and you can read them there.

1. Start the stub in its own terminal:

   ```bash
   python3 scripts/e2e/stub_server.py
   ```

2. In `.env`, set these, then run `docker compose up -d --force-recreate web worker`:

   ```env
   WA_APP_SECRET=                                  # blank: signature check skipped (DEBUG only)
   WA_ACCESS_TOKEN=local-dev-token                 # any value, the stub ignores it
   WA_PHONE_NUMBER_ID=local-number
   WA_API_URL=http://host.docker.internal:9000/wa  # Docker Compose
   # WA_API_URL=http://localhost:9000/wa           # Option 2 (Django on your machine)
   ```

3. Send a message as if a user had written to your number. The `id` must be new on each call, because repeated ids are dropped for 48 hours:

   ```bash
   curl -X POST http://localhost:8000/api/v1/whatsapp/webhook/ \
     -H 'Content-Type: application/json' \
     -d '{
       "object": "whatsapp_business_account",
       "entry": [{"changes": [{"field": "messages", "value": {
         "messaging_product": "whatsapp",
         "metadata": {"phone_number_id": "local-number"},
         "contacts": [{"profile": {"name": "Test User"}, "wa_id": "923001234567"}],
         "messages": [{"from": "923001234567", "id": "wamid.local-'"$(date +%s)"'",
                       "timestamp": "'"$(date +%s)"'", "type": "text",
                       "text": {"body": "I am looking for a 3 bed house in Lahore"}}]
       }}]}]
     }'
   ```

   The webhook answers `{"status": "ok"}`. Then follow the processing with `docker compose logs -f web worker`.

4. See what the app sent back:

   ```bash
   curl http://localhost:9000/sent
   ```

   The stub keeps only text and template messages. Images and interactive cards are accepted but not listed.

For the full scripted run (daphne, real Celery workers and this stub), use `scripts/dev/e2e.sh`.

#### Option B — A real WhatsApp test number (Meta + tunnel)

1. **Create the app.** At [developers.facebook.com](https://developers.facebook.com), create an app of type *Business* and add the **WhatsApp** product. Meta gives you a free test number.
2. **Copy the credentials.** From WhatsApp → **API Setup**, copy the *temporary access token* and the *Phone number ID*. Under **To**, add your own phone as a recipient and confirm the code Meta sends you; the test number can only message recipients on that list. From **App settings → Basic**, copy the *App secret*.
3. **Fill in `.env`**, then run `docker compose up -d --force-recreate web worker`:

   ```env
   WA_VERIFY_TOKEN=pick-any-string
   WA_APP_SECRET=<app secret>
   WA_ACCESS_TOKEN=<temporary or system-user token>
   WA_PHONE_NUMBER_ID=<phone number id>
   # WA_API_URL must be unset (remove the stub value from option A)
   ```

4. **Open a tunnel** to port 8000 with ngrok (see [Exposing port 8000 with ngrok](#exposing-port-8000-with-ngrok) below), or with `cloudflared tunnel --url http://localhost:8000`. Dev settings allow any host, so the tunnel's domain works without other changes. Set `PUBLIC_API_URL=https://<tunnel>` if you want images in cards to load.
5. **Register the webhook.** In WhatsApp → **Configuration**, set the callback URL to `https://<tunnel>/api/v1/whatsapp/webhook/` and the verify token to the same `WA_VERIFY_TOKEN`. Click **Verify and save**, then subscribe to the **`messages`** field. You can check verification yourself:

   ```bash
   curl "http://localhost:8000/api/v1/whatsapp/webhook/?hub.mode=subscribe&hub.verify_token=pick-any-string&hub.challenge=ok"   # prints: ok
   ```

6. **Send a message** from your phone to the test number. The app can answer freely within 24 hours of your last message. Outside that window, Meta accepts only approved templates.

#### Exposing port 8000 with ngrok

You need ngrok only for option B, where Meta must reach your webhook from the internet. Option A runs entirely on `localhost`. ngrok runs on your machine, not in a container, and the same steps work for Docker Compose and for Option 2, because both serve the API on port 8000.

1. **Install it and add your token.** The token is free from [dashboard.ngrok.com](https://dashboard.ngrok.com) → *Your Authtoken*, and you add it only once:

   ```bash
   brew install ngrok            # macOS; other systems: https://ngrok.com/download
   ngrok config add-authtoken <your-authtoken>
   ```

2. **Reserve a free static domain (recommended).** In the dashboard, go to *Domains* and claim your free domain (e.g. `your-name.ngrok-free.app`). The address then stays the same on every run, so you register the Meta callback once. Without it, ngrok gives you a new random address each time.

3. **Let the backend accept the ngrok domain.** The backend routes requests by domain, so that organizations can use their own. A host it doesn't know gets **`404 "Domain not recognized."`** on every path except `/health/`. Make your ngrok domain the platform domain in `.env`, then run `docker compose up -d --force-recreate web worker`:

   ```env
   REALTRON_PLATFORM_DOMAIN=your-name.ngrok-free.app
   ```

   Then start the API (`docker compose up` or `python manage.py runserver`), followed by the tunnel:

   ```bash
   ngrok http --url=your-name.ngrok-free.app 8000     # with a static domain
   # ngrok http 8000                                  # without one: copy the https://….ngrok-free.app address it prints
   ```

4. **Check the tunnel reaches the app:**

   ```bash
   curl https://your-name.ngrok-free.app/health/
   curl "https://your-name.ngrok-free.app/api/v1/whatsapp/webhook/?hub.mode=subscribe&hub.verify_token=<WA_VERIFY_TOKEN>&hub.challenge=ok"   # prints: ok
   ```

   If `/health/` works but the webhook gives `404 Domain not recognized`, `REALTRON_PLATFORM_DOMAIN` isn't set to the ngrok domain, or the containers weren't recreated. `403` means the token doesn't match `.env`. If the token has characters like `@`, `&`, `#` or spaces, let curl encode it: `curl -G https://…/api/v1/whatsapp/webhook/ --data-urlencode "hub.mode=subscribe" --data-urlencode "hub.verify_token=<token>" --data-urlencode "hub.challenge=ok"`.

5. **Use the address:**
   - Meta → WhatsApp → **Configuration** → callback URL `https://your-name.ngrok-free.app/api/v1/whatsapp/webhook/`
   - `.env` → `PUBLIC_API_URL=https://your-name.ngrok-free.app`, then `docker compose up -d --force-recreate web worker`

6. **Inspect and replay webhooks.** Open `http://localhost:4040` while ngrok runs. It shows every request Meta sent, with headers, body and your app's response. **Replay** sends a request again, which helps while you debug a handler. A plain replay keeps Meta's signature, so it passes the signature check, but the app drops it as a duplicate because the message `id` was already processed (ids are remembered for 48 hours). To run a handler again, send a new message from your phone. You can also use *Replay with modifications* and change the `id`, but only while `WA_APP_SECRET` is blank, because editing the body breaks the signature.

Keep the ngrok terminal open while you test. When ngrok stops, Meta's deliveries fail. Meta retries for a while and may then turn the webhook off, so verify and save it again when you come back.

**Troubleshooting**

- **Webhook returns 403:** on GET, the verify token doesn't match. On POST, the `X-Hub-Signature-256` signature doesn't match `WA_APP_SECRET`, or the secret on the admin Settings page differs from the one Meta signs with.
- **The message arrives but no reply comes:** check the worker logs. A `401` from Meta means the token has expired (temporary tokens last 24 hours). A failed send is buffered and resent for up to `WA_RESEND_MAX_AGE_SECONDS` (default 1 hour).
- **The tunnel URL changed:** without a static domain, ngrok gives a new URL each run. Update the callback URL in Meta and `PUBLIC_API_URL` each time, or reserve the free static domain (step 2 above).
- **ngrok shows a `502`/`ERR_NGROK_8012` page:** the tunnel is up but nothing answers on port 8000. Start the API, or check that you tunnelled port 8000.
- **Per-organization numbers:** developer/admin users can also save an organization's own credentials through `/api/v1/whatsapp/config/` (plus `config/verify/` and `config/test-message/`). An organization sends **only** from its own number. Without an active configuration its WhatsApp sends are refused (`409 whatsapp.not_configured`). Campaigns fail, and queued messages are marked failed. It never falls back to the platform number. The `WA_*` values are the platform's own number, used only for platform traffic: login codes, user notifications, the "Ask on WhatsApp" fallback and chats on the platform number.

### Admin login

There is **no default username or password**. The username is always a **phone number** (the user model has no separate username field). There are two ways to log in as admin. `createsuperuser` makes a platform **super admin** (`role=admin`, `platform_role=super_admin`), the same access as the seeded one.

**1. Django admin panel (`/admin/`): phone + password**

Create a superuser. You'll be asked for a phone number in international format (e.g. `+923001234567`) and a password you choose:

```bash
docker compose exec web python manage.py createsuperuser
```

Then open http://localhost:8000/admin/ and log in with that phone number and password.

**2. App / API as admin: password or one-time code (OTP)**

The frontend takes the phone number (or email) and password, or a one-time code. For a code, you request a code (`POST /api/v1/auth/otp/send/`) and then verify it (`POST /api/v1/auth/otp/verify/`). With `DEBUG=True`, **the code is printed in the web logs**, so you don't need WhatsApp:

```bash
docker compose exec web python manage.py seed_data      # once: creates the demo users
curl -X POST http://localhost:8000/api/v1/auth/otp/send/ \
  -H "Content-Type: application/json" -d '{"phone": "+923000000001"}'
docker compose logs web | grep "OTP for"                # copy the code
```

Enter the code in the frontend, or send it to `/api/v1/auth/otp/verify/`. A superuser created with `createsuperuser` can log in this way too, using its phone number.

`seed_data` creates an account for every platform role, an organization with a member for each organization role, and two clients. Phones, emails, roles and the password are in [docs/DEMO_ACCOUNTS.md](docs/DEMO_ACCOUNTS.md).

In **production**, the steps are the same, but the code arrives by WhatsApp, which needs the `WA_*` settings and an approved OTP template. Create the superuser with a strong password (see [Post-deployment checklist](#post-deployment-checklist)). `seed_data` refuses to run in production (it needs `DEBUG`), because its password is public.

### Useful commands

```bash
docker compose exec web python manage.py migrate
docker compose exec web python manage.py makemigrations <app>
docker compose exec web python manage.py shell
docker compose exec web python manage.py check
docker compose exec web python manage.py spectacular --file openapi.yaml   # export the API schema
docker compose exec web python manage.py seed_staging --market AE          # per-market staging data (PK, AE, GB, US, CA, all)
docker compose exec web python manage.py import_fx_rates                   # FX rates (ECB; PKR entered by hand)
docker compose logs -f web worker beat
docker compose up --build                                                  # after changing requirements
```

---

## Testing

The suite (over 3,000 tests in `tests/` and `apps/`) needs Postgres with pgvector and PostGIS, plus Redis. The script below creates throwaway containers for them and runs pytest inside the dev image. It's the same setup CI uses.

```bash
scripts/dev/test.sh                                # full suite
scripts/dev/test.sh tests/test_listing_contract.py -x   # any pytest arguments
scripts/dev/test.sh -k otp -q
REBUILD=1 scripts/dev/test.sh                      # rebuild images after a requirements change
```

The env values in the script are CI placeholders, not secrets. To clean up afterwards:

```bash
docker rm -f pakpropai-test-pg pakpropai-test-redis && docker network rm pakpropai-test-net
```

**Running pytest from your own virtualenv** (with `docker compose up -d db redis` running):

```bash
pip install -r requirements/dev.txt pytest pytest-django pytest-cov
export DJANGO_SETTINGS_MODULE=config.settings.test SECRET_KEY=test-only \
       DATABASE_URL=postgresql://realtron:realtron@localhost:5432/realtron \
       REDIS_URL=redis://localhost:6379/0 AI_BACKEND=local WA_VERIFY_TOKEN=ci-token DEBUG=False
pytest tests/ apps/ -q
```

**What CI also checks** (`.github/workflows/ci.yml`). Run these before pushing:

```bash
python manage.py makemigrations --check --dry-run      # no missing migrations
python manage.py spectacular --validate --file openapi.yaml
bandit -r apps/ -ll                                    # CI fails on MEDIUM/HIGH
pip-audit -r requirements/prod.txt
```

There are also an end-to-end journey (`scripts/dev/e2e.sh`), k6 load tests (`load_tests/`, see `docs/runbooks/load-test.md`) and a smoke test against a deployed URL (`STAGING_URL=https://… python scripts/smoke_test.py`).

---

## Environment variables reference

`.env.example` lists every variable with comments. These are the ones that matter most.

### Core (all environments)

| Variable | Dev | Production |
|---|---|---|
| `SECRET_KEY` | any string | **50+ random characters** (`python -c "import secrets; print(secrets.token_urlsafe(64))"`) |
| `DEBUG` | `True` | `False` |
| `DJANGO_SETTINGS_MODULE` | `config.settings.dev` | `config.settings.prod` (the prod images set it) |
| `ENVIRONMENT` | `development` | `production` or `staging` |
| `ALLOWED_HOSTS` | ignored in dev (`*`) | `api.yourdomain.com,localhost`. **Keep `localhost`**: the in-container health probe uses it |
| `DATABASE_URL` | `postgresql://realtron:realtron@db:5432/realtron` | `postgresql://realtron:<POSTGRES_PASSWORD>@db:5432/realtron` |
| `REDIS_URL` | `redis://redis:6379/0` | `redis://redis:6379/0` |
| `FRONTEND_URL` | `http://localhost:3000` | `https://app.yourdomain.com` (CORS + CSRF) |
| `BASE_URL` | `http://localhost:8000` | `https://api.yourdomain.com` |
| `REALTRON_PLATFORM_DOMAIN` | unset (`localhost` always works); your ngrok domain while tunnelling | the API's own domain or its parent, e.g. `yourdomain.com`. **Any other host gets `404 Domain not recognized`**, Meta's and Stripe's webhook calls included |

### Required in production only

`manage.py check_release` checks these. The deploy refuses to switch builds while any check FAILs.

| Variable | How to generate / set |
|---|---|
| `POSTGRES_PASSWORD` (+ optional `POSTGRES_USER`, `POSTGRES_DB`, default `realtron`) | Read by the `db` container in `docker-compose.prod.yml`. Must match `DATABASE_URL` |
| `FIELD_ENCRYPTION_KEYS` | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Comma-separated, newest first. **Back it up. If you lose it, the encrypted data can't be recovered** |
| `FIELD_HASH_KEY` | A fixed random string (`secrets.token_urlsafe(48)`). Never change it |
| `AUDIT_CHAIN_KEY` | A random string **different from `SECRET_KEY`** |
| `PROMETHEUS_METRICS_TOKEN` | 16+ random characters (same value as `ops/secrets/metrics_token` for monitoring) |
| `PROMETHEUS_ALLOWED_IPS` | Addresses allowed to scrape `/metrics/`. Must **not** contain `0.0.0.0` |
| `DEFAULT_MARKET` | `PK` (default), `AE`, `GB`, `US` or `CA` |
| AI provider | `AI_BACKEND=gemini` + `GEMINI_API_KEY` (or `AI_PROVIDER_ORDER` with OpenAI/Ollama keys). `local` must not point at the container itself |
| `OPENAPI_SCHEMA_PUBLIC` | `False` in production (may be `True` on staging) |

Recommended (the check only warns without them): `EMAIL_HOST` (+ SMTP settings), `SENTRY_DSN`, `CLOUDINARY_*`, Stripe keys with `STRIPE_WEBHOOK_SECRET` (live key `sk_live_…` in production). `APP_VERSION` is baked into the image by CI.

### Integrations (optional, off when blank)

| Area | Variables |
|---|---|
| WhatsApp Cloud API | `WA_VERIFY_TOKEN`, `WA_APP_SECRET`, `WA_ACCESS_TOKEN`, `WA_PHONE_NUMBER_ID`, `WA_OTP_TEMPLATE_NAME`, `WHATSAPP_PUBLIC_NUMBER`, `WHATSAPP_AGENT_TEMPLATES` |
| AI | `AI_BACKEND`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `LOCAL_MODEL`, `LOCAL_VISION_MODEL`, `OLLAMA_BASE_URL` |
| Media storage | `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` (blank = local `media/` volume) |
| Billing | `STRIPE_*` (AE/GB/US/CA), `SAFEPAY_*`, `BSECURE_*` |
| Email | `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` |
| Push | `FCM_PROJECT_ID`, `FCM_SERVICE_ACCOUNT_JSON` |
| Voice | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_PHONE_NUMBER` |
| Geocoding | `GEOCODING_ENABLED`, `GOOGLE_MAPS_API_KEY` |
| Upload scanning | `CLAMAV_HOST` (the prod compose sets `clamav`; blank = off) |
| Cookies across subdomains | `AUTH_COOKIE_DOMAIN=.yourdomain.com`, `ALLOWED_FRONTEND_ORIGINS` |
| Tracing / errors | `OTEL_*`, `SENTRY_DSN` |
| Regional DBs | `EU_DATABASE_URL`, `UK_DATABASE_URL`, `UAE_DATABASE_URL` (blank = single DB) |
| Server sizing | `PG_SHARED_BUFFERS`, `PG_EFFECTIVE_CACHE_SIZE`, `PG_WORK_MEM`, `PG_MAX_CONNECTIONS`, `GUNICORN_WORKERS`, `GUNICORN_THREADS`, `WEB_PORT` (8000), `WS_PORT` (8001). See `docs/runbooks/capacity.md` |

You can also enter many credentials (WhatsApp, Gemini, Stripe, …) in the admin **Settings** page after deploy. Values stored in the database take precedence over env vars, and the secret ones are encrypted at rest.

---

## Production deployment

The supported target is **one Linux server per environment (staging, production) running Docker Compose**. GitHub Actions deploys to it over SSH, and a reviewer approves each production deploy. The full runbook is [`docs/runbooks/deploy.md`](docs/runbooks/deploy.md), and the pre-launch list is [`docs/development/GO_LIVE_CHECKLIST.md`](docs/development/GO_LIVE_CHECKLIST.md).

### How production is laid out

`docker/docker-compose.prod.yml` runs:

| Service | Image | Role |
|---|---|---|
| `db` | `realtron-db:current` (Postgres 15.20 + pgvector) | Database (volume `postgres_data`) |
| `redis` | `redis:7-alpine` | Broker, cache, channel layer (AOF on, `volatile-lru`) |
| `clamav` | `clamav/clamav:1.4` | Scans uploaded PDFs (fails closed) |
| `migrate`, `migrate-eu`, `migrate-uk` | web image | One-shot migrations, run before the app starts |
| `web` | `docker/Dockerfile.web` | gunicorn gthread (2×8), runs `collectstatic` on start, port `WEB_PORT` (8000, on 127.0.0.1 only) |
| `ws` | web image, `WEB_SERVER=daphne` | WebSockets under `/ws/`, port `WS_PORT` (8001, on 127.0.0.1 only) |
| `worker` | `docker/Dockerfile.worker` | Celery, queues `default,outbound` |
| `worker-hr` | worker image | Celery, queue `high-resource` (WhatsApp processing, STT, ML). **Required**: without it, WhatsApp messages are never answered |
| `beat` | worker image | Celery beat |

### 1. Prepare the server

- Linux host with **Docker Engine + Compose plugin** (`curl -fsSL https://get.docker.com | sh`). Size it with `docs/runbooks/capacity.md`. 4 vCPU / 8 GB is a sensible start, and ClamAV alone needs about 2 GB.
- Open only 80/443 to the public, plus SSH from where you need it. Keep 8000/8001 closed (the proxy reaches them on `127.0.0.1`).
- Create a deploy user in the `docker` group, with a dedicated SSH key (`ssh-keygen -t ed25519 -f realtron-deploy`).
- Create the deploy directory, e.g. `/srv/realtron`, owned by that user.

### 2. Create the production `.env`

In `/srv/realtron/.env` (mode 600), start from `.env.example` and set at least:

```env
SECRET_KEY=<50+ random chars>
DEBUG=False
DJANGO_SETTINGS_MODULE=config.settings.prod
ENVIRONMENT=production
ALLOWED_HOSTS=api.yourdomain.com,localhost
FRONTEND_URL=https://app.yourdomain.com
BASE_URL=https://api.yourdomain.com
AUTH_COOKIE_DOMAIN=.yourdomain.com

POSTGRES_PASSWORD=<strong password>
DATABASE_URL=postgresql://realtron:<same password>@db:5432/realtron
REDIS_URL=redis://redis:6379/0

FIELD_ENCRYPTION_KEYS=<fernet key>
FIELD_HASH_KEY=<random, never changes>
AUDIT_CHAIN_KEY=<random, not SECRET_KEY>
PROMETHEUS_METRICS_TOKEN=<random, 16+ chars>
PROMETHEUS_ALLOWED_IPS=127.0.0.1,::1
DEFAULT_MARKET=PK
OPENAPI_SCHEMA_PUBLIC=False

AI_BACKEND=gemini
GEMINI_API_KEY=<key>
# + WhatsApp, Cloudinary, email, Sentry, Stripe/Safepay … as needed
```

Store copies of `FIELD_ENCRYPTION_KEYS`, `FIELD_HASH_KEY`, `AUDIT_CHAIN_KEY` and the DB password in your password manager or secret store. **CI never copies `.env`**, so it only ever lives on the server.

### 3a. Deploy through CI (recommended)

Pipeline (`ci.yml` → `deploy.yml`): a push to `main` that passes the security scan and tests builds the images **once** and pushes them to GHCR (`ghcr.io/<repo>/{web,worker,db}:<sha>`). It then deploys them to **staging** and smoke-tests it, waits for a **reviewer to approve** `production`, and deploys the same images there.

One-time GitHub setup (**Settings → Environments**), done for `staging` and `production`:

| Kind | Name | Value |
|---|---|---|
| Secret | `SSH_HOST`, `SSH_USER`, `SSH_PRIVATE_KEY` | Server and deploy key |
| Secret | `SSH_KNOWN_HOSTS` | Output of `ssh-keyscan -t ed25519 <host>` (check the fingerprint) |
| Secret | `DEPLOY_DIR` | e.g. `/srv/realtron` |
| Secret | `REGISTRY_USER`, `REGISTRY_TOKEN` | GHCR token with `read:packages` only |
| Secret | `SMOKE_WA_VERIFY_TOKEN` | Optional, for the webhook probe |
| Variable | `PUBLIC_URL` | `https://api.yourdomain.com` |
| Variable | `COMPOSE_EXTRA_FILES` | Optional, e.g. `docker/docker-compose.monitoring.yml` |

On `production`, add **Required reviewers** (CI refuses to deploy production without them). If the gate can't read the environment, add the repository secret `ENVIRONMENTS_READ_TOKEN`.

On the server, `remote_deploy.sh` pulls the images, starts db and redis, migrates and runs `check_release`. It stops there with nothing switched if either fails. Next it refreshes the knowledge base, starts the new containers and waits for `/health/` to report the new version. **If health never comes, it rolls back** to the previous tag.

Before the first deploy, run the release check by hand:

```bash
cd /srv/realtron
docker compose -p realtron --env-file .env -f docker/docker-compose.prod.yml \
  run --rm --no-deps migrate python manage.py check_release
```

To approve a production deploy: **Actions → RealTron AI — CI/CD → the run → Review deployments → production → Approve**.

### 3b. Deploy by hand

Without CI (a first trial on a fresh server, for example), build from source on the server:

```bash
git clone git@github.com:iotronorg/pakpropai.git /srv/realtron && cd /srv/realtron
# create .env as in step 2
docker compose -p realtron --env-file .env -f docker/docker-compose.prod.yml build
docker compose -p realtron --env-file .env -f docker/docker-compose.prod.yml up -d
docker compose -p realtron --env-file .env -f docker/docker-compose.prod.yml ps
curl -H "Host: localhost" http://127.0.0.1:8000/health/
```

`--env-file .env` is required. Without it, Compose looks for variables in `docker/`, and `POSTGRES_PASSWORD` comes out blank.

### 4. HTTPS reverse proxy

The proxy needs **two upstreams**: `/ws/` goes to `ws` (8001), and everything else goes to `web` (8000). gunicorn can't serve WebSockets.

```nginx
server {
    listen 443 ssl http2;
    server_name api.yourdomain.com;
    ssl_certificate     /etc/letsencrypt/live/api.yourdomain.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/api.yourdomain.com/privkey.pem;
    client_max_body_size 20M;

    location /ws/ {
        proxy_pass http://127.0.0.1:8001;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 1h;
    }
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;        # chat answers stream (text/event-stream)
        proxy_read_timeout 130s;
    }
}
server { listen 80; server_name api.yourdomain.com; return 301 https://$host$request_uri; }
```

Get a certificate with `sudo certbot --nginx -d api.yourdomain.com`. With Caddy, use `handle /ws/* { reverse_proxy 127.0.0.1:8001 }` and `handle { reverse_proxy 127.0.0.1:8000 }`. `X-Forwarded-Proto` is required: production redirects everything except `/health/` and `/metrics/` to HTTPS.

### 5. Backups and monitoring

- **Backups:** CI copies `scripts/ops/*` and the systemd units to `DEPLOY_DIR/ops/`. Follow [`docs/runbooks/backups.md`](docs/runbooks/backups.md) to create the GPG passphrase, `backup.env` and the S3 upload, and to enable `realtron-backup.timer` (daily encrypted `pg_dump`) and `realtron-restore-drill.timer` (monthly). Targets: RPO 24 h, RTO 4 h.
- **Monitoring:** copy `.env.monitoring.example` to `.env.monitoring`. Put `metrics_token` (same as `PROMETHEUS_METRICS_TOKEN`) and `smtp_password` in `ops/secrets/`, then run:
  ```bash
  docker compose -p realtron --env-file .env --env-file .env.monitoring \
    -f docker/docker-compose.prod.yml -f docker/docker-compose.monitoring.yml up -d
  ```
  Only Grafana should be published, behind HTTPS. Set `COMPOSE_EXTRA_FILES` so CI deploys keep it running.

### Updating and rolling back

- **CI:** merge to `main`, and the pipeline does the rest. Migrations must stay expand-only so the previous build still runs on the new schema.
- **Manual rollback:** run this on the server in `DEPLOY_DIR` (`cat .deployed_tag` shows the current build):
  ```bash
  IMAGE_TAG=<previous sha> WEB_IMAGE=ghcr.io/<repo>/web WORKER_IMAGE=ghcr.io/<repo>/worker sh remote_deploy.sh
  ```
- **Logs:** `docker compose -p realtron --env-file .env -f docker/docker-compose.prod.yml logs web --tail 200` (or `ws`, `worker`, `worker-hr`, `beat`).
- Take a database backup before any release that contains data migrations.

### About PaaS hosts (Render / Railway)

The `Procfile` (web / worker / beat) still works on Heroku-style hosts, but that setup is **not** the supported one. To match production you'd also need to:

- add a separate **daphne** service for `/ws/` (`WEB_SERVER=daphne` with `docker/Dockerfile.web`) and route `/ws/` to it;
- use a Postgres that has the **pgvector** extension;
- run `python manage.py migrate` and `check_release` as a release step;
- set every production variable listed above;
- either provide ClamAV (`CLAMAV_HOST`) or accept unscanned uploads.

---

## Post-deployment checklist

1. **Health:** `curl https://api.yourdomain.com/health/`. All checks should be ok, and the version should be the deployed sha.
2. **Admin user:**
   ```bash
   docker compose -p realtron --env-file .env -f docker/docker-compose.prod.yml run --rm --no-deps migrate python manage.py createsuperuser
   ```
3. **Platform settings:** log in to the frontend as admin → **Settings**. Enter the WhatsApp, Gemini and payment credentials, check the feature flags, and confirm `setup_complete` is `true`. Frozen MVP modules (deal lock, voice, syndication, portal scraping) must stay off in production.
4. **Data:** `python manage.py ingest_knowledge --market-packs` (the deploy runs it too) and `python manage.py import_fx_rates` (enter PKR by hand).
5. **WhatsApp webhook** (Meta → WhatsApp → Configuration): callback `https://api.yourdomain.com/api/v1/whatsapp/webhook/`, verify token = `WA_VERIFY_TOKEN`, subscribe to `messages`.
6. **OTP template** (Meta → Message Templates): category *Authentication*, code delivery *Copy code*, language *English (US)* (`en_US`), name = `WA_OTP_TEMPLATE_NAME`, expiry 5 minutes, security recommendation on. Meta fixes the body wording (`<code> is your verification code.`), so it can't be customised. Approval takes 1–24 h.
7. **Stripe webhook:** `https://api.yourdomain.com/api/v1/billing/webhook/stripe/`, with its secret in `STRIPE_WEBHOOK_SECRET`.
8. **End-to-end:** `curl -X POST https://api.yourdomain.com/api/v1/auth/otp/send/ -H "Content-Type: application/json" -d '{"phone":"+92300…"}'`, then run `python scripts/smoke_test.py` with `STAGING_URL` set.
9. Work through the rest of [`docs/development/GO_LIVE_CHECKLIST.md`](docs/development/GO_LIVE_CHECKLIST.md), including running a backup restore drill.

---

## Further documentation

- `docs/runbooks/` — deploy, backups, capacity, load test, LLM outage, WhatsApp token expiry, data incident
- `docs/development/ARCHITECTURE_DECISIONS.md` — ADRs referenced throughout the config
- `docs/development/TESTING_STATUS.md` — latest test results
- `docs/development/KNOWN_ISSUES.md`, `SECURITY_REVIEW.md`, `GO_LIVE_CHECKLIST.md`
