from .base import *

DEBUG = False

ALLOWED_HOSTS = env.list('ALLOWED_HOSTS')

# ── HTTPS / SSL ────────────────────────────────────────────────────────────────
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_SSL_REDIRECT = True
# Probes inside the Docker network speak plain HTTP: the container healthcheck, the deploy
# script and Prometheus. Without this they get a 301 to https://web:8000 and fail (KI-117).
SECURE_REDIRECT_EXEMPT = [r'^health/$', r'^metrics/$']

# QA-BE-036: the documented deployment has one reverse proxy (nginx `$proxy_add_x_forwarded_for` or Caddy)
# in front of gunicorn/daphne. Set NUM_PROXIES to the real number of proxies (e.g. 2 behind a CDN or load
# balancer that also appends). Too low takes a proxy's own address (everyone shares one rate-limit bucket);
# too high takes an entry the client wrote (limits and blocks bypassable again).
REST_FRAMEWORK['NUM_PROXIES'] = env.int('NUM_PROXIES', default=1)   # noqa: F405

# ── HSTS ──────────────────────────────────────────────────────────────────────
# 1-year duration. Only enable once you are certain the domain is HTTPS-only.
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

# ── Cookie security ───────────────────────────────────────────────────────────
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True

# ── Security headers ──────────────────────────────────────────────────────────
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = 'DENY'
SECURE_REFERRER_POLICY = 'strict-origin-when-cross-origin'

# ── CORS + CSRF: restrict to production frontend only ─────────────────────────
# Set FRONTEND_URL in .env — e.g. https://app.pakpropai.com
CORS_ALLOWED_ORIGINS  = [env('FRONTEND_URL'), *ALLOWED_FRONTEND_ORIGINS]   # noqa: F405 (FBG-028)
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS  = [env('FRONTEND_URL'), *ALLOWED_FRONTEND_ORIGINS]   # noqa: F405

# Sentry is initialized in base.py with Django/Celery/Redis integrations.
# Set SENTRY_DSN in the environment to enable it.
