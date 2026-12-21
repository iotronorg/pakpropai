"""
OpenAPI descriptions of the inventory feed actions (FBG-173). The actions answer with hand-built
dicts or another serializer than the viewset's; these describe them for the schema only. Keep them
in step with ``views.py``.
"""
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import serializers as s

ERROR = OpenApiResponse(description='Refused; `detail` and `error_info` (ADR-017)')

test = extend_schema(
    request=None,
    responses={200: inline_serializer('ConnectionTestResult', {
        'status': s.ChoiceField(choices=['connected', 'error']),
        'detail': s.CharField(help_text='English summary'),
        'code': s.ChoiceField(
            required=False,
            choices=['inventory.portal_auth', 'inventory.portal_not_found', 'inventory.portal_rejected',
                     'inventory.portal_unreachable', 'inventory.portal_bad_response'],
            help_text='With `error` only: why the platform could not be read (KI-149)'),
        'listings': s.IntegerField(required=False, help_text='Listings the platform returned (at most 1)')}),
        404: ERROR},
    description='Asks the platform for one listing with the stored credentials. `connected` with `listings` 0 '
                'means the platform accepted the key and has no listings; a refused key, a wrong address, '
                'an unreachable platform or a body that is not a feed answer `error` with a `code`.')
sync = extend_schema(
    request=None,
    responses={202: inline_serializer('ConnectionSyncQueued', {'detail': s.CharField()}), 404: ERROR},
    description='Queues a sync; `sync_status` becomes `syncing` until it finishes (`idle`) or fails (`error`, '
                'with `error_detail`: a fixed English sentence). A refused key or wrong address fails at once; '
                'an unreachable platform is retried for about 30 minutes first.')


def logs(view_method):
    from .views import WebhookDeliveryRecordSerializer
    return extend_schema(responses={200: WebhookDeliveryRecordSerializer(many=True), 404: ERROR},
                         description='The 100 most recent outbound webhook deliveries, newest first.')(view_method)


def resolve(view_method):
    from .views import SyncConflictAlertSerializer
    return extend_schema(
        request=inline_serializer('ConflictResolveRequest', {
            'resolution': s.ChoiceField(choices=['internal_wins', 'external_wins', 'manual'])}),
        responses={200: SyncConflictAlertSerializer, 400: ERROR, 404: ERROR},
        description='Records how the conflict was settled. `inventory.invalid_resolution` 400 for another '
                    'value.')(view_method)
