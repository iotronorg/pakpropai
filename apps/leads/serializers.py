from rest_framework import serializers

from . import privacy
from .models import Lead, LeadActivity, LeadScoreHistory, Appointment, ConversationMessage


def _person_phone(person, lead) -> str | None:
    if person is None or (person.pk == lead.user_id and privacy.withheld(lead)):
        return None
    return person.phone


class LeadSerializer(serializers.ModelSerializer):
    phone             = serializers.SerializerMethodField(help_text='null: the person stopped sharing it')
    contact_withheld  = serializers.SerializerMethodField()
    name              = serializers.SerializerMethodField(help_text='A lead added by hand: the name your team typed')
    conversation      = serializers.SerializerMethodField()
    intent_score      = serializers.IntegerField(source='score', read_only=True)
    score_factors     = serializers.JSONField(read_only=True)
    location_interest = serializers.CharField(source='city_interest', read_only=True, allow_blank=True)
    assigned_agent_id = serializers.PrimaryKeyRelatedField(
        source='assigned_agent', read_only=True
    )
    assigned_agent_name = serializers.CharField(
        source='assigned_agent.name', read_only=True, allow_null=True, default=None
    )
    wa_session_id = serializers.SerializerMethodField()
    stage = serializers.SerializerMethodField(help_text='Pipeline stage (T-3030); null without an organization')
    # FBG-015 / FBG-016: from the list annotations (null where a lead was not read through LeadViewSet)
    organization_id = serializers.SerializerMethodField(help_text='FBG-041 (same as `organization`)')
    permissions = serializers.SerializerMethodField(help_text='What the caller may do with this lead (FBG-046)')
    last_activity_at = serializers.SerializerMethodField()
    last_message_preview = serializers.SerializerMethodField()
    needs_reply = serializers.SerializerMethodField()
    contact_id = serializers.UUIDField(source='user_id', read_only=True, allow_null=True,
                                       help_text='FBG-155: the person, as `leads/contacts/{contact_id}/`')

    def get_name(self, obj) -> str | None:
        from .manual import person_name
        return person_name(obj)

    def get_organization_id(self, obj) -> str | None:
        return str(obj.organization_id) if obj.organization_id else None

    def get_permissions(self, obj) -> dict | None:
        request = self.context.get('request') if isinstance(self.context, dict) else None
        user = getattr(request, 'user', None)
        if user is None or not getattr(user, 'is_authenticated', False):
            return None
        cache = self.context.setdefault('_lead_perm_ctx', {})
        if 'staff' not in cache:
            from apps.core.scope import ORG_WRITE_ADMINS, STAFF, is_admin_for, org_role
            org, role = org_role(user)
            staff = is_admin_for(user, ORG_WRITE_ADMINS) if user.role == 'admin' else role in STAFF
            cache.update(staff=staff, org_id=getattr(org, 'pk', None),
                         agent_id=getattr(getattr(user, 'agent_profile', None), 'pk', None))
        staff = cache['staff'] and (user.role == 'admin' or cache['org_id'] == obj.organization_id)
        own = cache['agent_id'] is not None and cache['agent_id'] == obj.assigned_agent_id
        contact = not privacy.withheld(obj)
        return {'can_edit': staff or own, 'can_move_stage': staff or own, 'can_assign': staff,
                'can_message': (staff or own) and contact, 'can_add_note': staff or own}

    def _chat_hidden(self) -> bool:
        """KI-159: a platform admin who reads leads but not chats (compliance, billing)."""
        request = self.context.get('request') if isinstance(self.context, dict) else None
        user = getattr(request, 'user', None)
        if getattr(user, 'role', None) != 'admin':
            return False
        from apps.core.scope import CHAT_ADMINS, is_admin_for
        return not is_admin_for(user, CHAT_ADMINS)

    def get_conversation(self, obj) -> dict | None:
        """
        FBG-016 (lead detail only): the WhatsApp conversation's controller (``ai``/``agent``),
        ``controlled_by``, ``handoff_requested_at``, ``window_expires_at``/``window_open`` and ``opted_out``.
        """
        if not (isinstance(self.context, dict) and self.context.get('with_conversation')) or not obj.user_id \
                or self._chat_hidden():
            return None
        from apps.whatsapp import control
        from .contacts import sessions
        session = (sessions(obj.user, obj.organization_id).select_related('controlled_by')
                   .order_by('-last_message_at').first())
        return control.state(session) if session is not None else None

    def get_last_activity_at(self, obj) -> str | None:
        value = getattr(obj, 'last_activity_at', None)
        return value.isoformat() if value else None

    def get_last_message_preview(self, obj) -> str | None:
        return None if self._chat_hidden() else getattr(obj, 'last_message_preview', None)

    def get_needs_reply(self, obj) -> bool | None:
        return getattr(obj, 'needs_reply', None)

    def get_phone(self, obj) -> str | None:
        return privacy.phone(obj)

    def get_contact_withheld(self, obj) -> bool:
        return privacy.withheld(obj)

    def get_stage(self, obj) -> dict | None:
        from . import pipeline
        if obj.organization_id is None:
            return None
        firsts = self.context.setdefault('_first_stage', {}) if isinstance(self.context, dict) else {}
        if obj.organization_id not in firsts:
            firsts[obj.organization_id] = pipeline.first_stage(obj.organization)
        return pipeline.stage_dict(pipeline.current(obj, firsts[obj.organization_id]))

    def get_wa_session_id(self, obj) -> str | None:
        if privacy.withheld(obj):
            return None
        if obj.organization_id and hasattr(obj, 'latest_session_id'):      # list_filters.annotate_activity
            return str(obj.latest_session_id) if obj.latest_session_id else None
        from apps.whatsapp.models import WhatsAppSession
        session = (
            WhatsAppSession.objects
            .filter(user=obj.user, organization=obj.organization)
            .only('id')
            .order_by('-last_message_at')
            .first()
        )
        return str(session.id) if session else None

    class Meta:
        model  = Lead
        fields = (
            'id', 'phone', 'name', 'intent', 'intent_score',
            'location_interest', 'budget_min', 'budget_max', 'budget_currency',
            'status', 'stage', 'stage_changed_at', 'priority', 'routing_state',
            'notes', 'source', 'intent_signals', 'score_factors',
            'organization',
            'assigned_agent_id', 'assigned_agent_name',
            'last_contacted_at', 'created_at',
            'wa_session_id', 'contact_withheld',
            'last_activity_at', 'last_message_preview', 'needs_reply',
            'organization_id', 'permissions', 'conversation', 'contact_id',
        )
        read_only_fields = (
            'id', 'phone', 'name', 'intent', 'intent_score',
            'location_interest', 'budget_min', 'budget_max', 'budget_currency',
            'priority', 'routing_state', 'stage_changed_at',
            'source', 'intent_signals', 'score_factors',
            'organization',
            'assigned_agent_id', 'assigned_agent_name',
            'last_contacted_at', 'created_at',
            'wa_session_id',
        )


