import os

import environ
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(DEBUG=(bool, False))
# QA-BE-032: the throw-away settings (test suite, local journey, API fuzz) never read a developer's .env.
# With real provider keys in it the suite ran against them (Cloudinary uploads and deletions with the
# owner's account) and failed where tests expect local storage. CI has no .env; keys a workflow needs come
# as real environment variables, as before.
# QA-BE-048: the list names who may read it, not who may not. Overlays for throw-away stacks kept in other
# places (e2e_settings and ux_settings for the web app's role suite and walks) were not on a list of exceptions,
# and ran for days with the owner's Sentry, Gemini, WhatsApp and Cloudinary settings.
_READS_DOTENV = ('', 'config.settings.base', 'config.settings.dev', 'config.settings.prod', 'config.settings.loadtest')
if os.environ.get('DJANGO_SETTINGS_MODULE', '') in _READS_DOTENV:
    environ.Env.read_env(BASE_DIR / '.env')

SECRET_KEY = env('SECRET_KEY')
DEBUG = env('DEBUG')
ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=[])

# Field-level encryption (ADR-008). Comma-separated Fernet keys, newest first.
FIELD_ENCRYPTION_KEYS = env.list('FIELD_ENCRYPTION_KEYS', default=[])
FIELD_HASH_KEY = env('FIELD_HASH_KEY', default='')
# Unified audit trail hash chain (ADR-060). Default SECRET_KEY: set a fixed value so a key change
# does not make the whole chain fail verification.
AUDIT_CHAIN_KEY = env('AUDIT_CHAIN_KEY', default='')
FIELD_ENCRYPTION_ALLOW_DERIVED_KEY = False   # dev/test only

DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Registers OpClass as an index wrapper and the trigram/unaccent lookups;
    # required by the search indexes (ADR-015).
    'django.contrib.postgres',
]

THIRD_PARTY_APPS = [
    'django_prometheus',
    'corsheaders',
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'drf_spectacular',
    'django_celery_results',
    'django_celery_beat',
    'cloudinary',
    'cloudinary_storage',
    'channels',
]

LOCAL_APPS = [
    'apps.core',
    'apps.config',
    'apps.markets',
    'apps.locations',
    'apps.geo',
    'apps.users',
    'apps.organizations',
    'apps.properties',
    'apps.ai',
    'apps.conversations',
    'apps.payments',
    'apps.notifications',
    'apps.whatsapp',
    'apps.verification',
    'apps.leads',
    'apps.enquiries',
    'apps.viewings',
    'apps.preferences',
    'apps.moderation',
    'apps.escrow',
    'apps.reports',
    'apps.audit',
    'apps.agents',
    'apps.campaigns',
    'apps.billing',
    'apps.compliance',
    'apps.observability',
    'apps.security',
    'apps.inventory',
    'apps.resilience',
    'apps.ml',
    'apps.voice',
    'apps.marketplace',
]

INSTALLED_APPS = ['daphne'] + DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    'django_prometheus.middleware.PrometheusBeforeMiddleware',
    'apps.core.middleware.RequestIdMiddleware',      # first app middleware: every log line + error carries it (ADR-017)
    'apps.core.middleware.ApiNoStoreMiddleware',     # QA-BE-041: personal API answers are not cached
    'apps.core.errors.ErrorEnvelopeMiddleware',      # adds error_info/request_id to /api/ JSON errors (ADR-017)
    'apps.core.middleware.NulByteMiddleware',        # QA-BE-008: Postgres cannot store NUL → 400, not 500
    'apps.core.middleware.ActiveOrganizationMiddleware',  # X-Organization-ID → active org context (ADR-020)
    'django.middleware.security.SecurityMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'apps.core.middleware.TenantDomainMiddleware',   # must be before auth — resolves tenant context
    'apps.security.middleware.ApiSecurityMiddleware',
    'apps.compliance.middleware.PIIMaskingMiddleware',
    'apps.observability.middleware.OtelDjangoMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'apps.core.middleware.LastActiveMiddleware',
    'apps.core.middleware.TenantIsolationMiddleware',
    'apps.core.middleware.TraceContextMiddleware',
    'apps.core.middleware.RequestAuditMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'django_prometheus.middleware.PrometheusAfterMiddleware',
]

# White-label domain routing
REALTRON_PLATFORM_DOMAIN = env('REALTRON_PLATFORM_DOMAIN', default='realtron.ai')

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'
ASGI_APPLICATION = 'config.asgi.application'

DATABASES = {
    'default': {
        **env.db('DATABASE_URL'),
        # Reuse DB connections for up to N s per worker thread. 0 under ASGI/daphne: every request thread
        # keeps its own connection there and exhausts max_connections (T-6020, KI-131).
        'CONN_MAX_AGE': env.int('DB_CONN_MAX_AGE', default=60),
        'CONN_HEALTH_CHECKS': True,
    }
}

# ── Regional clusters — registered only when env var is present (GLOBAL-7) ───
# Aliases must match _REGION_TO_DB in apps/compliance/regional_router.py.
# Set EU_DATABASE_URL / UK_DATABASE_URL after provisioning the clusters via Terraform.
_REGIONAL_DB_OPTS = {'CONN_MAX_AGE': env.int('DB_CONN_MAX_AGE', default=60), 'CONN_HEALTH_CHECKS': True}

if env('EU_DATABASE_URL', default=None):
    DATABASES['eu_cluster'] = {
        **env.db('EU_DATABASE_URL'),
        **_REGIONAL_DB_OPTS,
        'TEST': {'NAME': 'test_realtron_eu'},
    }

if env('UK_DATABASE_URL', default=None):
    DATABASES['uk_cluster'] = {
        **env.db('UK_DATABASE_URL'),
        **_REGIONAL_DB_OPTS,
        'TEST': {'NAME': 'test_realtron_uk'},
    }

if env('UAE_DATABASE_URL', default=None):
    DATABASES['uae_cluster'] = {
        **env.db('UAE_DATABASE_URL'),
        **_REGIONAL_DB_OPTS,
        'TEST': {'NAME': 'test_realtron_uae'},
    }

# Router sends EU/UK/UAE org queries to the correct regional cluster.
# Falls back to 'default' when the alias is not registered (cluster not provisioned).
DATABASE_ROUTERS = ['apps.infra.db_router.OrgRegionalRouter']

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
# Market used for model defaults (currency, country, area unit) when a record
# names none (ADR-019). Must be a key of apps/markets/registry.py.
DEFAULT_MARKET = env('DEFAULT_MARKET', default='PK')
# T-1050c: store, schedule and log in UTC; people see market-local time
# (apps.markets.services.org_timezone / format_local / local_day_bounds).
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STATICFILES_STORAGE = 'whitenoise.storage.CompressedManifestStaticFilesStorage'

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'users.User'

