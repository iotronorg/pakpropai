"""
Agent applications (FBG-175, KI-FE-085): one approval and one rejection path for the platform console
(``agents/{id}/approve|reject/``) and an organization's Team page (``organizations/me/applications/``).

An application is an ``Agent`` with ``registration_status = pending`` (self-registration naming the
organization, or an agent a legacy developer account created). Registration already gives the applicant
a membership through the Agent→membership sync, while the account stays locked (``is_active=False``)
until approval; so:

- approving makes sure the membership is active (it may have been closed by an earlier rejection);
- rejecting closes it, so a refused applicant never shows as a member;
- ``unapproved_q`` lets the member list leave out applicants whose membership predates this fix.

``registration_status`` alone doesn't say who is an applicant: the model's default is ``pending``, and the
seed commands and older data leave working agents (active accounts) at it. An applicant is a pending agent
whose account is still locked (or who has none); a rejected one is locked too.
"""
from __future__ import annotations

import logging

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Agent

logger = logging.getLogger(__name__)

PENDING = Agent.RegistrationStatus.PENDING
REJECTED = Agent.RegistrationStatus.REJECTED


def applicants_of(organization):
    """Agents waiting for this organization's decision: pending, and no unlocked account."""
    return Agent.objects.filter(organization=organization, registration_status=PENDING).filter(
        Q(user__isnull=True) | Q(user__is_active=False))


def unapproved_q(organization) -> Q:
    """Memberships (of ``organization``) of its applicants still waiting, or rejected."""
    profile = 'user__agent_profile__'
    return Q(**{f'{profile}organization': organization}) & (
        Q(**{f'{profile}registration_status': REJECTED})
        | Q(**{f'{profile}registration_status': PENDING, 'user__is_active': False}))


def _audit(request, agent, action, detail):
    from apps.core.models import AuditLog
    AuditLog.log(actor=request.user, action=action, target=agent, detail=detail, request=request)


def _membership_role(agent):
    freelance = agent.employment_type == Agent.EmploymentType.FREELANCE
    return ('freelance_agent', 'freelance') if freelance else ('agent', 'internal')


@transaction.atomic
def approve(agent: Agent, *, request, check_seats: bool):
    """
    Approve ``agent``: account unlocked, membership active, seat counted, audited, agent told.
    ``check_seats``: refuse with 402 when the organization has no free agent seat.
    Returns the agent's personal organization (FBG-011) or ``None``.
    """
    from apps.billing.ledger import UsageLedger
    from apps.core.models import AuditLog

    org = agent.organization
    if check_seats and org is not None:
        from apps.organizations.membership import lock_seats
        lock_seats(org)                                    # QA-BE-053
        if not UsageLedger.within_limit(str(org.id), getattr(org, 'plan', 'trial'), 'agents'):
            from apps.billing.permissions import PlanLimitExceeded
            raise PlanLimitExceeded('Agent seat limit reached. Upgrade your plan.')

    agent.registration_status = Agent.RegistrationStatus.APPROVED
    agent.is_verified = True
    agent.is_active = True
    agent.verified_at = timezone.now()
    agent.verified_by = request.user
    agent.rejection_reason = ''
    agent.save(update_fields=[
        'registration_status', 'is_verified', 'is_active',
        'verified_at', 'verified_by', 'rejection_reason', 'updated_at',
    ])

    if org is not None:
        UsageLedger.increment_agents(str(agent.organization_id))
        if agent.user_id:
            from apps.organizations.membership import ensure_membership
            role, employment = _membership_role(agent)
            ensure_membership(agent.user_id, org.pk, role=role, employment_type=employment)
    _audit(request, agent, AuditLog.Action.APPROVE, 'Agent application approved')            # FBG-108

    if agent.user:
        agent.user.is_active = True
        agent.user.save(update_fields=['is_active'])
        _notify(agent.user, 'Application Approved',
                'Your agent registration has been approved! You can now log in to the RealTron AI dashboard.')

    from apps.organizations.personal import ensure_personal_org                                 # FBG-011
    return ensure_personal_org(agent, by=request.user)


def reject(agent: Agent, *, request, reason: str) -> None:
    """Reject ``agent``: account locked, membership in its organization closed, audited, agent told."""
    from apps.core.models import AuditLog

    agent.registration_status = Agent.RegistrationStatus.REJECTED
    agent.rejection_reason = reason
    agent.is_verified = False
    agent.is_active = False
    agent.save(update_fields=[
        'registration_status', 'rejection_reason',
        'is_verified', 'is_active', 'updated_at',
    ])

    if agent.organization_id and agent.user_id:
        from apps.organizations.membership import deactivate_membership
        deactivate_membership(agent.user_id, agent.organization_id)

    if agent.user:
        agent.user.is_active = False
        agent.user.save(update_fields=['is_active'])
        _notify(agent.user, 'Application Not Approved',
                f'Your agent registration was not approved. Reason: {reason}. '
                'Please contact support if you believe this is an error.')
    _audit(request, agent, AuditLog.Action.REJECT, f'Agent application rejected: {reason[:300]}')


def _notify(user, title, message):
    try:
        from apps.notifications.services import notify_user
        notify_user(user, title=title, message=message)
    except Exception as exc:
        logger.warning('Failed to notify user %s about their agent application: %s', user.pk, exc)
