import logging
import re
import time
import uuid

from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone

logger = logging.getLogger(__name__)
audit_logger = logging.getLogger('api.audit')

_REQUEST_ID_RE = re.compile(r'^[A-Za-z0-9._-]{8,64}$')


class ApiNoStoreMiddleware:
    """
    QA-BE-041: API answers carry personal data (the user, leads, client messages)
    and must not stay in a browser's or proxy's cache after sign-out (ASVS V14.3).
    Every /api/ answer without a policy of its own gets ``private, no-store``;
    public answers that choose ``public, max-age`` keep it. Placed outside the
    error and security middleware so their short-circuit answers get it too.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path_info.startswith('/api/') and not response.has_header('Cache-Control'):
            response['Cache-Control'] = 'private, no-store'
        return response


class RequestIdMiddleware:
    """
    ADR-017: one id per request, for support tickets and log correlation.

    A well-formed inbound ``X-Request-ID`` (8–64 chars of ``[A-Za-z0-9._-]``,
    e.g. from the load balancer or the frontend) is kept; anything else is
    replaced by a fresh UUID so a client cannot inject log content. The id is
    set on ``request.request_id``, normalised into ``META`` (read by
    ApiSecurityMiddleware), put in the log context and echoed in the
    ``X-Request-ID`` response header. Error bodies carry it (exception handler).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from apps.core.context import set_request_id

        inbound = request.META.get('HTTP_X_REQUEST_ID', '')
        request_id = inbound if _REQUEST_ID_RE.match(inbound) else uuid.uuid4().hex
        request.request_id = request_id
        request.META['HTTP_X_REQUEST_ID'] = request_id
        set_request_id(request_id)
        try:
            response = self.get_response(request)
        finally:
            set_request_id('')
        response['X-Request-ID'] = request_id
        return response


class ActiveOrganizationMiddleware:
    """
    ADR-020: ``X-Organization-ID`` selects which of the caller's organizations a
    request acts for (multi-org freelancers, owners of several orgs). The raw
    value goes into a context var; ``get_user_org()`` checks it against the
    user's active memberships when it is used (authentication happens later,
    inside DRF). A malformed value means "no organization", never the default.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from apps.core.context import INVALID_ORG, set_requested_org_id

        raw = request.META.get('HTTP_X_ORGANIZATION_ID', '').strip()
        value = ''
        if raw:
            try:
                value = str(uuid.UUID(raw))
            except ValueError:
                value = INVALID_ORG
        set_requested_org_id(value)
        try:
            return self.get_response(request)
        finally:
            set_requested_org_id('')


_LAST_ACTIVE_TTL = 300  # seconds — throttle DB writes to once per 5 min per user


class LastActiveMiddleware:
    """
    Updates User.last_active on each authenticated API request, throttled to once
    every 5 minutes via Redis to avoid a DB write on every single request.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        self._touch(request)
        return response

    @staticmethod
    def _touch(request):
        user = getattr(request, 'user', None)
        if user is None or not user.is_authenticated:
            return
        key = f'last_active:{user.pk}'
        if cache.get(key):
            return
        try:
            user.last_active = timezone.now()
            user.save(update_fields=['last_active'])
            cache.set(key, 1, _LAST_ACTIVE_TTL)
        except Exception:
            pass  # never block the response


