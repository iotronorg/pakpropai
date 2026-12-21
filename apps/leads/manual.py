"""
Leads a team member adds by hand: a walk-in or a phone call (FBG-065).

``POST leads/ {phone, name, intent?, budget_min?, budget_max?, location_interest?, notes?, assigned_agent_id?}``

Typing a phone number must not reveal anything about its owner, who has not contacted this
organization: the team sees the name **it** typed (``CRMContact.name``), never the account's, and the
lead opens no WhatsApp chat the person had elsewhere (``whatsapp.control.visible_sessions``).
"""
from __future__ import annotations

from django.db import transaction
from rest_framework import serializers

from apps.core.errors import ApiError

from .models import CRMContact, Lead, LeadActivity


class ManualLeadSerializer(serializers.Serializer):
    phone             = serializers.CharField(max_length=20, help_text='E.164, e.g. +923001234567')
    name              = serializers.CharField(max_length=100)
    intent            = serializers.ChoiceField(choices=Lead.Intent.choices, required=False, allow_null=True)
    budget_min        = serializers.IntegerField(min_value=0, max_value=9 * 10**18, required=False, allow_null=True)
    budget_max        = serializers.IntegerField(min_value=0, max_value=9 * 10**18, required=False, allow_null=True)
    location_interest = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    notes             = serializers.CharField(max_length=5000, required=False, allow_blank=True, default='')
    assigned_agent_id = serializers.IntegerField(required=False, allow_null=True,
                                                 help_text='Staff only; an agent\'s lead is their own')

    def validate_phone(self, value):
        import re
        v = re.sub(r'[\s()-]', '', value)
        if not re.fullmatch(r'\+\d{7,15}', v):
            raise serializers.ValidationError('Phone must be in E.164 format, e.g. +923001234567.')
        return v

    def validate(self, attrs):
        lo, hi = attrs.get('budget_min'), attrs.get('budget_max')
        if lo is not None and hi is not None and lo > hi:
            raise serializers.ValidationError({'budget_min': 'Minimum budget cannot exceed maximum budget.'})
        return attrs


def _agent(org, data, own):
    if own is not None:                                  # agents add leads for themselves only
        if data.get('assigned_agent_id') not in (None, own.pk):
            raise ApiError('You can only add leads for yourself.', 'lead.assign_forbidden', 403)
        return own
    if data.get('assigned_agent_id') is None:
        return None
    from .assignment import org_agents
    agent = org_agents(org).filter(pk=data['assigned_agent_id']).first()
    if agent is None:
        raise serializers.ValidationError({'assigned_agent_id': 'Agent not found or inactive.'})
    return agent


def create(actor, data: dict) -> Lead:
    from django.contrib.auth import get_user_model
    from apps.core.scope import AGENTS, STAFF, org_role
    from .scope import scope_leads
    from .services import assign_agent_to_lead
    org, role = org_role(actor)
    if org is None:
        raise ApiError('Choose the organization (X-Organization-ID).', 'lead.organization_required', 400)
    own = getattr(actor, 'agent_profile', None) if role in AGENTS else None
    if role not in STAFF and own is None:
        raise ApiError('Your role cannot add leads.', 'permission_denied', 403)
    agent = _agent(org, data, own)
    User = get_user_model()
    with transaction.atomic():
        person, _ = User.objects.get_or_create(phone=data['phone'], defaults={'is_active': True})
        User.objects.select_for_update().get(pk=person.pk)           # one lead at a time per person
        existing = (Lead.objects.filter(user=person, organization=org)
                    .exclude(routing_state=Lead.RoutingState.CLOSED).order_by('-created_at').first())
        if existing is not None:
            visible = scope_leads(actor, Lead.objects.all()).filter(pk=existing.pk).exists()
            return Duplicate(existing.pk if visible else None)
        lead = Lead.objects.create(
            user=person, organization=org, source=Lead.Source.MANUAL, score=10,
            intent=data.get('intent') or None, city_interest=data.get('location_interest', ''),
            budget_min=data.get('budget_min'), budget_max=data.get('budget_max'),
            budget_currency=_currency(org), notes=data.get('notes', ''),
            routing_state=Lead.RoutingState.ORG_QUEUE)
        contact, _ = CRMContact.objects.get_or_create(organization=org, user=person,
                                                      defaults={'source': CRMContact.Source.MANUAL})
        if not contact.name:
            contact.name = data['name']
            contact.save(update_fields=['name', 'updated_at'])
        LeadActivity.objects.create(lead=lead, actor=actor, action=LeadActivity.ActionType.CREATED,
                                    notes='Added by hand', meta={'source': 'manual'})
        if agent is not None:
            assign_agent_to_lead(lead, agent, actor=actor, notify=agent.user_id != actor.pk)
    return lead


class Duplicate:
    """The person already has an open lead here; ``lead_id`` only when the caller may open it."""

    def __init__(self, lead_id):
        self.lead_id = lead_id


def _currency(org) -> str:
    from apps.markets.services import default_currency
    market = getattr(org, 'market', None)
    return getattr(market, 'default_currency', None) or default_currency()


def person_name(lead, names: dict | None = None) -> str | None:
    """The lead's name: for a lead added by hand, what the organization typed (never the account's)."""
    if not lead.user_id:
        return None
    if lead.source != Lead.Source.MANUAL:
        return lead.user.name or None
    if names is not None:
        return names.get((lead.organization_id, lead.user_id))
    return (CRMContact.objects.filter(organization_id=lead.organization_id, user_id=lead.user_id)
            .values_list('name', flat=True).first()) or None


def name_q(q: str):
    """Leads by name: one added by hand matches the name the team typed, not the account's."""
    from django.db.models import F, Q
    typed = Lead.objects.filter(source=Lead.Source.MANUAL, user__crm_contacts__organization_id=F('organization_id'),
                                user__crm_contacts__name__istartswith=q)
    return Q(user__name__istartswith=q) & ~Q(source=Lead.Source.MANUAL) | Q(pk__in=typed.values('pk'))


def known_people(leads):
    """User ids of ``leads`` that came from the person themselves (not typed in by a team)."""
    return leads.filter(user__isnull=False).exclude(source=Lead.Source.MANUAL).values('user_id')
