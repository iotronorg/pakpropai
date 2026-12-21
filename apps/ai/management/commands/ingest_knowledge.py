"""
Load curated knowledge into the retrieval store (T-4040c, ADR-080).

  python manage.py ingest_knowledge --market-packs            # every market pack (apps/markets/*/knowledge.py)
  python manage.py ingest_knowledge --file faq.md --market PK --source org-faq --title "Agency FAQ" \
      --org <uuid> --language ur --effective-date 2026-11-01 --review-by 2027-05-01
  python manage.py ingest_knowledge --embed-pending           # fill vectors stored while the provider was down

Re-running is safe: unchanged passages are kept with their vectors.
"""
import datetime as dt
import importlib
import re
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.ai import knowledge_store as K

PACKS = {'PK': 'Pakistan', 'AE': 'UAE', 'GB': 'UK', 'US': 'US', 'CA': 'Canada'}
# Pack sections that instruct the assistant (language, listing intake) are prompt text, not facts to cite.
INSTRUCTION_SECTIONS = re.compile(r'(LANGUAGE & PERSONALITY|LISTING & SEARCH)\s*$')


def _date(value):
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        raise CommandError(f'bad date {value!r} (use YYYY-MM-DD)') from None


class Command(BaseCommand):
    help = 'Ingest market packs or a markdown/text file into the knowledge store'

    def add_arguments(self, parser):
        what = parser.add_mutually_exclusive_group(required=True)
        what.add_argument('--market-packs', action='store_true')
        what.add_argument('--file')
        what.add_argument('--embed-pending', action='store_true')
        parser.add_argument('--market')
        parser.add_argument('--source')
        parser.add_argument('--title')
        parser.add_argument('--org', help='Organization id (UUID; org-scoped knowledge)')
        parser.add_argument('--language', default='en')
        parser.add_argument('--source-version', type=int, default=1, help='Version of the source text')
        parser.add_argument('--effective-date')
        parser.add_argument('--review-by')

    def _report(self, label, stats):
        self.stdout.write(f'{label}: ' + ', '.join(f'{k}={v}' for k, v in stats.items()))
        if stats.get('pending_embedding'):
            self.stdout.write(self.style.WARNING(
                f'{label}: {stats["pending_embedding"]} passages have no vector yet (text search only); '
                'run --embed-pending once the embedding provider is reachable'))

    def handle(self, *args, **o):
        if o['embed_pending']:
            self._report('embed-pending', K.embed_pending())
            return
        review_by, effective = _date(o['review_by']), _date(o['effective_date'])
        if o['market_packs']:
            for cc, name in PACKS.items():
                try:
                    mod = importlib.import_module(f'apps.markets.{cc.lower()}.knowledge')
                except ImportError:
                    continue
                stats = K.ingest(source=f'market.{cc}.knowledge', title=f'RealTron {name} property guide',
                                 text=mod.MARKET_KNOWLEDGE, market=cc, language='en',
                                 version=getattr(mod, 'KNOWLEDGE_VERSION', 1),
                                 effective_date=effective or _date(getattr(mod, 'EFFECTIVE_DATE', '') or None),
                                 review_by=review_by or _date(getattr(mod, 'REVIEW_BY', '') or None),
                                 skip_sections=INSTRUCTION_SECTIONS)   # KI-137: the pack's own dates by default
                self._report(cc, stats)
            return
        path = Path(o['file'])
        if not path.is_file():
            raise CommandError(f'no such file: {path}')
        for name in ('market', 'source', 'title'):
            if not o[name]:
                raise CommandError(f'--{name} is required with --file')
        org = None
        if o['org']:
            from apps.organizations.models import Organization
            from django.core.exceptions import ValidationError
            try:
                org = Organization.objects.filter(pk=o['org']).first()
            except (ValidationError, ValueError):
                org = None
            if org is None:
                raise CommandError(f'no organization {o["org"]}')
        try:
            stats = K.ingest(source=o['source'], title=o['title'], text=path.read_text(encoding='utf-8'),
                             market=o['market'], organization=org, language=o['language'],
                             version=o['source_version'], effective_date=effective, review_by=review_by)
        except K.KnowledgeRefused as exc:
            raise CommandError(str(exc)) from None
        self._report(o['source'], stats)
