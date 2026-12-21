"""FBG-011 backfill: a personal organization for every approved freelance agent without one."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Create one-person organizations for active freelance agents with no active membership.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only count them.')

    def handle(self, *args, dry_run=False, **opts):
        from apps.agents.models import Agent
        from apps.organizations.personal import ensure_personal_org, needs_personal_org
        agents = Agent.objects.filter(is_active=True, organization__isnull=True, user__isnull=False,
                                      employment_type=Agent.EmploymentType.FREELANCE).select_related('user')
        made = 0
        for agent in agents.iterator():
            if dry_run:
                made += needs_personal_org(agent)
            elif ensure_personal_org(agent) is not None:
                made += 1
        self.stdout.write(f"{'Would create' if dry_run else 'Created'} {made} personal organization(s).")
