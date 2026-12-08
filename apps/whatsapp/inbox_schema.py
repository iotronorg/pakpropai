"""Response shapes of the unified inbox, for the OpenAPI schema only (FBG-094). Rows are built in ``inbox.py``."""
from rest_framework import serializers


class _Person(serializers.Serializer):
    name = serializers.CharField(allow_null=True)
    phone = serializers.CharField(allow_null=True)
    contact_withheld = serializers.BooleanField()


class _Ref(serializers.Serializer):
    """A user: ``id`` is the user's UUID."""
    id = serializers.CharField()
    name = serializers.CharField(allow_null=True)


class _AgentRef(serializers.Serializer):
    """An agent profile: ``id`` is the agent's numeric id, as ``agent=`` filters take it (FBG-111)."""
    id = serializers.IntegerField()
    name = serializers.CharField(allow_null=True)


class _LastMessage(serializers.Serializer):
    direction = serializers.ChoiceField(choices=['in', 'out'])
    preview = serializers.CharField()
    at = serializers.DateTimeField()


class InboxRowSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=['whatsapp', 'thread'])
    id = serializers.CharField()
    lead_id = serializers.CharField(allow_null=True)
    subject = serializers.CharField(required=False, help_text='Threads only')
    status = serializers.CharField(required=False, help_text='Threads only')
    contact = _Person()
    assigned_agent = _AgentRef(allow_null=True)
    controller = serializers.CharField()
    controlled_by = _Ref(allow_null=True)
    needs_reply = serializers.BooleanField()
    handoff_requested_at = serializers.DateTimeField(allow_null=True)
    last_message = _LastMessage(allow_null=True)
    unread_count = serializers.IntegerField()
    window_expires_at = serializers.DateTimeField(allow_null=True)
    window_open = serializers.BooleanField(allow_null=True)
    opted_out = serializers.BooleanField()
    sort_at = serializers.DateTimeField(required=False, allow_null=True, help_text='List rows only')


class InboxPageSerializer(serializers.Serializer):
    results = InboxRowSerializer(many=True)
    next_cursor = serializers.CharField(allow_null=True)
