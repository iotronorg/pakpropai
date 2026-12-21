"""
Which leads and visits a caller sees (FBG-002, ADR-020; owner decision 2026-12-02).

With ``X-Organization-ID`` (or for accounts the legacy rules gave nothing) the
membership role decides: STAFF → every lead of the organization; AGENTS → the
leads assigned to them in it; VIEWER → aggregates only. Without the header the
legacy account-type rules stay: ``developer`` → the active org, ``agent`` → assigned.
Platform admins: by platform role, every organization or nothing (KI-159).
"""
from __future__ import annotations

from django.db.models import Q

from apps.core.scope import (AGENTS, CHAT_ADMINS, LEAD_ADMINS, STAFF, VIEWER, is_admin_for, membership_context,
                             use_membership)


def scope_leads(user, qs, *, aggregates: bool = False):
    if user.role == 'admin':
        return qs if is_admin_for(user, LEAD_ADMINS) else qs.none()
    if use_membership(user):
        org, role, agent = membership_context(user)
        if org is None:
            return qs.none()
        if role in STAFF or (aggregates and role == VIEWER):
            return qs.filter(organization=org)
        if role in AGENTS and agent is not None:
            return qs.filter(organization=org, assigned_agent=agent)
        return qs.none()
    if user.role == 'agent':
        agent = getattr(user, 'agent_profile', None)
        return qs.filter(assigned_agent=agent) if agent is not None else qs.none()
    if user.role == 'developer':
        from apps.core.permissions import get_user_org
        org = get_user_org(user)
        return qs.filter(organization=org) if org is not None else qs.none()
    return qs.none()


def scoped_leads(user, *, aggregates: bool = False):
    """Visible leads with ``contact_withheld`` annotated (the list, contacts and the board read this)."""
    from django.db.models import BooleanField, Case, When
    from .models import Lead
    from .privacy import withheld_q
    qs = Lead.objects.select_related('user', 'assigned_agent', 'stage', 'organization').annotate(
        contact_withheld=Case(When(withheld_q(), then=True), default=False, output_field=BooleanField()))
    return scope_leads(user, qs, aggregates=aggregates)


def _org_visits(qs, org):
    # By the lead: an agent who moved does not take an organization's visits along (T-2060).
    return qs.filter(Q(lead__organization=org) | Q(lead__organization__isnull=True, agent__organization=org))


def scope_appointments(user, qs):
    if user.role == 'admin':
        return qs if is_admin_for(user, CHAT_ADMINS) else qs.none()
    if use_membership(user):
        org, role, agent = membership_context(user)
        if org is None:
            return qs.none()
        if role in STAFF:
            return _org_visits(qs, org)
        if role in AGENTS and agent is not None:
            return _org_visits(qs, org).filter(agent=agent)
        return qs.none()
    if user.role == 'agent':
        agent = getattr(user, 'agent_profile', None)
        return qs.filter(agent=agent) if agent is not None else qs.none()
    if user.role == 'developer':
        from apps.core.permissions import get_user_org
        org = get_user_org(user)
        return _org_visits(qs, org) if org is not None else qs.none()
    return qs.none()
