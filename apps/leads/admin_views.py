import logging
import re
import uuid

from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.core.errors import ApiError
from django.core.exceptions import ValidationError as DjangoValidationError
from apps.core.throttles import BulkOperationThrottle

from . import openapi as API
from .merge import move_everything
from .models import Lead

logger = logging.getLogger(__name__)


def _normalize_phone(phone: str) -> str:
    digits = re.sub(r'\D', '', phone)
    if digits.startswith('923') and len(digits) == 12:
        return '0' + digits[2:]
    if digits.startswith('92') and len(digits) == 11:
        return '0' + digits[2:]
    return digits


# FBG-161: an organization's owners, org admins, team managers and CRM operators find and merge its
# duplicates (role matrix leads.merge); platform admins keep the cross-organization tools (FBG-134).
MERGE_ROLES = ('owner', 'org_admin', 'team_manager', 'crm_operator')


def _merge_org(user):
    from apps.core.scope import org_for_roles
    return org_for_roles(user, MERGE_ROLES)


def _platform_or_org(platform_cls):
    class _Perm(platform_cls):
        def has_permission(self, request, view):
            user = request.user
            if not (user and user.is_authenticated):
                return False
            if user.role == 'admin':
                return super().has_permission(request, view)
            return _merge_org(user) is not None
    _Perm.__name__ = f'{platform_cls.__name__}OrOrgMerge'
    return _Perm


class DuplicateLeadView(APIView):
    """
    GET /leads/duplicates/
    Admin-only: find lead pairs whose phone numbers normalize to the same value.
    These may represent the same real person entered via different flows.

    FBG-134: platform admins who may read organizations (``admin.orgs.read``); each lead carries its
    ``organization_id`` so a merge can be limited to one organization.
    FBG-161: an organization's merge roles (``MERGE_ROLES``) see only the active organization's leads,
    leaving out leads whose contact is withheld (consent withdrawn).
    """
    from apps.core.permissions import PlatformOrgsRead
    permission_classes = [_platform_or_org(PlatformOrgsRead)]

    @API.duplicates
    def get(self, request):

        from django.db.models import Count

        from .privacy import contactable
        base = Lead.objects.all()
        if request.user.role != 'admin':
            base = contactable(base.filter(organization=_merge_org(request.user)))
        dup_phones = (
            base
            .values('user__phone')
            .annotate(cnt=Count('id'))
            .filter(cnt__gt=1)
            .values_list('user__phone', flat=True)
        )

        dup_leads = (
            base
            .filter(user__phone__in=dup_phones)
            .select_related('user')
            .only('id', 'user__phone', 'status', 'intent', 'created_at', 'organization_id')
            .order_by('user__phone', 'created_at')
        )

        groups: dict = {}
        for lead in dup_leads:
            norm = _normalize_phone(lead.user.phone)
            groups.setdefault(norm, []).append({
                'id':         str(lead.id),
                'phone':      lead.user.phone,
                'status':     lead.status,
                'intent':     lead.intent,
                'created_at': lead.created_at.isoformat(),
                'organization_id': str(lead.organization_id) if lead.organization_id else None,
            })

        results = [
            {'normalized_phone': norm, 'leads': entries}
            for norm, entries in groups.items()
            if len(entries) > 1
        ]
        return Response({'count': len(results), 'results': results})


class MergeLeadsView(APIView):
    """
    POST /leads/merge/
    Merge a duplicate lead into a primary lead.
    Moves everything on the secondary to the primary (``merge.MOVED``), then deletes the secondary.
    Body: { "primary_id": "<uuid>", "secondary_id": "<uuid>" }

    FBG-134: super and ops admins only (``admin.orgs.write``); both leads must belong to the same
    organization (or both to none) — otherwise 409 ``lead.merge_other_org``, so one organization's
    conversation never moves into another's lead. The merge and its audit event (``lead.merged``)
    are one transaction: no audit, no merge.
    FBG-161: an organization's merge roles merge two leads of the active organization; any other lead
    answers 404 as if it did not exist.
    FBG-162: tasks, offers, team notes, kept listings and the rest move too; the audit event counts them.
    """
    from apps.core.permissions import PlatformOrgsWrite
    permission_classes = [_platform_or_org(PlatformOrgsWrite)]

    @API.merge
    def post(self, request):
        from django.db import transaction
        from apps.core import audit

        data = request.data if isinstance(request.data, dict) else {}
        primary_id   = data.get('primary_id')
        secondary_id = data.get('secondary_id')

        if not primary_id or not secondary_id:
            return Response({'detail': 'primary_id and secondary_id are required.'}, status=400)
        if str(primary_id) == str(secondary_id):
            return Response({'detail': 'primary_id and secondary_id must differ.'}, status=400)

        leads = Lead.objects.select_related('user')
        if request.user.role != 'admin':
            leads = leads.filter(organization=_merge_org(request.user))
        with transaction.atomic():
            # Locked (in one order) so that nothing is added to the secondary, and no opposite merge
            # runs, between the move and the delete.
            try:
                found = {str(lead.pk): lead for lead in leads.filter(pk__in=[primary_id, secondary_id])
                         .order_by('pk').select_for_update(of=('self',))}
                primary, secondary = found[str(uuid.UUID(str(primary_id)))], found[str(uuid.UUID(str(secondary_id)))]
            except (KeyError, ValueError, TypeError, DjangoValidationError):
                return Response({'detail': 'One or both leads not found.'}, status=404)
            if primary.pk == secondary.pk:              # the same id written two ways
                return Response({'detail': 'primary_id and secondary_id must differ.'}, status=400)

            if primary.organization_id != secondary.organization_id:
                raise ApiError('These leads belong to different organizations and cannot be merged.',
                               'lead.merge_other_org', 409)

            moved = move_everything(primary, secondary, request.user)

            if secondary.notes:
                merged_notes = f"{primary.notes}\n\n[Merged from lead {secondary.pk}]:\n{secondary.notes}".strip()
                primary.notes = merged_notes

            if (secondary.score or 0) > (primary.score or 0):
                primary.score = secondary.score

            if not primary.assigned_agent and secondary.assigned_agent:
                primary.assigned_agent = secondary.assigned_agent

            primary.save(update_fields=['notes', 'score', 'assigned_agent'])

            secondary_pk = str(secondary.pk)
            secondary_phone = secondary.user.phone
            secondary.delete()
            audit.record('lead.merged', category='admin', actor=request.user,
                         organization=primary.organization_id, target=primary,
                         meta={'secondary_id': secondary_pk, **moved})

        return Response({
            'detail': f'Lead {secondary_phone} merged into {primary.user.phone}.',
            'primary_id': str(primary.id),
            'messages_transferred': moved['messages'],
            'transferred': moved,
        })