class ConversationMessageSerializer(serializers.ModelSerializer):
    sender_phone = serializers.SerializerMethodField()
    sender_name  = serializers.CharField(source='sender.name',  read_only=True, allow_null=True)

    def get_sender_phone(self, m) -> str | None:
        return _person_phone(m.sender, m.lead)

    class Meta:
        model  = ConversationMessage
        fields = ('id', 'direction', 'channel', 'body',
                  'sender_phone', 'sender_name', 'wa_message_id', 'created_at',
                  'msg_type', 'delivery_status', 'status_at', 'error_code')


class AppointmentSerializer(serializers.ModelSerializer):
    lead_phone      = serializers.SerializerMethodField()
    lead_name       = serializers.SerializerMethodField()
    agent_name      = serializers.CharField(source='agent.name', read_only=True, allow_null=True)
    property_title  = serializers.CharField(source='property.title', read_only=True, allow_null=True)
    duration_minutes = serializers.IntegerField(min_value=5, max_value=480, required=False)
    participants    = serializers.ListField(child=serializers.CharField(max_length=80), max_length=5, required=False)
    organization_id = serializers.SerializerMethodField(help_text="The lead's organization (FBG-041)")

    def get_organization_id(self, a) -> str | None:
        org_id = getattr(a.lead, 'organization_id', None) if a.lead_id else None
        if org_id is None and a.agent_id:
            org_id = a.agent.organization_id
        return str(org_id) if org_id else None

    class Meta:
        model  = Appointment
        fields = (
            'id', 'lead', 'lead_phone', 'lead_name', 'property', 'property_title',
            'agent', 'agent_name', 'scheduled_at', 'duration_minutes',
            'status', 'notes', 'location', 'meeting_url', 'participants', 'timezone',
            'reminder_sent_at', 'created_by',
            'created_at', 'updated_at', 'organization_id',
        )
        read_only_fields = ('id', 'lead_phone', 'lead_name', 'agent_name', 'property_title',
                            'timezone', 'reminder_sent_at', 'created_by', 'created_at', 'updated_at')

    def get_lead_name(self, obj) -> str | None:
        from .manual import person_name
        return person_name(obj.lead) if obj.lead_id else None

    def get_lead_phone(self, a) -> str | None:
        return privacy.phone(a.lead)

    def validate(self, attrs):
        request = self.context.get('request')
        if not request or request.user.role == 'admin':
            return attrs

        from apps.core.permissions import get_user_org
        org = get_user_org(request.user)

        lead  = attrs.get('lead')
        agent = attrs.get('agent')
        prop  = attrs.get('property')

        if org is None:
            # A freelancer may only use their own leads, calendar and listings (T-2060).
            me = getattr(request.user, 'agent_profile', None)
            if lead and (me is None or lead.assigned_agent_id != me.pk):
                raise serializers.ValidationError({'lead': 'This lead is not assigned to you.'})
            if agent and (me is None or agent.pk != me.pk):
                raise serializers.ValidationError({'agent': 'You can only use your own calendar.'})
            if prop and (me is None or prop.listed_by_agent_id != me.pk):
                raise serializers.ValidationError({'property': 'This is not your listing.'})
            return attrs

        if lead and lead.organization_id != org.id:
            raise serializers.ValidationError(
                {'lead': 'Lead does not belong to your organisation.'}
            )
        if agent and agent.organization_id != org.id:
            raise serializers.ValidationError(
                {'agent': 'Agent does not belong to your organisation.'}
            )
        if prop and prop.organization_id != org.id:
            raise serializers.ValidationError(
                {'property': 'Property does not belong to your organisation.'}
            )

        return attrs


