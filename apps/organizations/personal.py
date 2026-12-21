"""
Personal workspaces for independent agents (FBG-011, owner decision 2026-12-02).

An approved freelance agent with no active membership gets a one-person organization
(``org_type=individual``, plan ``trial``, the agent as ``owner``), so leads, pipeline,
tasks, calendar and offers have an organization to live in. Created on approval and by
``manage.py create_personal_orgs`` for existing agents. Idempotent; never touches agents
who already belong to an organization. The agent's own ``Agent.organization`` stays empty
(they remain freelance and can still join agencies).
"""
from __future__ import annotations

import logging

from django.db import transaction

logger = logging.getLogger(__name__)


def needs_personal_org(agent) -> bool:
    from .models import OrganizationMembership
    if agent is None or not agent.user_id or agent.organization_id:
        return False
    if agent.employment_type != agent.EmploymentType.FREELANCE or not agent.is_active:
        return False
    return not OrganizationMembership.objects.filter(user_id=agent.user_id, is_active=True).exists()


@transaction.atomic
def ensure_personal_org(agent, *, by=None):
    """Return the agent's new personal organization, or ``None`` when they need none."""
    from .models import Organization, OrganizationMembership
    if not needs_personal_org(agent):
        return None
    org = Organization.objects.create(name=(agent.name or 'My workspace')[:200],
                                      org_type=Organization.OrgType.INDIVIDUAL,
                                      phone=agent.phone or '', email=getattr(agent, 'email', '') or '')
    OrganizationMembership.objects.create(user_id=agent.user_id, organization=org,
                                          role=OrganizationMembership.Role.OWNER,
                                          employment_type=OrganizationMembership.EmploymentType.FREELANCE)
    from apps.core.audit import safe_record
    safe_record('organization.personal_created', category='organization', actor=by, organization=org,
                target=org, meta={'agent_id': str(agent.pk)})
    logger.info('organizations.personal_created org=%s agent=%s', org.pk, agent.pk)
    return org