# ADR-017: browsers may send and read the request id cross-origin.
from corsheaders.defaults import default_headers as _cors_default_headers  # noqa: E402
CORS_ALLOW_HEADERS = (*_cors_default_headers, 'x-request-id', 'idempotency-key', 'x-organization-id')
CORS_EXPOSE_HEADERS = ['X-Request-ID', 'Idempotent-Replayed', 'Retry-After']   # FBG-088
# ADR-018: how long a stored Idempotency-Key outcome is replayed.
IDEMPOTENCY_TTL_HOURS = env.int('IDEMPOTENCY_TTL_HOURS', default=24)
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = [
    'http://localhost:3000',
    'http://127.0.0.1:3000',
]
# FBG-028: further web-app origins (comma separated, e.g. a preview deploy); also the
# allow-list for payment/billing return URLs.
ALLOWED_FRONTEND_ORIGINS = env.list('ALLOWED_FRONTEND_ORIGINS', default=[])
# FBG-028: share the auth cookies between app.<domain> and api.<domain> (same registrable
# domain, SameSite=Lax), e.g. ".example.com". Empty = host-only cookies (single-host deploys).
AUTH_COOKIE_DOMAIN = env('AUTH_COOKIE_DOMAIN', default='') or None
CSRF_COOKIE_DOMAIN = AUTH_COOKIE_DOMAIN

# CSRF — allow JS to read the cookie; must match CORS origins
CSRF_COOKIE_HTTPONLY = False   # JS needs to read csrftoken to send X-CSRFToken
CSRF_COOKIE_SAMESITE = 'Lax'
CSRF_TRUSTED_ORIGINS = [
    'http://localhost:3000',
    'http://127.0.0.1:3000',
]

REST_FRAMEWORK = {
    'DEFAULT_PARSER_CLASSES': (                      # forms are masked like JSON (KI-094)
        'apps.core.parsers.ObjectJSONParser',        # QA-BE-005: JSON bodies are objects
        'apps.compliance.parsers.MaskedFormParser',
        'apps.compliance.parsers.MaskedMultiPartParser',
    ),
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'apps.users.authentication.JWTCookieOrHeaderAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_RENDERER_CLASSES': (
        'rest_framework.renderers.JSONRenderer',
    ),
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
    'EXCEPTION_HANDLER': 'apps.security.exception_handler.security_exception_handler',
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    # QA-BE-036: how many reverse proxies append to X-Forwarded-For in front of the app. Every per-IP limit,
    # the auth-failure block, audit rows and sessions read the client address through this (apps.core.client_ip).
    # 0 = no proxy: the socket address. Unset, DRF keyed limits on the whole client-supplied header.
    'NUM_PROXIES': env.int('NUM_PROXIES', default=0),
    'DEFAULT_THROTTLE_CLASSES': (
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
        'apps.security.throttles.BlockedIPThrottle',
    ),
    'DEFAULT_THROTTLE_RATES': {
        'anon':            '30/min',
        'health':          env('HEALTH_RATE', default='600/min'),   # QA-BE-044: /health/ probes, per address
        'user':            '120/min',
        'api_key':         '300/min',   # external developer API keys
        'otp_send':        '3/hour',
        'login_account':   env('LOGIN_ACCOUNT_RATE', default='20/hour'),   # FBG-089: password sign-in per identifier
        'login_ip':        env('LOGIN_IP_RATE', default='100/hour'),     # FBG-089: per network (office NAT)
        'otp_daily':       '10/day',
        'mfa_verify':      '20/min',    # T-1011; plus a per-user lockout after 5 wrong codes
        'ai_query':        '10/min',
        'ai_daily':        env('AI_DAILY_MESSAGE_LIMIT', default='200/day'),   # T-2020, web chat
        'fraud_check':     '20/min',
        'property_search': '30/min',
        'public_listings': env('PUBLIC_LISTINGS_RATE', default='120/min'),   # per IP (T-2031)
        'thread_message':  '30/min',    # T-2050: enquiries and thread messages
        'report_generate': '5/hour',
        'report_export':   env('REPORT_EXPORT_RATE', default='30/hour'),   # FBG-143: CSV exports (no AI)
        'bulk_operation':  '10/min',
        'score_property':    '15/min',
        'listing_assistant': env('LISTING_ASSISTANT_RATE', default='30/hour'),   # T-3050, model calls
        'investment':        env('INVESTMENT_RATE', default='60/min'),          # T-4010, calculator (no model)
        'price_context':     env('PRICE_CONTEXT_RATE', default='60/min'),       # T-4020
        'comparison_narrative': env('COMPARISON_NARRATIVE_RATE', default='30/hour'),   # T-4030, model calls
        'search_parse':      env('SEARCH_PARSE_RATE', default='60/hour'),       # FBG-147, model calls
        'investment_commentary': env('INVESTMENT_COMMENTARY_RATE', default='20/hour'),   # T-4010, model calls
        'knowledge_upload':  env('KNOWLEDGE_UPLOAD_RATE', default='30/hour'),   # T-4040d, embedding calls
        'ai_provider':       env('AI_PROVIDER_CHANGE_RATE', default='30/hour'),   # ADR-115: each one calls a provider
        'whatsapp_webhook':  '300/min',  # 300 msgs/min per phone_number_id (~5/sec burst cap)
        'public_verify':     '50/min',   # viral referral click-tracking
        'public_convert':    '20/min',   # viral referral lead creation
    },
}

# The web app: links in emails, checkout returns, referral links.
FRONTEND_URL = env('FRONTEND_URL', default='http://localhost:3000')
# Public origin of this API, for absolute media links sent over WhatsApp (FBG-013/025) when
# media is served locally (cloud storage already gives absolute URLs).
PUBLIC_API_URL = env('PUBLIC_API_URL', default='')
# FBG-017: Meta-approved templates team members may send from a lead (names, comma separated).
WHATSAPP_AGENT_TEMPLATES = env.list('WHATSAPP_AGENT_TEMPLATES', default=[])
# FBG-014: lifetime of a signed link token in a WhatsApp/email message (seconds).
LINK_TOKEN_MAX_AGE = env.int('LINK_TOKEN_MAX_AGE', default=7 * 24 * 3600)

# KI-066: days a prepared data export can be downloaded
DATA_EXPORT_DAYS = env.int('DATA_EXPORT_DAYS', default=7)
DATA_REQUEST_SLA_DAYS = env.int('DATA_REQUEST_SLA_DAYS', default=30)     # export and deletion (MVP acceptance 11)

# T-2014: hours moderators have to decide
MODERATION_SLA_HOURS = env.int('MODERATION_SLA_HOURS', default=24)

# KI-101: one saved-search pass works through due searches for at most this long (under the
# 15-minute beat interval, so passes rarely overlap; they are safe if they do: skip_locked).
SAVED_SEARCH_RUN_BUDGET_SECONDS = env.int('SAVED_SEARCH_RUN_BUDGET_SECONDS', default=600)

# T-2041: FX rates older than this are not used for approximate conversion
FX_MAX_AGE_DAYS = env.int('FX_MAX_AGE_DAYS', default=7)

# T-2040: preference items not confirmed for this long are deleted
PREFERENCE_RETENTION_DAYS = env.int('PREFERENCE_RETENTION_DAYS', default=180)
# KI-080 / T-5106 (owner 2026-11-30): consented view/search signals are kept this long.
PERSONALISATION_SIGNAL_DAYS = env.int('PERSONALISATION_SIGNAL_DAYS', default=90)