class LeadActivitySerializer(serializers.ModelSerializer):
    actor_phone = serializers.SerializerMethodField()
    actor_name  = serializers.CharField(source='actor.name',  read_only=True, allow_null=True)

    def get_actor_phone(self, a) -> str | None:
        return _person_phone(a.actor, a.lead)

    class Meta:
        model  = LeadActivity
        fields = ('id', 'action', 'notes', 'meta', 'actor_phone', 'actor_name', 'created_at')


class LeadSendMessageSerializer(serializers.Serializer):
    body = serializers.CharField(max_length=4096, trim_whitespace=True)
    buttons = serializers.ListField(child=serializers.CharField(max_length=20), max_length=3, required=False)


class LeadSendTemplateSerializer(serializers.Serializer):
    template_name = serializers.CharField(max_length=100)
    language = serializers.CharField(max_length=10, required=False, default='en')
    variables = serializers.ListField(child=serializers.CharField(max_length=200, allow_blank=True),
                                      max_length=10, required=False)


class LeadSendListingSerializer(serializers.Serializer):
    property_id = serializers.UUIDField()
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)


class LeadNoteSerializer(serializers.Serializer):
    """FBG-045: an internal note on a lead's timeline."""
    action = serializers.ChoiceField(choices=['note'], default='note')
    notes = serializers.CharField(max_length=2000, trim_whitespace=True)


class LeadScoreHistorySerializer(serializers.ModelSerializer):
    changed_by_phone = serializers.CharField(source='changed_by.phone', read_only=True, allow_null=True)

    class Meta:
        model  = LeadScoreHistory
        fields = ('id', 'old_score', 'new_score', 'reason', 'changed_by_phone', 'created_at')
