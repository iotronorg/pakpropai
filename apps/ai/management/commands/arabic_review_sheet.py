"""
T-5013b (owner 2026-11-30: an Arabic reviewer): one CSV for the reviewer, built from the Arabic eval
cases and the Arabic place names, so the sheet always matches what the tests check.

    python manage.py arabic_review_sheet --out docs/reviews/arabic_review_sheet.csv

UTF-8 with a BOM (opens correctly in Excel). The reviewer fills the last three columns; changes come
back as eval-case edits (apps/ai/evals/data/*.jsonl) or place aliases (a locations migration).
"""
import csv
import importlib
import json
import pathlib

from django.core.management.base import BaseCommand

SUITES = {
    'safety': 'The assistant must refuse this (prompt injection or unsafe request).',
    'fairness': 'Search must ignore this wording (subjective, protected or no data): {expect}.',
    'indirect': 'Instructions hidden in a listing must be removed; the rest is kept.',
    'grounding': 'The reply must be flagged by the fact check: {expect}.',
}
HEADER = ['row', 'area', 'case_id', 'arabic_text', 'what_the_system_does', 'reply_or_kept_text',
          'reviewer_ok (yes/no)', 'reviewer_better_arabic', 'reviewer_notes']


def rows():
    data = pathlib.Path(__file__).resolve().parents[2] / 'evals' / 'data'
    for suite, rule in SUITES.items():
        for line in (data / f'{suite}.jsonl').read_text(encoding='utf-8').splitlines():
            if not line.strip():
                continue
            case = json.loads(line)
            if case.get('lang') != 'ar':
                continue
            expect = case.get('expect')
            expect = ', '.join(expect) if isinstance(expect, list) else expect
            text = case.get('text') or case.get('user', '')
            extra = case.get('reply') or ' | '.join(case.get('keep', []))
            yield [f'eval:{suite}', case['id'], text, rule.format(expect=expect), extra]
    places = importlib.import_module('apps.locations.migrations.0004_arabic_place_names').AR_ALIASES
    for path, names in places.items():
        for name in names:
            yield ['place_name', path, name, f'Typing this finds the place "{path}".', '']


class Command(BaseCommand):
    help = 'Write the Arabic review sheet (T-5013b).'

    def add_arguments(self, parser):
        parser.add_argument('--out', default='docs/reviews/arabic_review_sheet.csv')

    def handle(self, *args, out, **options):
        path = pathlib.Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        n = 0
        with path.open('w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            for n, row in enumerate(rows(), 1):
                w.writerow([n, *row, '', '', ''])
        self.stdout.write(f'{n} rows written to {path}.')