# ── Email (T-2050) ────────────────────────────────────────────────────────────
# Any SMTP provider. Without EMAIL_HOST no email is queued.
EMAIL_HOST          = env('EMAIL_HOST', default='')
EMAIL_PORT          = env.int('EMAIL_PORT', default=587)
EMAIL_HOST_USER     = env('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = env('EMAIL_HOST_PASSWORD', default='')
EMAIL_USE_TLS       = env.bool('EMAIL_USE_TLS', default=True)
EMAIL_TIMEOUT       = 20
DEFAULT_FROM_EMAIL  = env('DEFAULT_FROM_EMAIL', default='RealTron <no-reply@localhost>')

# ── OpenAPI (T-1090a, ADR-016) ─────────────────────────────────────────────────
# GET /api/v1/schema/ — staff only unless OPENAPI_SCHEMA_PUBLIC=True.
# CI also builds it: python manage.py spectacular --validate --file openapi.yaml
OPENAPI_SCHEMA_PUBLIC = env.bool('OPENAPI_SCHEMA_PUBLIC', default=False)
SPECTACULAR_SETTINGS = {
    'TITLE': 'RealTron AI Real Estate Agent API',
    'DESCRIPTION': 'Backend API. Generated from the code; see docs/development/ARCHITECTURE_DECISIONS.md ADR-016.',
    'VERSION': '1.0.0',
    'OAS_VERSION': '3.1.0',
    'SCHEMA_PATH_PREFIX': r'/api/v1',
    'SERVE_INCLUDE_SCHEMA': False,
    'SERVE_PERMISSIONS': ['apps.core.openapi.SchemaAccessPermission'],
    'SERVE_AUTHENTICATION': None,   # REST_FRAMEWORK defaults (JWT header/cookie)
    'COMPONENT_SPLIT_REQUEST': True,
    'SORT_OPERATIONS': True,
    # Agent and membership both have an `employment_type` choice set.
    'ENUM_NAME_OVERRIDES': {
        'AIProviderEnum': 'apps.ai.models.AIProviderConfig.Provider',
        'AgentEmploymentTypeEnum': 'apps.agents.models.Agent.EmploymentType',
        'MembershipEmploymentTypeEnum': 'apps.organizations.models.OrganizationMembership.EmploymentType',
        'AreaUnitEnum': 'apps.properties.models.Property.AreaUnit',   # size_unit + deprecated area_unit
        'ModerationStatusEnum': 'apps.moderation.models.ModerationItem.Status',
        'ModerationReasonEnum': 'apps.moderation.models.ModerationItem.Reason',
        'CategoryEnum': 'apps.properties.models.Property.Category',
        'ReportCategoryEnum': 'apps.moderation.models.UserReport.Category',
        'ThreadReportStatusEnum': 'apps.enquiries.models.ThreadReport.Status',
        'ThreadReportCategoryEnum': 'apps.enquiries.models.ThreadReport.Category',
        'FavouriteKindEnum': 'apps.preferences.models.Favourite.Kind',
        'LeadIntentEnum': 'apps.leads.models.Lead.Intent',               # FBG-065
        'LeadTaskKindEnum': 'apps.leads.models.LeadTask.Kind',          # T-3020
        'LeadTaskStatusEnum': 'apps.leads.models.LeadTask.Status',
        'AlertChannelEnum': 'apps.preferences.models.SavedSearch.Channel',
        'AlertFrequencyEnum': 'apps.preferences.models.SavedSearch.Frequency',
        # T-1091: stable names instead of hash-suffixed or field-derived ones (RoleB53Enum, ToEnum, …)
        'OrgMemberRoleEnum': 'apps.organizations.models.OrganizationMembership.Role',
        'UserRoleEnum': 'apps.users.models.User.Role',
        'AppointmentStatusEnum': 'apps.leads.models.Appointment.Status',
        'ListingStatusEnum': 'apps.properties.models.Property.Status',
        'CommissionTypeEnum': 'apps.marketplace.models.SyndicationListing.CommissionType',
        # Backend session 51 (FBG-147…152)
        'LanguageEnum': 'apps.organizations.models.Organization.Language',   # keeps its name next to WebLanguageEnum
        'WebLanguageEnum': 'apps.ai.lang.WEB_LANGUAGE_CHOICES',
        'CodeChannelEnum': 'apps.users.serializers.CODE_CHANNEL_CHOICES',   # sign-in codes: WhatsApp or email
        'AIUnavailableCodeEnum': 'apps.ai.lang.AI_UNAVAILABLE_CODES',
        'SearchReasonCodeEnum': 'apps.properties.search_views.REASON_CODES',
        'InvestmentNoteCodeEnum': 'apps.properties.investment.NOTE_CODES',
        # FBG-163: the listing verification's status and the agent licence's, apart
        'VerificationStatusEnum': 'apps.verification.models.Verification.Status',
        'FreelanceVerificationStatusEnum': 'apps.agents.openapi.FREELANCE_STATUSES',
    },
    # ADR-017 error envelope, added to every /api/ JSON error body.
    'APPEND_COMPONENTS': {'schemas': {'ErrorEnvelope': {
        'type': 'object',
        'description': 'Keys present on every JSON error response, in addition to '
                       'the endpoint-specific keys (detail, field errors, error).',
        'properties': {
            'error_info': {
                'type': 'object',
                'required': ['status', 'code', 'message'],
                'properties': {
                    'status': {'type': 'integer'},
                    'code': {'type': 'string', 'examples': ['validation_error', 'not_authenticated', 'throttled']},
                    'message': {'type': 'string'},
                    'fields': {'type': 'object', 'additionalProperties': {'type': 'array', 'items': {}}},
                },
            },
            'request_id': {'type': 'string', 'description': 'Same value as the X-Request-ID header.'},
        },
    }}},
}

from datetime import timedelta
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=15),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ALGORITHM': 'HS256',
    'AUTH_HEADER_TYPES': ('Bearer',),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
}

from celery.schedules import crontab

# Redis / Celery
REDIS_URL = env('REDIS_URL', default='redis://localhost:6379/0')
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = 'django-db'
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = 'UTC'  # T-1050c; crontabs below are UTC and keep their former PKT instants

CELERY_BEAT_SCHEDULER = 'django_celery_beat.schedulers:DatabaseScheduler'

# Queue separation: AI/PDF/vision tasks go to high-resource workers;
# notifications, expiry, and bookkeeping stay on default workers.
CELERY_TASK_DEFAULT_QUEUE = 'default'
# Transactional outbox dispatch (ADR-014). Defaults to 'default' so existing workers
# (CELERY_QUEUES=default) keep delivering; set to 'outbound' only once a worker
# consumes that queue (see GO_LIVE_CHECKLIST §8).
OUTBOX_CELERY_QUEUE = env('OUTBOX_CELERY_QUEUE', default='default')
ORG_INVITE_TTL_DAYS = env.int('ORG_INVITE_TTL_DAYS', default=7)