class TenantIsolationMiddleware:
    """
    Attaches tenant context to every authenticated request from agent/developer users.

    Sets:
      request.agent_profile  — the user's Agent record (or None)
      request.organization   — the Organization this user controls or belongs to:
                               the active membership's org (ADR-020: the
                               X-Organization-ID selection or the primary one;
                               None for freelancers without a membership)

    Non-blocking: never raises. Misconfigurations are logged as warnings so admins
    can detect users with role=agent|developer but no linked record.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        self._attach_tenant(request)
        # Route DB queries for this request to the org's regional cluster
        try:
            from apps.infra.db_router import set_db_org, clear_db_org
            set_db_org(getattr(request, 'organization', None))
        except Exception:
            pass
        try:
            return self.get_response(request)
        finally:
            try:
                from apps.infra.db_router import clear_db_org
                clear_db_org()
            except Exception:
                pass

    @staticmethod
    def _attach_tenant(request):
        request.agent_profile = None
        request.organization  = None

        user = getattr(request, 'user', None)
        if user is None or not user.is_authenticated:
            return

        role = getattr(user, 'role', None)
        if role not in ('agent', 'developer'):
            return

        from apps.core.permissions import get_user_org
        request.organization = get_user_org(user)   # active membership (ADR-020)
        if role == 'developer':
            return

        # role == 'agent'
        try:
            request.agent_profile = user.agent_profile
        except Exception:
            logger.warning(
                "TenantIsolationMiddleware: user %s has role=agent but no agent_profile. "
                "Link an Agent record via admin to restore data access.",
                user.id,
            )


class TraceContextMiddleware:
    """
    Populates per-request organization_id and lead_id context vars so that every
    log line emitted during this request automatically carries those identifiers.

    Must be placed AFTER TenantIsolationMiddleware (which resolves
    request.organization) and BEFORE RequestAuditMiddleware (so audit log lines
    are already tagged).

    Views that identify a lead should call:
        from apps.core.context import set_trace_context
        set_trace_context(lead_id=str(lead.pk))
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from apps.core.context import set_trace_context, clear_trace_context

        org = getattr(request, 'organization', None)
        set_trace_context(organization_id=str(org.pk) if org else '')
        try:
            return self.get_response(request)
        finally:
            clear_trace_context()