class BulkAssignLeadsView(APIView):
    """
    POST /leads/bulk-assign/
    Body: {"lead_ids": ["uuid1", ...], "agent_id": 123}
    Assigns up to 200 leads to one agent. Admin + developer only.

    T-3040: a developer's agent must be one of the organization's agents (its own
    or an active freelance collaborator); each lead gets its routing state and an
    activity row, and the agent one notification for the batch.
    """
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [BulkOperationThrottle]
    MAX_LEADS = 200

    @API.bulk_assign
    def post(self, request):
        from apps.core.scope import ORG_WRITE_ADMINS, admin_may_call, is_staff_member, org_role
        # FBG-002: STAFF memberships assign; KI-159: platform admins by role
        if not (is_staff_member(request.user) and admin_may_call(request, ORG_WRITE_ADMINS)):
            raise ApiError('Organization staff access required.', 'leads.admin_required', 403)

        data = request.data if isinstance(request.data, dict) else {}
        lead_ids = data.get('lead_ids', [])
        agent_id = data.get('agent_id')

        if not lead_ids or not agent_id or not isinstance(lead_ids, list):
            raise ApiError('lead_ids (list) and agent_id are required.', 'leads.bulk_assign_invalid', 400)
        if len(lead_ids) > self.MAX_LEADS:
            raise ApiError(f'At most {self.MAX_LEADS} leads at a time.', 'leads.bulk_assign_too_many', 400)
        import uuid as _uuid
        try:
            lead_ids = [_uuid.UUID(str(i)) for i in lead_ids]
        except ValueError:
            raise ApiError('lead_ids must be lead ids.', 'leads.bulk_assign_invalid', 400)

        from apps.agents.models import Agent
        from .assignment import org_agents

        org = None
        if request.user.role != 'admin':
            org, _ = org_role(request.user)
            if org is None:
                raise ApiError('Organization not found.', 'leads.organization_not_found', 403)
        agents = org_agents(org) if org is not None else Agent.objects.filter(is_active=True)
        agent = agents.filter(pk=agent_id).first() if str(agent_id).isdigit() else None
        if agent is None:
            raise ApiError('Agent not found or inactive.', 'leads.agent_not_found', 404)

        qs = Lead.objects.filter(id__in=lead_ids)
        if org is not None:
            from django.db.models import Q as Qfilter
            qs = qs.filter(
                Qfilter(organization=org) |
                Qfilter(organization__isnull=True, assigned_agent__isnull=True)
            )
        else:
            from .assignment import agent_org_ids
            # An organization's lead goes only to an agent who works for it.
            from django.db.models import Q as Qfilter
            qs = qs.filter(Qfilter(organization__isnull=True) | Qfilter(organization_id__in=agent_org_ids(agent)))

        from django.db import transaction
        from .services import assign_agent_to_lead
        count = 0
        with transaction.atomic():
            for lead in qs.select_related('assigned_agent').select_for_update(of=('self',)):
                if lead.assigned_agent_id == agent.pk:
                    continue
                assign_agent_to_lead(lead, agent, actor=request.user, notify=False)
                count += 1
        if count and agent.user_id:
            try:
                from apps.notifications.services import notify_user
                notify_user(agent.user, title='New Leads Assigned',
                            message=f'You have been assigned {count} new lead(s). Check your dashboard for details.',
                            organization=agent.organization)
            except Exception:
                logger.warning('bulk-assign notification failed for agent %s', agent.pk)
        return Response({'assigned': count, 'agent_id': agent_id})