# ── Geo search (T-1060b, ADR-024). Off until PostGIS exists in the DB and
# `manage.py geo_setup` has created the extension + GiST index; until then
# radius search uses an indexed bounding box + haversine in plain SQL.
GEO_POSTGIS_ENABLED = env.bool('GEO_POSTGIS_ENABLED', default=False)
GEO_MAX_RADIUS_KM   = env.float('GEO_MAX_RADIUS_KM', default=100.0)
# T-4080 (owner 2026-11-30): OpenStreetMap points of interest. Areas per market as south,west,north,east boxes,
# e.g. OSM_POI_AREAS={"AE": ["24.9,54.9,25.4,55.6"]}. Empty = no import (the "near" filter reports no data).
OSM_POI_AREAS = env.json('OSM_POI_AREAS', default={})
OSM_OVERPASS_URL = env('OSM_OVERPASS_URL', default='https://overpass-api.de/api/interpreter')
OSM_POI_STALE_DAYS = env.int('OSM_POI_STALE_DAYS', default=30)

# ── Geocoding of location centroids (T-1060c). Off until the owner sets the
# key and enables it; paid per request, so a daily request budget applies.
# ── Image uploads (T-1110, ADR-027): every image is re-encoded by apps.core.images.
IMAGE_MAX_BYTES  = env.int('IMAGE_MAX_BYTES',  default=10 * 1024 * 1024)   # input; output is smaller
IMAGE_MAX_PIXELS = env.int('IMAGE_MAX_PIXELS', default=40_000_000)         # decompression-bomb guard
IMAGE_MAX_SIDE   = env.int('IMAGE_MAX_SIDE',   default=2560)               # longest stored side
IMAGE_THUMB_SIDE = env.int('IMAGE_THUMB_SIDE', default=480)
# KI-058 / ADR-076: ClamAV daemon (clamd) for document uploads. Empty host = scanning off (dev, tests).
# When set, a document is refused if clamd finds malware or cannot answer (fail closed).
CLAMAV_HOST    = env('CLAMAV_HOST', default='')

# ── Payment and identity providers (T-5101, KI-098; owner 2026-11-30: Stripe, manual KYC) ──────────
# SystemConfigService reads these as the env fallback after the database (Admin → Setup).
STRIPE_SECRET_KEY               = env('STRIPE_SECRET_KEY', default='')
STRIPE_WEBHOOK_SECRET           = env('STRIPE_WEBHOOK_SECRET', default='')
STRIPE_DEAL_LOCK_WEBHOOK_SECRET = env('STRIPE_DEAL_LOCK_WEBHOOK_SECRET', default='')
STRIPE_IDENTITY_WEBHOOK_SECRET  = env('STRIPE_IDENTITY_WEBHOOK_SECRET', default='')
for _plan in ('BASIC', 'PROFESSIONAL', 'ENTERPRISE'):
    for _cur in ('', '_AED', '_USD', '_GBP', '_CAD'):
        globals()[f'STRIPE_PRICE_{_plan}{_cur}'] = env(f'STRIPE_PRICE_{_plan}{_cur}', default='')
# FBG-010: plan catalogue. Prices per plan and currency (monthly, major units), e.g.
# PLAN_PRICES_JSON={"basic": {"PKR": 15000, "AED": 199}}; unset = price to be announced.
PLAN_PRICES = env.json('PLAN_PRICES_JSON', default={})
PLAN_LIMITS_OVERRIDES = env.json('PLAN_LIMITS_JSON', default={})
# Markets where paid features go through Stripe; elsewhere (PK) staff record invoices and transfers.
STRIPE_MARKETS = env.list('STRIPE_MARKETS', default=['AE', 'GB', 'US', 'CA'])
# T-5014 (owner 2026-11-30): markets where publishing needs the licence numbers (AE: permit, BRN, ORN).
# Empty until launch; set LICENCE_REQUIRED_MARKETS=AE on the AE launch.
LICENCE_REQUIRED_MARKETS = env.list('LICENCE_REQUIRED_MARKETS', default=[])
# T-4100 (owner 2026-11-30): FCM push. Both empty = push off (inbox, WhatsApp and email still work).
FCM_PROJECT_ID = env('FCM_PROJECT_ID', default='')
FCM_SERVICE_ACCOUNT_JSON = env('FCM_SERVICE_ACCOUNT_JSON', default='')   # the JSON, or a path to it
# T-5107: an invoice-paid plan returns to trial this many days after its paid period ends.
MANUAL_PLAN_GRACE_DAYS = env.int('MANUAL_PLAN_GRACE_DAYS', default=7)
# KI-114 / T-5102 (owner 2026-11-30): failed WhatsApp replies are resent for up to an hour.
WA_RESEND_MAX_AGE_SECONDS = env.int('WA_RESEND_MAX_AGE_SECONDS', default=3600)
STRIPE_IDENTITY_ENABLED = env.bool('STRIPE_IDENTITY_ENABLED', default=False)
# Automated identity vendors are off: KYC is manual review (documents scanned, OCR-assisted, staff decide).
JUMIO_API_TOKEN = JUMIO_API_SECRET = JUMIO_CALLBACK_URL = ''
ONFIDO_API_TOKEN = ONFIDO_WEBHOOK_TOKEN = ''

CLAMAV_PORT    = env.int('CLAMAV_PORT', default=3310)
CLAMAV_TIMEOUT = env.float('CLAMAV_TIMEOUT', default=15.0)
MAX_IMAGES_PER_LISTING = env.int('MAX_IMAGES_PER_LISTING', default=20)

# ── MFA (T-1011, ADR-026). Required for staff and org owners/admins; enforced
# only when MFA_ENFORCE is on (turn on after those users have enrolled).
MFA_ENFORCE = env.bool('MFA_ENFORCE', default=False)
MFA_ISSUER  = env('MFA_ISSUER', default='RealTron')

# ── Listing lifecycle (T-1080). Review and TTL are per market (Market.settings:
# listing_review_required, listing_ttl_days); both off unless configured.
LISTING_EXPIRY_REMINDER_DAYS = env.int('LISTING_EXPIRY_REMINDER_DAYS', default=7)
# T-4051 (ADR-070): consumer search shows each duplicate cluster once (other copies as ``also_listed``).
SEARCH_COLLAPSE_DUPLICATES = env.bool('SEARCH_COLLAPSE_DUPLICATES', default=True)

GEOCODING_ENABLED      = env.bool('GEOCODING_ENABLED', default=False)
GOOGLE_MAPS_API_KEY    = env('GOOGLE_MAPS_API_KEY', default='')
GEOCODING_DAILY_BUDGET = env.int('GEOCODING_DAILY_BUDGET', default=500)
GEOCODING_TIMEOUT_S    = env.float('GEOCODING_TIMEOUT_S', default=5.0)
GEOCODING_CACHE_DAYS   = env.int('GEOCODING_CACHE_DAYS', default=30)     # Google: ≤ 30 days
GEOCODING_REFRESH_DAYS = env.int('GEOCODING_REFRESH_DAYS', default=29)   # re-geocode before 30   # T-1032c, KI-041
AI_PENDING_ACTION_TTL_MIN        = env.int('AI_PENDING_ACTION_TTL_MIN', default=30)       # T-2012
AI_PENDING_ACTION_RETENTION_DAYS = env.int('AI_PENDING_ACTION_RETENTION_DAYS', default=90)
CONVERSATION_RETENTION_DAYS = env.int('CONVERSATION_RETENTION_DAYS', default=365)  # T-2020; per market in Market.settings
AI_TRACE_RETENTION_DAYS          = env.int('AI_TRACE_RETENTION_DAYS', default=400)      # T-2011

