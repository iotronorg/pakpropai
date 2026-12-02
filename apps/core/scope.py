"""
Membership-first scoping for views that still decided access by ``User.role``
(FBG-002, FBG-009, FBG-049; owner decision 2026-12-02).

Rule: when the request names an organization (``X-Organization-ID``, ADR-020),
the caller's **membership role in that organization** decides. Without the
header the legacy account-type rules apply as before, so older clients
(legacy dashboards, mobile) keep working; accounts that the legacy rules gave
nothing (e.g. a ``client`` account that is a team manager) fall back to their
primary membership.
"""
from __future__ import annotations

STAFF = ('owner', 'org_admin', 'team_manager', 'sales_manager', 'crm_operator')
MANAGERS = ('owner', 'org_admin', 'team_manager')
ADMINS = ('owner', 'org_admin')
AGENTS = ('agent', 'freelance_agent')
VIEWER = 'viewer'
ALL_ROLES = STAFF + AGENTS + (VIEWER,)
LEGACY_DASHBOARD = ('admin', 'agent', 'developer')


def selector_given() -> bool:
    """True when the request carries ``X-Organization-ID`` (valid or not)."""
    from apps.core.context import get_requested_org_id
    return bool(get_requested_org_id())


def membership_context(user):
    """``(organization, role, agent)`` of the caller's active membership (agent only for AGENTS)."""
    from apps.core.permissions import get_active_membership
    m = get_active_membership(user)
    if m is None:
        return None, None, None
    agent = getattr(user, 'agent_profile', None) if m.role in AGENTS else None
    return m.organization, m.role, agent


def use_membership(user) -> bool:
    """Membership rules apply: the header is present, or the legacy account type gives no dashboard."""
    return selector_given() or getattr(user, 'role', None) not in LEGACY_DASHBOARD


def is_dashboard_user(user) -> bool:
    """Legacy dashboard account, or any active membership role (FBG-002)."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if use_membership(user):
        if user.role == 'admin':
            return True
        _, role, _ = membership_context(user)
        return role in ALL_ROLES
    return True


def org_role(user):
    """``(organization, role)`` the caller acts with: membership when it applies, else the legacy mapping."""
    if use_membership(user):
        org, role, _ = membership_context(user)
        return org, role
    from apps.core.permissions import get_user_org
    if user.role == 'developer':
        return get_user_org(user), 'owner'
    if user.role == 'agent':
        org, role, _ = membership_context(user)
        return org, role or 'agent'
    return None, None


def is_staff_member(user) -> bool:
    """Platform admin, or a STAFF role in the organization the caller acts for."""
    if getattr(user, 'role', None) == 'admin':
        return True
    _, role = org_role(user)
    return role in STAFF


def org_for_roles(user, roles):
    """The active organization when the caller's membership role there is in ``roles``, else ``None``."""
    org, role, _ = membership_context(user)
    return org if role in roles else None


# FBG-009: organization reports and dashboards (role matrix reports.view_org; owner decision v1.1).
REPORT_ROLES = ('owner', 'org_admin', 'team_manager', 'sales_manager', VIEWER)


def report_org(user):
    """Organization whose reports the caller reads (``None`` for non-readers; admins handled by callers)."""
    return org_for_roles(user, REPORT_ROLES)


try:
    from rest_framework.permissions import BasePermission

    class IsOrgReportReader(BasePermission):
        """Platform admin, or owner/org admin/team or sales manager/viewer of the active organization."""
        def has_permission(self, request, view):
            user = request.user
            return bool(user and user.is_authenticated and (user.role == 'admin' or report_org(user) is not None))

    class IsOrgAdminOrViewer(BasePermission):
        """Platform admin, or owner/org admin/viewer of the active organization (AI usage reads)."""
        def has_permission(self, request, view):
            user = request.user
            return bool(user and user.is_authenticated
                        and (user.role == 'admin' or org_for_roles(user, ADMINS + (VIEWER,)) is not None))
except ImportError:  # pragma: no cover
    pass
