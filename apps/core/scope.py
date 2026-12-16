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
# QA-BE-027: 'developer' is no longer a legacy dashboard type. Its legacy rule made any developer account
# full staff of its organization when the request named none, so a former owner demoted to viewer (the old
# owner keeps a developer account, ADR-021) kept owner rights by leaving out X-Organization-ID. Developer
# accounts now always act with their membership's role (an owner's membership is 'owner': no change for them).
LEGACY_DASHBOARD = ('admin', 'agent')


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
    if user.role == 'developer':
        # QA-BE-027: the membership's own role. It used to be 'owner' for any developer account, so a former
        # owner demoted to viewer (the old owner keeps a developer account) kept owner rights without the header.
        org, role, _ = membership_context(user)
        return org, role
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
# KI-158: the platform side of the same views needs the matrix's platform role (§4.3), not any admin.
REPORT_ADMINS = ('ops_admin', 'billing_admin')                    # admin.reports
AI_COST_ADMINS = ('ops_admin', 'ai_admin', 'billing_admin')       # admin.ai.costs
# KI-159 (owner 2026-12-14): who on the platform side reads the organizations' operational data. Changes to it
# need ``admin.orgs.write``. For admin accounts only the platform role counts, never a membership.
LEAD_ADMINS = ('ops_admin', 'compliance_admin', 'billing_admin', 'support_admin')   # leads, tasks, offers, contacts
CHAT_ADMINS = ('ops_admin', 'support_admin')                      # WhatsApp chats, threads, calls, viewings
DEAL_ADMINS = ('ops_admin',)                                      # deals and deal payments
ORG_WRITE_ADMINS = ('ops_admin',)                                 # admin.orgs.write
REPORT_ROLES = ('owner', 'org_admin', 'team_manager', 'sales_manager', VIEWER)


def is_admin_for(user, roles) -> bool:
    """A platform admin whose role is ``super_admin`` or one of ``roles`` (KI-159)."""
    from .permissions import is_platform_role
    return is_platform_role(user, *roles)


def admin_may_call(request, read, write=ORG_WRITE_ADMINS) -> bool:
    """KI-159: everyone who is not a platform admin passes (the view's own rules decide); admins need ``read``
    for GET and ``write`` for anything else."""
    user = request.user
    if getattr(user, 'role', None) != 'admin':
        return True
    return is_admin_for(user, read if request.method in ('GET', 'HEAD', 'OPTIONS') else write)


def report_org(user):
    """Organization whose reports the caller reads (``None`` for non-readers; admins handled by callers)."""
    return org_for_roles(user, REPORT_ROLES)


try:
    from rest_framework.permissions import BasePermission

    from .permissions import is_platform_role

    class LeadDataAccess(BasePermission):
        """KI-159: platform admins read leads by role; changes need ``admin.orgs.write``."""
        def has_permission(self, request, view):
            return admin_may_call(request, LEAD_ADMINS)

    class ChatDataAccess(BasePermission):
        """KI-159: platform admins read chats, calls and viewings by role; changes need ``admin.orgs.write``."""
        def has_permission(self, request, view):
            return admin_may_call(request, CHAT_ADMINS)

    class IsOrgReportReader(BasePermission):
        """Platform report admin, or owner/org admin/team or sales manager/viewer of the active organization."""
        def has_permission(self, request, view):
            user = request.user
            if not (user and user.is_authenticated):
                return False
            return is_platform_role(user, *REPORT_ADMINS) if user.role == 'admin' else report_org(user) is not None

    class IsOrgAdminOrViewer(BasePermission):
        """Platform AI cost admin, or owner/org admin/viewer of the active organization (AI usage reads)."""
        def has_permission(self, request, view):
            user = request.user
            if not (user and user.is_authenticated):
                return False
            if user.role == 'admin':
                return is_platform_role(user, *AI_COST_ADMINS)
            return org_for_roles(user, ADMINS + (VIEWER,)) is not None
except ImportError:  # pragma: no cover
    pass