CELERY_TASK_ROUTES = {
    # Outbound side effects
    'apps.core.tasks.dispatch_outbox_message':            {'queue': OUTBOX_CELERY_QUEUE},
    'apps.core.tasks.relay_outbox':                       {'queue': OUTBOX_CELERY_QUEUE},
    'apps.core.tasks.purge_outbox':                       {'queue': OUTBOX_CELERY_QUEUE},
    # AI inference
    'apps.whatsapp.tasks.process_incoming_whatsapp_task': {'queue': 'high-resource'},
    'apps.whatsapp.tasks.transcribe_audio_task':          {'queue': 'high-resource'},
    'apps.whatsapp.tasks.process_image_task':             {'queue': 'high-resource'},
    'apps.whatsapp.tasks.process_document_task':          {'queue': 'high-resource'},
    # Verification (OCR + AI)
    'apps.verification.tasks.run_verification_task':      {'queue': 'high-resource'},
    # PDF generation
    'apps.reports.tasks.generate_report_task':            {'queue': 'high-resource'},
    'apps.reports.tasks.generate_monthly_reports':        {'queue': 'high-resource'},
    # Bulk property rescoring
    'apps.properties.tasks.score_property_task':          {'queue': 'high-resource'},
    'apps.properties.tasks.rescore_all_properties_task':  {'queue': 'high-resource'},
    # Audit PDF generation + WhatsApp delivery
    'apps.audit.tasks.generate_audit_pdf_task':           {'queue': 'high-resource'},
    'apps.audit.tasks.send_audit_via_whatsapp_task':      {'queue': 'high-resource'},
}

CELERY_BEAT_SCHEDULE = {
    'relay-outbox': {
        'task':     'apps.core.tasks.relay_outbox',
        'schedule': 30.0,  # safety net for lost on-commit enqueues / dead workers
    },
    'purge-outbox': {
        'task':     'apps.core.tasks.purge_outbox',
        'schedule': 86400,  # daily
    },
    'verify-audit-chain': {
        'task':     'apps.core.tasks.verify_audit_chain',
        'schedule': crontab(hour=2, minute=30),   # daily (T-3070, ADR-060)
    },
    'purge-idempotency-records': {
        'task':     'apps.core.tasks.purge_idempotency_records',
        'schedule': 3600,   # hourly; rows live IDEMPOTENCY_TTL_HOURS (ADR-018)
    },
    'purge-pending-actions': {
        'task':     'apps.ai.tasks.purge_pending_actions',
        'schedule': 3600,   # hourly: expire, fail interrupted, apply retention (T-2012)
    },
    'purge-conversations': {
        'task':     'apps.conversations.tasks.purge_conversations',
        'schedule': 86400,  # daily; retention per market (T-2020)
    },
    'purge-ai-traces': {
        'task':     'apps.ai.tasks.purge_ai_traces',
        'schedule': 86400,  # daily; AI_TRACE_RETENTION_DAYS (T-2011)
    },
    'expire-listings': {
        'task':     'apps.properties.tasks.expire_listings',
        'schedule': 3600,   # hourly; no-op unless a market sets listing_ttl_days (T-1080)
    },
    'geocode-locations': {
        'task':     'apps.geo.tasks.geocode_locations',
        'schedule': 86400,  # daily; no-op unless GEOCODING_ENABLED (T-1060c)
    },
    'link-unmatched-listings': {
        'task':     'apps.locations.tasks.link_unmatched_listings',
        'schedule': 3600,   # hourly; listings written outside the API (T-1060a)
    },
    'expire-deal-locks': {
        'task':     'apps.escrow.tasks.expire_deal_locks',
        'schedule': 1800,  # every 30 minutes
    },
    'nightly-property-rescore': {
        'task':     'apps.properties.tasks.rescore_all_properties_task',
        'schedule': 86400,  # every 24 hours
    },
    'daily-stale-lead-detection': {
        'task':     'apps.leads.tasks.mark_stale_leads',
        'schedule': 86400,  # every 24 hours
    },
    'daily-stale-lead-reminders': {
        'task':     'apps.leads.tasks.send_stale_lead_reminders',
        'schedule': 86400,  # every 24 hours
    },
    'daily-agent-performance-snapshot': {
        'task':     'apps.agents.tasks.refresh_agent_performance_snapshots',
        'schedule': 86400,  # every 24 hours
    },
    'process-data-requests': {
        'task':     'apps.compliance.tasks.process_data_requests',
        'schedule': 3600,
    },
    'purge-data-exports': {
        'task':     'apps.compliance.tasks.purge_data_exports',
        'schedule': 86400,
    },
    'moderation-overdue': {
        'task':     'apps.moderation.tasks.notify_overdue_moderation',
        'schedule': 3600,
    },
    'review-unchecked-images': {
        'task':     'apps.moderation.tasks.review_unchecked_images',
        'schedule': crontab(hour=2, minute=20),                  # daily sweep (KI-086)
    },
    'import-osm-pois': {
        'task':     'apps.geo.tasks.import_osm_pois',
        'schedule': crontab(hour=1, minute=40, day_of_week=0),   # weekly (T-4080)
    },
    'expire-manual-plans': {
        'task':     'apps.billing.tasks.expire_manual_plans',
        'schedule': crontab(hour=3, minute=10),   # daily (T-5107)
    },
    'import-ecb-fx-rates': {
        'task':     'apps.markets.tasks.import_ecb_fx_rates',
        'schedule': crontab(hour=16, minute=30),   # UTC; the ECB publishes around 14:00-15:00 UTC (T-5104)
    },
    'resend-buffered-replies': {
        'task':     'apps.whatsapp.tasks.resend_buffered_replies',
        'schedule': 120,    # KI-114 / T-5102: failed replies resent for up to an hour
    },
    'saved-search-alerts': {
        'task':     'apps.preferences.tasks.send_saved_search_alerts',
        'schedule': 900,    # every 15 minutes (T-2040)
    },
    'purge-stale-preferences': {
        'task':     'apps.preferences.tasks.purge_stale_preferences',
        'schedule': 86400,
    },
    'duplicate-clusters-rebuild': {
        'task':     'apps.properties.tasks.rebuild_duplicate_clusters',
        'schedule': crontab(hour=3, minute=40),    # nightly (T-4050)
    },
    'lead-offer-expiry': {
        'task':     'apps.leads.tasks.expire_lead_offers',
        'schedule': 900,    # every 15 minutes (T-4060)
    },
    'lead-task-reminders': {
        'task':     'apps.leads.tasks.send_lead_task_reminders',
        'schedule': 300,    # every 5 minutes (T-3020)
    },
    'appointment-reminders': {
        'task':     'apps.leads.tasks.send_appointment_reminders',
        'schedule': 900,    # every 15 minutes
    },
    'retry-failed-notifications': {
        'task':     'apps.notifications.tasks.retry_failed_notifications',
        'schedule': 1800,   # every 30 minutes
    },
    'whatsapp-token-health-check': {
        'task':     'apps.whatsapp.tasks.check_whatsapp_token_health',
        'schedule': 21600,  # every 6 hours
    },
    'monthly-report-generation': {
        'task':     'apps.reports.tasks.generate_monthly_reports',
        # Hourly on UTC day 1: each org gets its last complete *local* month once it has ended
        # (PK: from 05:05 PKT; formerly a single run at 06:00 PKT). Idempotent per org/month.
        'schedule': crontab(minute=5, hour='*', day_of_month=1),
    },
    'dispatch-scheduled-campaigns': {
        'task':     'apps.campaigns.tasks.dispatch_scheduled_campaigns',
        'schedule': 300,  # every 5 minutes
    },
    # QA-BE-043: direct .delay() work lost on the way (broker restart, killed worker) is re-queued.
    'redrive-stalled-campaigns': {
        'task':     'apps.campaigns.tasks.redrive_stalled_campaigns',
        'schedule': 300,  # every 5 minutes; acts after 15 min without a dispatch run
    },
    'redrive-stalled-reports': {
        'task':     'apps.reports.tasks.redrive_stalled_reports',
        'schedule': 300,  # every 5 minutes; re-queues after 10 min, fails after 1 h
    },
    'redrive-missing-certificates': {
        'task':     'apps.verification.tasks.redrive_missing_certificates',
        'schedule': 1800,  # every 30 minutes; passed in the last 7 days, no certificate after 10 min
    },
    'redrive-stalled-provisioning': {
        'task':     'apps.whatsapp.tasks.redrive_stalled_provisioning',
        'schedule': 900,  # QA-BE-057, every 15 minutes: going live asked for, no progress for 15 min
    },
    'cleanup-expired-otps': {
        'task':     'apps.users.tasks.cleanup_expired_otps',
        'schedule': 86400,  # daily
    },
    'revert-orphaned-agent-sessions': {
        'task': 'apps.whatsapp.tasks.revert_orphaned_agent_sessions',
        'schedule': 60.0,
    },
    'auto-assign-leads': {
        'task':     'apps.leads.tasks.auto_assign_unassigned_leads',
        'schedule': 900,  # every 15 minutes
    },
    'run-reengagement-worker': {
        'task':     'apps.campaigns.tasks.run_reengagement_worker',
        'schedule': crontab(minute=0, hour='1,7,13,19'),  # = 00/06/12/18 PKT, as before the UTC switch
    },
    'sync-all-inventory-connections': {
        'task':     'apps.inventory.tasks.sync_all_active_connections',
        'schedule': 900,  # every 15 minutes
    },
    'monitor-tenant-queues': {
        'task':     'resilience.monitor_tenant_queues',
        'schedule': 30,   # every 30 seconds
        'options':  {'queue': 'default'},
    },
    'prune-copilot-recommendations': {
        'task':     'whatsapp.prune_copilot_recommendations',
        'schedule': 86400,  # daily
    },
    'sync-aml-sanctions': {
        'task':     'apps.compliance.tasks.sync_aml_sanction_lists',
        # Sunday 21:00 UTC = Monday 02:00 PKT, the instant it actually ran under CELERY_TIMEZONE=PKT
        # (the old comment said 02:00 UTC, but the schedule was interpreted in PKT).
        'schedule': crontab(hour=21, minute=0, day_of_week=0),
    },
}

CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': REDIS_URL,
    }
}

CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.core.RedisChannelLayer',
        'CONFIG': {'hosts': [REDIS_URL]},
    }
}

# WhatsApp
# Every call to Meta uses this address (QA-BE-059); only the local end-to-end run points it elsewhere. Access tokens
# are sent there. Meta keeps a version about two years: v25.0 expires on 2028-07-29
# (developers.facebook.com/docs/graph-api/changelog/versions).
WA_API_URL = env('WA_API_URL', default='https://graph.facebook.com/v25.0').rstrip('/')
WA_VERIFY_TOKEN    = env('WA_VERIFY_TOKEN', default='')
WA_APP_SECRET      = env('WA_APP_SECRET', default='')
WA_ACCESS_TOKEN    = env('WA_ACCESS_TOKEN', default='')
WA_PHONE_NUMBER_ID = env('WA_PHONE_NUMBER_ID', default='')
# FBG-098: the platform's public WhatsApp number (E.164, e.g. +923001234567) for "Ask on WhatsApp" on
# listings whose organization has no confirmed number of its own. Empty = no button.
WHATSAPP_PUBLIC_NUMBER = env('WHATSAPP_PUBLIC_NUMBER', default='')
# FBG-119 (owner decision 2026-12-08): frozen modules (release_checks.FROZEN_FLAGS) the platform config
# API may switch on, comma-separated, e.g. "feature_voice_calls". Empty = none (MVP). Production
# release checks still fail while a frozen module is on.
CONFIG_UNFROZEN_FLAGS = env.list('CONFIG_UNFROZEN_FLAGS', default=[])
# Pre-approved Meta template for OTP (required for users outside 24-h session window).
# Create in Meta Business Manager → WhatsApp → Message Templates.
# Body example: "Your RealTron AI code is {{1}}. Expires in 5 minutes."
WA_OTP_TEMPLATE_NAME = env('WA_OTP_TEMPLATE_NAME', default='')

# Twilio Voice
TWILIO_ACCOUNT_SID  = env('TWILIO_ACCOUNT_SID',  default='')
TWILIO_AUTH_TOKEN   = env('TWILIO_AUTH_TOKEN',    default='')
TWILIO_PHONE_NUMBER = env('TWILIO_PHONE_NUMBER',  default='')

# OpenAI (Whisper STT primary provider)
OPENAI_API_KEY = env('OPENAI_API_KEY', default='')

# Gemini
# Image tag of the running build (set by the Dockerfile from CI); shown by /health/.
APP_VERSION = env('APP_VERSION', default='dev')

GEMINI_API_KEY = env('GEMINI_API_KEY', default='')
GEMINI_MODEL   = env('GEMINI_MODEL',   default='gemini-2.5-flash-lite')
# T-4040c (ADR-080): knowledge answers. Multilingual embeddings, 768 dims (the column width:
# changing it needs a migration and re-ingestion).
GEMINI_EMBEDDING_MODEL = env('GEMINI_EMBEDDING_MODEL', default='gemini-embedding-001')
KNOWLEDGE_EMBED_DIM    = 768
KNOWLEDGE_TOP_K        = env.int('KNOWLEDGE_TOP_K', default=4)
# Vector-only hits farther than this cosine distance are not relevant enough to cite.
KNOWLEDGE_MAX_DISTANCE = env.float('KNOWLEDGE_MAX_DISTANCE', default=0.55)
# T-4040d: org admins' own knowledge (FAQs, project notes): per-source text size, sources and
# passages per organization (each passage is one embedding call on upload).
KNOWLEDGE_ORG_MAX_CHARS    = env.int('KNOWLEDGE_ORG_MAX_CHARS', default=200_000)
KNOWLEDGE_ORG_MAX_SOURCES  = env.int('KNOWLEDGE_ORG_MAX_SOURCES', default=50)
KNOWLEDGE_ORG_MAX_PASSAGES = env.int('KNOWLEDGE_ORG_MAX_PASSAGES', default=2000)