class RequestAuditMiddleware:
    """
    Logs every API request as a structured audit entry: method, path, user,
    HTTP status, and wall-clock duration. Uses a dedicated 'api.audit' logger
    so the output can be routed to a separate log file or external sink.
    Only fires for /api/ paths to avoid polluting with static/admin noise.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.path.startswith('/api/'):
            return self.get_response(request)

        t0 = time.monotonic()
        response = self.get_response(request)
        duration_ms = int((time.monotonic() - t0) * 1000)

        user = getattr(request, 'user', None)
        uid  = str(user.pk) if user and user.is_authenticated else 'anon'
        role = getattr(user, 'role', '-') if user and user.is_authenticated else '-'

        audit_logger.info(
            '%s %s user=%s role=%s status=%d %dms',
            request.method,
            request.path,
            uid,
            role,
            response.status_code,
            duration_ms,
        )
        return response


class TenantDomainMiddleware:
    """
    Resolves the incoming Host header to an Organization and stores it as
    request.tenant_org for consumption by API key auth and external views.

    Resolution order:
      1. Redis cache  (TTL=300 s) — target < 2 ms overhead on hot paths
      2. DB lookup    — by org slug (subdomain) or custom_domain (FQDN)

    Subdomain pattern  : {slug}.realtron.ai  → Organization.slug
    Custom domain      : portal.imarat.ai    → Organization.custom_domain

    Unrecognized *custom* domains return 404 immediately; unrecognized
    subdomains (e.g. typos) pass through so Django URL routing handles them.
    Platform own domain and local dev hostnames are skipped silently.

    Performance: a Redis GET adds ≈ 1–2 ms; DB fallback ≈ 3–8 ms.
    Both are safely within the 12 ms SLA defined in the architecture spec.
    """

    _CACHE_TTL    = 300   # seconds
    _SENTINEL     = '__none__'
    # Operational endpoints are reached by internal names (``web:8000``) from Prometheus
    # and load-balancer health checks; they belong to no tenant (ADR-050).
    _OPERATIONAL_PATHS = ('/metrics/', '/health/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        short_circuit = self._resolve(request)
        if short_circuit is not None:
            return short_circuit
        return self.get_response(request)

    def _resolve(self, request) -> JsonResponse | None:
        """
        Populates request.tenant_org.
        Returns a 404 JsonResponse only for unrecognized custom domains.
        """
        request.tenant_org = None
        if request.path in self._OPERATIONAL_PATHS:
            return None

        from django.conf import settings
        host = request.get_host().split(':')[0].lower()
        platform_domain = getattr(settings, 'REALTRON_PLATFORM_DOMAIN', 'realtron.ai')

        # Skip resolution for the platform's own origin and local dev environments
        if host in (platform_domain, 'localhost', '127.0.0.1', 'testserver'):
            return None

        is_subdomain = host.endswith(f'.{platform_domain}')
        org = self._lookup(host, platform_domain, is_subdomain)

        if org is None and not is_subdomain:
            # Unrecognized custom domain — hard 404
            logger.info('TenantDomainMiddleware: unrecognized custom domain %s', host)
            return JsonResponse({'detail': 'Domain not recognized.'}, status=404)

        request.tenant_org = org
        return None

    def _lookup(self, host: str, platform_domain: str, is_subdomain: bool):
        """Cache-first DB lookup. Returns Organization or None."""
        from apps.organizations.models import Organization

        cache_key = f'tenant_domain:{host}'
        cached = cache.get(cache_key)

        if cached is not None:
            if cached == self._SENTINEL:
                return None
            try:
                return Organization.objects.only(
                    'id', 'name', 'slug', 'custom_domain',
                    'is_active', 'plan', 'country', 'measurement_system',
                ).get(pk=cached)
            except Organization.DoesNotExist:
                cache.delete(cache_key)

        if is_subdomain:
            slug = host[: -(len(platform_domain) + 1)]
            org = (
                Organization.objects
                .filter(slug=slug, is_active=True)
                .only('id', 'name', 'slug', 'custom_domain', 'is_active', 'plan', 'country', 'measurement_system')
                .first()
            )
        else:
            org = (
                Organization.objects
                .filter(custom_domain=host, is_active=True)
                .only('id', 'name', 'slug', 'custom_domain', 'is_active', 'plan', 'country', 'measurement_system')
                .first()
            )

        cache.set(cache_key, str(org.pk) if org else self._SENTINEL, self._CACHE_TTL)
        return org


class NulByteMiddleware:
    """
    QA-BE-008: refuse a NUL character in the path, query string or a JSON body with 400.

    Postgres text and jsonb cannot hold NUL, so any such value that reached a filter or a save
    raised ``DataError`` (500); found on 33 endpoints, public search among them. No real client
    sends one. Multipart and form bodies are left to their parsers (files may contain NUL bytes).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if self._has_nul(request):
            return JsonResponse({'detail': 'The request contains a NUL character.', 'code': 'bad_request'},
                                status=400)
        return self.get_response(request)

    @staticmethod
    def _has_nul(request) -> bool:
        if '\x00' in request.path or '%00' in request.META.get('QUERY_STRING', ''):
            return True
        if any('\x00' in k or any('\x00' in v for v in vs) for k, vs in request.GET.lists()):
            return True
        if 'json' in (request.content_type or '') and request.method in ('POST', 'PUT', 'PATCH'):
            try:
                body = request.body
            except Exception:
                return False                       # too large etc.: Django answers that itself
            if b'\x00' in body:
                return True
            if b'\\u0000' in body.lower():               # maybe an escaped NUL: decide on the parsed value
                import json
                try:
                    return _contains_nul(json.loads(body))
                except (ValueError, UnicodeDecodeError, RecursionError):
                    return False                   # not JSON: the parser answers 400 itself
        return False


def _contains_nul(value) -> bool:
    if isinstance(value, str):
        return '\x00' in value
    if isinstance(value, dict):
        return any(_contains_nul(k) or _contains_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_contains_nul(v) for v in value)
    return False
