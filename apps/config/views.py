from django.conf import settings
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.permissions import PlatformSystem

from . import openapi as API
from .models import SystemConfig
from .services import SystemConfigService, SENTINEL


def unfrozen_flags() -> set[str]:
    """Frozen modules (MVP_SCOPE §4.2) the deploy allows the API to switch on (FBG-119): ``CONFIG_UNFROZEN_FLAGS``."""
    return {k.strip() for k in getattr(settings, 'CONFIG_UNFROZEN_FLAGS', []) if k.strip()}


def _on(value) -> bool:
    return str(value).strip().lower() == 'true'


class ConfigView(APIView):
    """
    GET  /api/v1/config/  — every key with the value the platform uses (database, then environment,
         then default) and where it came from; secrets are masked if set (FBG-124)
    PATCH /api/v1/config/ — bulk update; sentinel values are skipped

    Super and ops admins only (FBG-119): the other platform roles must not read bank details or
    replace secrets. A frozen module (``release_checks.FROZEN_FLAGS``) is switched on only when the
    deploy lists it in ``CONFIG_UNFROZEN_FLAGS`` (owner decision 2026-12-08). Every change is audited
    by key name; values never go in the audit (FBG-120).
    """
    permission_classes = [PlatformSystem]

    @API.config
    def get(self, request):
        data, sources = {}, {}
        for key in SystemConfig.DEFAULTS:
            value, source = SystemConfigService.effective(key)
            sources[key] = source
            if key in SystemConfig.SENSITIVE_KEYS:
                data[key] = SENTINEL if value else ''
            else:
                data[key] = value

        missing = SystemConfigService.get_missing_required()
        data['setup_complete']   = len(missing) == 0
        data['missing_required'] = missing
        data['sources']          = sources
        data['read_only']        = sorted(SystemConfig.ENV_ONLY_KEYS)
        return Response(data)

    @API.config_update
    def patch(self, request):
        from apps.core.errors import ApiError
        from apps.core.release_checks import FROZEN_FLAGS
        incoming = request.data if isinstance(request.data, dict) else {}
        to_save  = {}

        for key, value in incoming.items():
            if key not in SystemConfig.DEFAULTS or key in SystemConfig.ENV_ONLY_KEYS:
                continue
            if value == SENTINEL:
                continue
            to_save[key] = value

        refused = sorted(k for k, v in to_save.items()
                         if k in FROZEN_FLAGS and _on(v) and k not in unfrozen_flags()
                         and not _on(SystemConfigService.get(k, 'false')))
        if refused:
            raise ApiError(f'Frozen for the MVP (MVP_SCOPE §4.2): {", ".join(refused)}. The deploy must list '
                           'them in CONFIG_UNFROZEN_FLAGS first.', 'config.frozen_flag', 400)

        changed = sorted(k for k, v in to_save.items() if str(v) != SystemConfigService.get(k, ''))
        if to_save:
            SystemConfigService.bulk_set(to_save, user=request.user)
        if changed:
            from apps.core.models import AuditLog
            AuditLog.log(actor=request.user, action=AuditLog.Action.CONFIG, detail='config.updated',
                         after={'keys': changed}, request=request)

        # Return updated config (same shape as GET)
        return self.get(request)