# AI backend switcher: 'gemini' (cloud) or 'local' (Ollama)
AI_BACKEND         = env('AI_BACKEND',         default='gemini').strip().lower()
# T-1120 (ADR-028): providers tried in this order; unconfigured ones are skipped.
# Default: AI_BACKEND only (no failover, no extra cost). E.g. "gemini,openai,local".
AI_PROVIDER_ORDER  = [p.strip().lower() for p in env.list('AI_PROVIDER_ORDER', default=[AI_BACKEND]) if p.strip()]
AI_TIMEOUT_S       = env.float('AI_TIMEOUT_S', default=30.0)
AI_MAX_TOOL_STEPS  = env.int('AI_MAX_TOOL_STEPS', default=5)        # T-2010: model calls per turn
AI_BREAKER_FAILURES = env.int('AI_BREAKER_FAILURES', default=5)     # per provider …
AI_BREAKER_SECONDS  = env.int('AI_BREAKER_SECONDS',  default=120)   # … within / open for
AI_OPENAI_BASE_URL = env('AI_OPENAI_BASE_URL', default='https://api.openai.com/v1')
AI_OPENAI_API_KEY  = env('AI_OPENAI_API_KEY',  default='')
AI_OPENAI_MODEL    = env('AI_OPENAI_MODEL',    default='')
LOCAL_MODEL        = env('LOCAL_MODEL',        default='qwen2.5:7b')
LOCAL_VISION_MODEL = env('LOCAL_VISION_MODEL', default='llava:7b')
OLLAMA_BASE_URL    = env('OLLAMA_BASE_URL',    default='http://localhost:11434')

# ADR-115: an organization's own AI provider (Settings > AI provider). Keys are stored encrypted
# (FIELD_ENCRYPTION_KEYS); the variables above stay the platform's own AI.
# Internal hosts organizations may use as a Local endpoint ("host" or "host:port"). Empty: public HTTPS only.
AI_LOCAL_ALLOWED_HOSTS = env.list('AI_LOCAL_ALLOWED_HOSTS', default=[])
# Output tokens added to every limit for organization providers: models that reason count it as output.
AI_REASONING_HEADROOM  = env.int('AI_REASONING_HEADROOM', default=4096)
# QA-BE-045: an organization's server may be slow on purpose. Per web process: how many such operations run at
# once (half of the threads by default) and how many of one organization; then seconds for one whole operation,
# in web processes (below the proxy's 130 s) and in workers.
AI_OWN_WEB_CALLS         = env.int('AI_OWN_WEB_CALLS', default=max(1, env.int('GUNICORN_THREADS', default=8) // 2))
AI_OWN_WEB_CALLS_PER_ORG = env.int('AI_OWN_WEB_CALLS_PER_ORG', default=3)
AI_OWN_WEB_LIMIT_S       = env.float('AI_OWN_WEB_LIMIT_S', default=110.0)
# QA-BE-051: the same per worker container: all processes but one (``CELERY_CONCURRENCY``), at least one.
AI_OWN_WORKER_CALLS      = env.int('AI_OWN_WORKER_CALLS', default=max(1, env.int('CELERY_CONCURRENCY', default=4) - 1))
AI_OWN_WORKER_LIMIT_S    = env.float('AI_OWN_WORKER_LIMIT_S', default=240.0)
# Used for OpenAI organizations that name no other model for these two jobs.
AI_ORG_OPENAI_TRANSCRIPTION_MODEL = env('AI_ORG_OPENAI_TRANSCRIPTION_MODEL', default='whisper-1')
AI_ORG_OPENAI_EMBEDDING_MODEL     = env('AI_ORG_OPENAI_EMBEDDING_MODEL', default='text-embedding-3-small')

# Media files (uploaded docs, generated PDFs)
MEDIA_URL  = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Cloudinary media storage
# Get credentials from: cloudinary.com → Dashboard → API Keys
CLOUDINARY_STORAGE = {
    'CLOUD_NAME': env('CLOUDINARY_CLOUD_NAME', default=''),
    'API_KEY':    env('CLOUDINARY_API_KEY',    default=''),
    'API_SECRET': env('CLOUDINARY_API_SECRET', default=''),
}
if CLOUDINARY_STORAGE['CLOUD_NAME']:
    STORAGES = {
        'default':     {'BACKEND': 'cloudinary_storage.storage.MediaCloudinaryStorage'},
        'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
    }

# Base URL for generating absolute links (PDF download, etc.)
BASE_URL = env('BASE_URL', default='http://127.0.0.1:8000')

# Prometheus — restrict /metrics/ to internal IPs only (Prometheus scraper + localhost).
# Set PROMETHEUS_ALLOWED_IPS to a comma-separated list in production env.
# Example: "10.0.0.0/8,172.16.0.0/12,127.0.0.1"
PROMETHEUS_METRICS_EXPORT_PORT = env.int('PROMETHEUS_METRICS_EXPORT_PORT', default=0)
PROMETHEUS_ALLOWED_IPS = env.list('PROMETHEUS_ALLOWED_IPS', default=['127.0.0.1', '::1'])
# Bearer token a remote Prometheus sends to /metrics/ (>= 16 characters; empty = off). ADR-050.
PROMETHEUS_METRICS_TOKEN = env('PROMETHEUS_METRICS_TOKEN', default='')
# Request-latency buckets include the SLO thresholds: 0.3 s (REST) and 0.4 s (search) (ADR-050).
PROMETHEUS_LATENCY_BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.75, 1.0, 2.5, 5.0, 8.0,
                              10.0, 25.0, 60.0, float('inf'))
# Celery workers serve /metrics on this port when > 0 (config/celery.py). Several pool
# processes need PROMETHEUS_MULTIPROC_DIR, or only the parent's samples are served.
WORKER_METRICS_PORT = env.int('WORKER_METRICS_PORT', default=0)
# Address the worker metrics server binds to. The port has no authentication: keep it on a
# private network (same host, VPN or security group), never on the internet.
WORKER_METRICS_ADDR = env('WORKER_METRICS_ADDR', default='0.0.0.0')  # nosec B104 - private network, see above

# Safepay (primary online payment gateway)
# Sign up at: https://getsafepay.com
# Dashboard → Settings → API Keys
SAFEPAY_MERCHANT_KEY  = env('SAFEPAY_MERCHANT_KEY',  default='')
SAFEPAY_SECRET_KEY    = env('SAFEPAY_SECRET_KEY',    default='')
SAFEPAY_ENVIRONMENT   = env('SAFEPAY_ENVIRONMENT',   default='sandbox')  # 'sandbox' | 'production'

# bSecure (secondary online payment gateway)
# Sign up at: https://bsecure.pk
BSECURE_CLIENT_ID     = env('BSECURE_CLIENT_ID',     default='')
BSECURE_CLIENT_SECRET = env('BSECURE_CLIENT_SECRET', default='')
BSECURE_ENVIRONMENT   = env('BSECURE_ENVIRONMENT',   default='sandbox')  # 'sandbox' | 'production'

# Sentry error tracking
SENTRY_DSN = env('SENTRY_DSN', default='')
if SENTRY_DSN:
    import sentry_sdk
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.celery import CeleryIntegration
    from sentry_sdk.integrations.redis import RedisIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration
    import logging as _logging

    from apps.core.log_filters import sentry_privacy_options   # QA-BE-028 / QA-BE-035

    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[
            DjangoIntegration(transaction_style='url'),
            CeleryIntegration(monitor_beat_tasks=True),
            RedisIntegration(),
            LoggingIntegration(
                level=_logging.INFO,        # breadcrumb level
                event_level=_logging.ERROR, # only ERROR+ creates Sentry events
            ),
        ],
        traces_sample_rate=0.1,
        profiles_sample_rate=0.1,
        attach_stacktrace=True,
        environment='production' if not DEBUG else 'development',
        **sentry_privacy_options(),   # no PII, no frame locals, every string masked (QA-BE-035)
        ignore_errors=[KeyboardInterrupt],
    )

