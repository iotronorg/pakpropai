import logging
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, permissions, status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.billing.ledger import UsageLedger
from apps.billing.permissions import WithinAgentSeatLimit
from apps.core.permissions import IsAdminOrDeveloper
from apps.organizations.models import Organization
from . import openapi as API
from .models import Agent
from .serializers import AgentSerializer, AgentSelfSerializer, AgentRegistrationSerializer

logger = logging.getLogger(__name__)


def _get_developer_org(user) -> Organization:
    """Return the organization this user administers (active org, ADR-020), or raise NotFound."""
    from apps.core.permissions import get_admin_org
    org = get_admin_org(user)
    if org is None:
        raise NotFound("No organization linked to this account.")
    return org


class AgentMeView(generics.RetrieveUpdateAPIView):
    """GET/PATCH /agents/me/ — agent's own profile."""
    serializer_class   = AgentSelfSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self):
        try:
            return self.request.user.agent_profile
        except Agent.DoesNotExist:
            raise NotFound("No agent profile linked to this account.")


_AGENT_READ_ROLES = ('ops_admin', 'compliance_admin', 'support_admin')     # matrix §5.2 People (FBG-108)


def _platform_gate(request, *roles):
    """FBG-108: a platform admin needs one of these sub-roles (super admin always; legacy no-role admins too)."""
    from apps.core.permissions import is_platform_role
    if request.user.role == 'admin' and not is_platform_role(request.user, *roles):
        raise PermissionDenied('Your platform role does not allow this.')


def _gate_by_method(request):
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        _platform_gate(request, *_AGENT_READ_ROLES)
    else:
        _platform_gate(request, 'ops_admin')


def _audit_agent(request, agent, action, detail):
    from apps.core.models import AuditLog
    AuditLog.log(actor=request.user, action=action, target=agent, detail=detail, request=request)


class AgentAdminSerializer(AgentSerializer):
    """Extends AgentSerializer to allow admins to write all status + identity fields."""
    class Meta(AgentSerializer.Meta):
        read_only_fields = (
            'id', 'total_leads', 'total_listings',
            'closed_deals', 'user_phone', 'user_email',
            'joined_at', 'updated_at',
        )


class AgentListView(generics.ListCreateAPIView):
    """
    GET  /agents/           — admin: all agents; developer: own org agents.
    GET  /agents/?status=pending — pending applications queue.
    POST /agents/           — admin: full approved create; developer: creates pending agent in own org.
    """
    serializer_class   = AgentAdminSerializer
    permission_classes = [IsAdminOrDeveloper, WithinAgentSeatLimit]

    @extend_schema(parameters=[OpenApiParameter('status', str, enum=Agent.RegistrationStatus.values,   # FBG-105
                                                description='Registration status')])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _gate_by_method(request)                                                       # FBG-108

    def get_queryset(self):
        role = self.request.user.role
        base = Agent.objects.select_related('user', 'organization')

        reg_status = self.request.query_params.get('status')

        if role == 'admin':
            qs = base.all()
            if reg_status:
                qs = qs.filter(registration_status=reg_status)
            return qs

        if role == 'developer':
            org = _get_developer_org(self.request.user)
            qs = base.filter(organization=org)
            if reg_status:
                qs = qs.filter(registration_status=reg_status)
            return qs

        return Agent.objects.none()

    def perform_create(self, serializer):
        if self.request.user.role == 'admin':
            from apps.users.models import User
            phone = serializer.validated_data.get('phone', '')
            name  = serializer.validated_data.get('name', '')
            with transaction.atomic():
                user, created = User.objects.get_or_create(
                    phone=phone,
                    defaults={'name': name, 'role': User.Role.AGENT},
                )
                if not created and user.role != User.Role.AGENT:
                    user.role = User.Role.AGENT
                    user.save(update_fields=['role'])
                serializer.save(
                    user=user,
                    registration_status=Agent.RegistrationStatus.APPROVED,
                    is_active=True,
                    is_verified=True,
                )
        else:
            # Developer creates an agent scoped to their own org, pending approval.
            org = _get_developer_org(self.request.user)
            serializer.save(
                organization=org,
                employment_type=Agent.EmploymentType.INTERNAL,
                registration_status=Agent.RegistrationStatus.PENDING,
                is_active=False,
                is_verified=False,
            )
            UsageLedger.increment_agents(str(org.id))