# Structured JSON logging — organization_id and lead_id are injected into every
# record by TraceContextFilter so all stdout lines are tenant-correlated.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'trace_context': {
            '()': 'apps.core.log_filters.TraceContextFilter',
        },
        'personal_data': {                          # QA-BE-028: phone numbers and emails masked
            '()': 'apps.core.log_filters.PersonalDataFilter',
        },
    },
    'formatters': {
        # Production: compact JSON consumed by log aggregators (Datadog, Loki, etc.)
        'json': {
            '()': 'pythonjsonlogger.jsonlogger.JsonFormatter',
            'format': (
                '%(asctime)s %(name)s %(levelname)s '
                '%(request_id)s %(organization_id)s %(lead_id)s %(message)s'
            ),
        },
        # Development: human-readable with trace fields visible
        'simple': {
            'format': '[%(levelname)s] %(name)s req=%(request_id)s org=%(organization_id)s lead=%(lead_id)s: %(message)s',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'json' if not DEBUG else 'simple',
            'filters': ['trace_context', 'personal_data'],
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'django':         {'handlers': ['console'], 'level': 'WARNING', 'propagate': False},
        'django.request': {'handlers': ['console'], 'level': 'ERROR',   'propagate': False},
        'api.audit':      {'handlers': ['console'], 'level': 'INFO',    'propagate': False},
        'apps':           {'handlers': ['console'], 'level': 'INFO',    'propagate': False},
    },
}

# OpenTelemetry
OTEL_SERVICE_NAME = env('OTEL_SERVICE_NAME', default='realtron-ai')
OTEL_EXPORTER_OTLP_ENDPOINT = env('OTEL_EXPORTER_OTLP_ENDPOINT', default='http://localhost:4317')
OTEL_EXPORTER_TYPE = env('OTEL_EXPORTER_TYPE', default='tempo')
ENVIRONMENT = env('ENVIRONMENT', default='development')

# PII masking — paths that bypass PIIMaskingMiddleware
# Rules:
#   - auth / registration: need raw phone to create/verify users
#   - compliance: writes its own anonymised data
#   - whatsapp/webhook: HMAC-signed by Meta — body must not be modified
PRIVACY_MASK_EXEMPT_PATHS = [
    '/api/v1/compliance/',
    '/api/v1/auth/',
    '/api/v1/organizations/register/',
    '/api/v1/whatsapp/webhook/',
    # Signed provider callbacks: a changed body fails its signature (KI-097).
    '/api/v1/payments/webhook/',
    '/api/v1/billing/webhook/',
    '/api/v1/verification/webhook/',
    '/api/v1/voice/webhook/',
    '/public/',  # viral referral endpoints — user voluntarily submits phone for WA deep-link
]

# Per-endpoint allow-list (T-1033, owner decision 2026-11-23): these top-level
# JSON fields legitimately carry contact/identity data and pass unmasked; every
# other field in the same body (free text: bio, notes, messages) is still masked.
_AGENT_CONTACT = ['phone', 'whatsapp_number', 'email', 'license_number',
                  'national_id_number', 'tax_id_number']
PRIVACY_MASK_FIELD_ALLOWLIST = [
    {'path': r'^/api/v1/conversations/[0-9a-f-]{36}/messages/$', 'methods': ['POST'],
     'fields': ['client_message_id']},                        # an id; `text` stays masked
    {'path': r'^/api/v1/organizations/me/members/$', 'methods': ['POST'],
     'fields': ['phone']},                                    # invite looks the user up by phone
    {'path': r'^/api/v1/agents/register/$', 'methods': ['POST'],
     'fields': _AGENT_CONTACT},                               # agent's own contact details
    {'path': r'^/api/v1/agents/me/$', 'methods': ['PATCH', 'PUT'],
     'fields': _AGENT_CONTACT},                               # agent edits own profile
    {'path': r'^/api/v1/agents/\d+/$', 'methods': ['PATCH', 'PUT'],
     'fields': _AGENT_CONTACT},                               # admin edits an agent
    {'path': r'^/api/v1/verification/fraud/blacklist/$', 'methods': ['POST'],
     'fields': ['token']},                                    # admin; a masked entry would match nobody (encrypted at rest)
    {'path': r'^/api/v1/organizations/$', 'methods': ['POST'],
     'fields': ['phone', 'email']},                           # admin creates an org: business contact
    {'path': r'^/api/v1/organizations/(me|[0-9a-f-]{36})/$', 'methods': ['PATCH', 'PUT'],
     'fields': ['phone', 'email']},                           # org business contact
    {'path': r'^/api/v1/whatsapp/config/$', 'methods': ['PATCH'],
     'fields': ['display_phone', 'localized_greeting']},      # FBG-067: the business number, and its public greeting
    {'path': r'^/api/v1/leads/$', 'methods': ['POST'],
     'fields': ['phone']},                                    # FBG-065: a lead added by hand is found by phone
    {'path': r'^/api/v1/moderation/items/[0-9a-f-]{36}/decision/$', 'methods': ['POST'],
     'fields': ['seen']},                                     # FBG-096: a SHA-256 digest, never personal data
    # KI-142 (owner decision 2026-11-30): an org admin publishes the org's own FAQ, office phones
    # and emails included; the file upload's text follows the same rule (ai.knowledge_views).
    {'path': r'^/api/v1/ai/knowledge/$', 'methods': ['POST'],
     'fields': ['text', 'title']},
    # ADR-115: digits inside a key, model id or address are not personal data; a masked key would not work.
    {'path': r'^/api/v1/ai/providers/(local|gemini|claude|openai|deepseek)/(models/|test/)?$', 'methods': ['POST', 'PUT'],
     'fields': ['api_key', 'model', 'base_url', 'options']},
]