class AgentAdminDetailView(generics.RetrieveUpdateDestroyAPIView):
    """
    GET/PATCH/DELETE /agents/{id}/
    Admin: full access to any agent.
    Developer: GET/PATCH only for agents in their own org. DELETE is admin-only.
    """
    serializer_class   = AgentAdminSerializer
    permission_classes = [IsAdminOrDeveloper]
    queryset           = Agent.objects.select_related('user', 'organization').all()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        _gate_by_method(request)                                                       # FBG-108

    def perform_update(self, serializer):
        before = {f: getattr(serializer.instance, f) for f in serializer.validated_data}
        agent = serializer.save()
        changed = {f: (str(before[f]), str(getattr(agent, f))) for f in before if before[f] != getattr(agent, f)}
        if changed:
            from apps.core.models import AuditLog
            _audit_agent(self.request, agent, AuditLog.Action.UPDATE,
                         'Agent record changed: ' + ', '.join(sorted(changed)))

    def perform_destroy(self, instance):
        from apps.core.models import AuditLog
        _audit_agent(self.request, instance, AuditLog.Action.DELETE, f'Agent record deleted: {instance.name}')
        instance.delete()

    def get_object(self):
        role = self.request.user.role
        obj = super().get_object()
        if role == 'admin':
            return obj
        # Developer: verify the agent belongs to their org.
        org = _get_developer_org(self.request.user)
        if obj.organization_id != org.id:
            raise PermissionDenied("You can only access agents in your own organisation.")
        return obj

    def destroy(self, request, *args, **kwargs):
        if request.user.role != 'admin':
            return Response(
                {'detail': 'Only admins can delete agent records.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        return super().destroy(request, *args, **kwargs)


class AgentRegisterView(APIView):
    """POST /agents/register/ — public self-registration."""
    permission_classes = [permissions.AllowAny]

    @API.register
    def post(self, request):
        serializer = AgentRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            agent = serializer.save()
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        self._notify_approvers(agent)
        return Response(
            {
                'detail': 'Registration submitted. You will be notified once your application is reviewed.',
                'agent_id': agent.id,
                'otp_required': True,
                'phone': agent.user.phone,
            },
            status=status.HTTP_201_CREATED,
        )

    def _notify_approvers(self, agent: Agent):
        try:
            from apps.notifications.services import notify_user
            from apps.users.models import User

            owner = agent.organization.owner if agent.organization else None
            if owner:
                notify_user(
                    owner,
                    title='New Agent Application',
                    message=(
                        f"{agent.name} ({agent.phone}) has applied to join your team "
                        f"as a {agent.get_agent_type_display()}. "
                        f"Please review their application in your dashboard."
                    ),
                )

            admins = User.objects.filter(role=User.Role.ADMIN, is_active=True)
            org_label = (
                f"under {agent.organization.name}"
                if agent.organization
                else "as an independent agent"
            )
            for admin in admins:
                notify_user(
                    admin,
                    title='New Agent Application',
                    message=(
                        f"{agent.name} ({agent.phone}) has registered {org_label}. "
                        f"Review and approve in the Agents dashboard."
                    ),
                )
        except Exception as exc:
            logger.warning(f"Failed to notify approvers for agent {agent.id}: {exc}")


class AgentApproveView(APIView):
    """POST /agents/{id}/approve/ — admin always; developer only for their org's applicants."""
    permission_classes = [IsAdminOrDeveloper]

    @API.approve
    def post(self, request, pk):
        agent = self._get_approvable_agent(request, pk)

        if agent.registration_status == Agent.RegistrationStatus.APPROVED:
            return Response({'detail': 'Agent is already approved.'}, status=status.HTTP_400_BAD_REQUEST)

        if (
            request.user.role == 'developer'
            and agent.organization is not None
        ):
            org  = agent.organization
            plan = getattr(org, 'plan', 'trial')
            if not UsageLedger.within_limit(str(org.id), plan, 'agents'):
                from apps.billing.permissions import PlanLimitExceeded
                raise PlanLimitExceeded('Agent seat limit reached. Upgrade your plan.')

        agent.registration_status = Agent.RegistrationStatus.APPROVED
        agent.is_verified = True
        agent.is_active   = True
        agent.verified_at = timezone.now()
        agent.verified_by = request.user
        agent.rejection_reason = ''
        agent.save(update_fields=[
            'registration_status', 'is_verified', 'is_active',
            'verified_at', 'verified_by', 'rejection_reason', 'updated_at',
        ])

        if agent.organization:
            UsageLedger.increment_agents(str(agent.organization_id))
        from apps.core.models import AuditLog
        _audit_agent(request, agent, AuditLog.Action.APPROVE, 'Agent application approved')   # FBG-108

        if agent.user:
            agent.user.is_active = True
            agent.user.save(update_fields=['is_active'])
            self._notify_agent(agent, approved=True)

        from apps.organizations.personal import ensure_personal_org      # FBG-011
        personal = ensure_personal_org(agent, by=request.user)

        return Response({'detail': 'Agent approved successfully.',
                         'personal_organization_id': str(personal.pk) if personal else None})

    def _get_approvable_agent(self, request, pk):
        _platform_gate(request, 'ops_admin')                                           # FBG-108
        try:
            agent = Agent.objects.select_related('user', 'organization').get(pk=pk)
        except Agent.DoesNotExist:
            raise NotFound("Agent not found.")

        role = request.user.role
        if role == 'admin':
            return agent

        if role == 'developer':
            org = _get_developer_org(request.user)
            if agent.organization_id != org.id:
                raise PermissionDenied("You can only approve agents who applied to your organization.")
            return agent

        raise PermissionDenied("Admin or developer access required.")

    def _notify_agent(self, agent: Agent, approved: bool):
        try:
            from apps.notifications.services import notify_user
            if approved:
                notify_user(
                    agent.user,
                    title='Application Approved',
                    message=(
                        "Your agent registration has been approved! "
                        "You can now log in to the RealTron AI dashboard."
                    ),
                )
        except Exception as exc:
            logger.warning(f"Failed to notify agent {agent.id} on approval: {exc}")


class AgentRejectView(APIView):
    """POST /agents/{id}/reject/ — admin always; developer only for their org's applicants."""
    permission_classes = [IsAdminOrDeveloper]

    @API.reject
    def post(self, request, pk):
        reason = request.data.get('rejection_reason', '').strip()
        if not reason:
            return Response({'detail': 'rejection_reason is required.'}, status=status.HTTP_400_BAD_REQUEST)

        agent = self._get_rejectable_agent(request, pk)

        if agent.registration_status == Agent.RegistrationStatus.REJECTED:
            return Response({'detail': 'Agent application is already rejected.'}, status=status.HTTP_400_BAD_REQUEST)

        agent.registration_status = Agent.RegistrationStatus.REJECTED
        agent.rejection_reason    = reason
        agent.is_verified = False
        agent.is_active   = False
        agent.save(update_fields=[
            'registration_status', 'rejection_reason',
            'is_verified', 'is_active', 'updated_at',
        ])

        if agent.user:
            agent.user.is_active = False
            agent.user.save(update_fields=['is_active'])
            self._notify_agent(agent, reason)
        from apps.core.models import AuditLog
        _audit_agent(request, agent, AuditLog.Action.REJECT, f'Agent application rejected: {reason[:300]}')

        return Response({'detail': 'Agent application rejected.'})

    def _get_rejectable_agent(self, request, pk):
        _platform_gate(request, 'ops_admin')                                           # FBG-108
        try:
            agent = Agent.objects.select_related('user', 'organization').get(pk=pk)
        except Agent.DoesNotExist:
            raise NotFound("Agent not found.")

        role = request.user.role
        if role == 'admin':
            return agent

        if role == 'developer':
            org = _get_developer_org(request.user)
            if agent.organization_id != org.id:
                raise PermissionDenied("You can only reject agents who applied to your organization.")
            return agent

        raise PermissionDenied("Admin or developer access required.")

    def _notify_agent(self, agent: Agent, reason: str):
        try:
            from apps.notifications.services import notify_user
            notify_user(
                agent.user,
                title='Application Not Approved',
                message=(
                    f"Your agent registration was not approved. "
                    f"Reason: {reason}. "
                    f"Please contact support if you believe this is an error."
                ),
            )
        except Exception as exc:
            logger.warning(f"Failed to notify agent {agent.id} on rejection: {exc}")


class AgentAvailabilityView(APIView):
    """
    PATCH /agents/me/availability/  — agent sets own availability.
    PATCH /agents/{pk}/availability/ — admin sets any agent's availability.
    """
    permission_classes = [permissions.IsAuthenticated]

    @API.availability
    def patch(self, request, pk=None):
        new_status = request.data.get('availability_status', '').strip()
        if new_status not in Agent.AvailabilityStatus.values:
            return Response(
                {'detail': f"availability_status must be one of: {Agent.AvailabilityStatus.values}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if pk is None:
            # Agent updating their own status
            try:
                agent = request.user.agent_profile
            except Agent.DoesNotExist:
                raise NotFound("No agent profile linked to this account.")
        else:
            # Admin updating any agent
            if request.user.role != 'admin':
                raise PermissionDenied("Admin access required.")
            try:
                agent = Agent.objects.get(pk=pk)
            except Agent.DoesNotExist:
                raise NotFound("Agent not found.")

        agent.availability_status = new_status
        agent.save(update_fields=['availability_status', 'updated_at'])
        return Response({'availability_status': agent.availability_status})


class AgentStatsView(APIView):
    """GET /agents/{id}/stats/?period=weekly|monthly"""
    permission_classes = [permissions.IsAuthenticated]

    @API.stats
    def get(self, request, pk):
        from .stats import compute_agent_stats

        try:
            agent = Agent.objects.select_related('user', 'organization').get(pk=pk)
        except Agent.DoesNotExist:
            raise NotFound("Agent not found.")

        role = request.user.role

        if role == 'agent':
            try:
                own = request.user.agent_profile
            except Agent.DoesNotExist:
                raise NotFound("No agent profile linked to this account.")
            if own.id != agent.id:
                raise PermissionDenied("Agents can only view their own stats.")
        elif role == 'developer':
            org = _get_developer_org(request.user)
            if agent.organization_id != org.id:
                raise PermissionDenied("You can only view stats for agents in your organisation.")
        elif role != 'admin':
            raise PermissionDenied("Access denied.")

        period = request.query_params.get('period')
        if period not in ('weekly', 'monthly'):
            period = None

        return Response(compute_agent_stats(agent, period=period))


class AgentLeaderboardView(APIView):
    """GET /agents/leaderboard/ — ranked list by conversion rate."""
    permission_classes = [IsAdminOrDeveloper]

    @API.leaderboard
    def get(self, request):
        from .stats import compute_leaderboard

        role = request.user.role

        base = Agent.objects.filter(
            is_active=True,
            registration_status=Agent.RegistrationStatus.APPROVED,
        ).select_related('user')

        if role == 'developer':
            org = _get_developer_org(request.user)
            agents_qs = base.filter(organization=org)
        else:
            agents_qs = base.all()

        results = compute_leaderboard(agents_qs)
        return Response({'count': len(results), 'results': results})


class AgentAvailableListView(generics.ListAPIView):
    """GET /agents/available/?city=Lahore — active, available agents for a city."""
    serializer_class   = AgentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = Agent.objects.filter(
            is_active=True,
            registration_status=Agent.RegistrationStatus.APPROVED,
            availability_status=Agent.AvailabilityStatus.AVAILABLE,
        ).select_related('user')

        role = self.request.user.role
        if role == 'developer':
            from apps.core.permissions import get_admin_org
            org = get_admin_org(self.request.user)
            if org is None:
                return Agent.objects.none()
            qs = qs.filter(organization=org)
        elif role == 'agent':
            from apps.core.permissions import get_user_org
            org = get_user_org(self.request.user)   # None for freelancers: platform-wide
            if org:
                qs = qs.filter(organization=org)
        # admin: sees all available agents platform-wide

        city = self.request.query_params.get('city', '').strip()
        if city:
            qs = qs.filter(cities__icontains=city)
        return qs


class TeamView(APIView):
    """
    GET  /agents/team/  — developer sees their approved team members.
    POST /agents/team/  — developer adds an existing agent to their org.
    """
    permission_classes = [permissions.IsAuthenticated]

    @API.team
    def get(self, request):
        if request.user.role not in ('admin', 'developer'):
            raise PermissionDenied("Developer or admin access required.")
        org = _get_developer_org(request.user)
        members = Agent.objects.filter(
            organization=org,
            registration_status=Agent.RegistrationStatus.APPROVED,
        ).select_related('user')
        return Response(AgentSerializer(members, many=True).data)

    @API.team_add
    def post(self, request):
        if request.user.role not in ('admin', 'developer'):
            raise PermissionDenied("Developer or admin access required.")
        org = _get_developer_org(request.user)
        agent_id = request.data.get('agent_id')
        if not agent_id:
            return Response({'detail': 'agent_id is required.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            agent = Agent.objects.get(id=agent_id, organization__isnull=True)
        except Agent.DoesNotExist:
            return Response(
                {'detail': 'Agent not found or already affiliated with an organization.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        plan = getattr(org, 'plan', 'trial')
        if not UsageLedger.within_limit(str(org.id), plan, 'agents'):
            from apps.billing.permissions import PlanLimitExceeded
            raise PlanLimitExceeded('Agent seat limit reached. Upgrade your plan.')

        agent.organization    = org
        agent.employment_type = Agent.EmploymentType.INTERNAL
        agent.save(update_fields=['organization', 'employment_type', 'updated_at'])
        UsageLedger.increment_agents(str(org.id))
        return Response(AgentSerializer(agent).data, status=status.HTTP_200_OK)


class TeamMemberView(APIView):
    """DELETE /agents/team/<agent_id>/ — remove agent from org."""
    permission_classes = [permissions.IsAuthenticated]

    @API.team_remove
    def delete(self, request, agent_id):
        if request.user.role not in ('admin', 'developer'):
            raise PermissionDenied("Developer or admin access required.")
        org = _get_developer_org(request.user)

        try:
            agent = Agent.objects.get(id=agent_id, organization=org)
        except Agent.DoesNotExist:
            return Response({'detail': 'Agent not found in your team.'}, status=status.HTTP_404_NOT_FOUND)

        agent.organization    = None
        agent.employment_type = Agent.EmploymentType.FREELANCE
        agent.save(update_fields=['organization', 'employment_type', 'updated_at'])
        UsageLedger.decrement_agents(str(org.id))
        return Response(status=status.HTTP_204_NO_CONTENT)


class FreelanceProfileView(APIView):
    """
    POST /agents/freelance-profile/ — create or update the caller's FreelanceAgentProfile.
    Only agents with role='agent' may call this.
    """
    permission_classes = [permissions.IsAuthenticated]

    @API.freelance
    def post(self, request):
        if request.user.role != 'agent':
            raise PermissionDenied("Only agents can create a freelance profile.")

        from .models import FreelanceAgentProfile
        license_number = request.data.get('license_number', '').strip()

        profile, created = FreelanceAgentProfile.objects.get_or_create(
            user=request.user,
            defaults={
                'license_number': license_number,
                'verification_status': FreelanceAgentProfile.VerificationStatus.PENDING if license_number else FreelanceAgentProfile.VerificationStatus.UNVERIFIED,
            },
        )
        if not created and license_number:
            profile.license_number = license_number
            profile.verification_status = FreelanceAgentProfile.VerificationStatus.PENDING
            profile.save(update_fields=['license_number', 'verification_status'])

        return Response({
            'id': profile.id,
            'license_number': profile.license_number,
            'verification_status': profile.verification_status,
            'global_rating': str(profile.global_rating) if profile.global_rating else None,
            'created_at': profile.created_at.isoformat(),
        }, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class AgentCompaniesHouseVerifyView(APIView):
    """
    POST /agents/verify-companies-house/
    Developer-only: verify a UK Companies House registration number for the current agent.
    Only processes for GB orgs — silently skips for other countries.
    Body: {companies_house_number: str}
    """
    permission_classes = [permissions.IsAuthenticated]

    @API.companies_house
    def post(self, request):
        if request.user.role not in ('developer', 'admin'):
            return Response({'detail': 'Not authorized.'}, status=status.HTTP_403_FORBIDDEN)

        # FBG-108: ``agent_id`` checks that agent (platform ops/super admins: any agent; an
        # organization: its own agents). Without it, the caller's own agent profile, as before.
        target = None
        if agent_id := request.data.get('agent_id'):
            target = Agent.objects.select_related('organization').filter(pk=agent_id).first()
            if target is None:
                raise NotFound('Agent not found.')
            if request.user.role == 'admin':
                _platform_gate(request, 'ops_admin')
            else:
                own = _get_developer_org(request.user)
                if target.organization_id != getattr(own, 'id', None):
                    raise PermissionDenied('You can only check agents in your own organisation.')

        # Resolve org country
        org_country = ''
        try:
            from apps.core.permissions import get_user_org
            org = target.organization if target is not None else get_user_org(request.user)
            org_country = (getattr(org, 'country', '') or '').upper()
        except Exception:
            pass

        if org_country != 'GB':
            return Response(
                {'detail': 'Companies House verification is only available for GB organisations.',
                 'skipped': True},
                status=status.HTTP_200_OK,
            )

        number = (request.data.get('companies_house_number') or '').strip().upper()
        if not number:
            return Response(
                {'detail': 'companies_house_number is required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from .services import CompaniesHouseVerifier
        result = CompaniesHouseVerifier.verify(number)

        if result['status'] == 'error':
            return Response(
                {'detail': 'Companies House lookup failed. Try again later.'},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # Try to find the agent profile and update it
        agent = target
        if agent is None:
            try:
                agent = request.user.agent_profile
            except Exception:
                pass

        if agent and result['is_active']:
            agent.companies_house_number = number
            agent.is_verified = True
            agent.save(update_fields=['companies_house_number', 'is_verified'])

        return Response({
            'companies_house_number': number,
            'company_name':           result['company_name'],
            'is_active':              result['is_active'],
            'verified':               result['is_active'],
            'detail': (
                f"Verified: {result['company_name']} is an active UK company."
                if result['is_active']
                else f"Not verified: company status is '{result['status']}'."
            ),
        })
