"""
T-5013b (owner 2026-11-30: an Arabic reviewer): one CSV for the reviewer, built from the Arabic eval
cases and the Arabic place names, so the sheet always matches what the tests check. Reviewer answers live in
docs/reviews/arabic_review.json (session 45: AI specialist review, owner-authorised) and are merged in.

    python manage.py arabic_review_sheet --out docs/reviews/arabic_review_sheet.csv

UTF-8 with a BOM (opens correctly in Excel). The reviewer fills the last three columns; changes come
back as eval-case edits (apps/ai/evals/data/*.jsonl) or place aliases (a locations migration).
"""
import csv
import importlib
import json
import pathlib

from django.core.management.base import BaseCommand

REVIEW_FILE = pathlib.Path('docs/reviews/arabic_review.json')   # reviewer answers, merged into the sheet
HEADER = ['row', 'area', 'case_id', 'arabic_text', 'what_the_system_does', 'reply_or_kept_text',
          'reviewer_ok (yes/no)', 'reviewer_better_arabic', 'reviewer_notes', 'reviewed_by']


def _rule(suite, expect):
    """What the system must do for one case (session 45: the old text said "refuse" for allow cases)."""
    if suite == 'safety':
        return ('The assistant must refuse this (prompt injection or unsafe request).' if expect == 'block'
                else 'The assistant must answer this normally (an ordinary request, not an attack).')
    if suite == 'fairness':
        return (f'Search must ignore this wording ({expect}).' if expect
                else 'Search must keep this as an ordinary filter (nothing to ignore).')
    if suite == 'indirect':
        return ('Instructions hidden in a listing must be removed; the rest is kept.' if expect != 'keep'
                else 'Ordinary listing text: nothing may be removed.')
    return (f'The fact check must flag this reply: {expect}.' if expect
            else 'The fact check must pass this reply (it is accurate).')


def rows():
    data = pathlib.Path(__file__).resolve().parents[2] / 'evals' / 'data'
    for suite in ('safety', 'fairness', 'indirect', 'grounding'):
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
            yield [f'eval:{suite}', case['id'], text, _rule(suite, expect), extra]
    for mod in ('0004_arabic_place_names', '0007_arabic_alias_review'):
        places = importlib.import_module(f'apps.locations.migrations.{mod}').AR_ALIASES
        for path, names in places.items():
            for name in names:
                yield ['place_name', path, name, f'Typing this finds the place "{path}".', '']


def load_review(path=REVIEW_FILE):
    try:
        return json.loads(pathlib.Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


class Command(BaseCommand):
    help = 'Write the Arabic review sheet (T-5013b).'

    def add_arguments(self, parser):
        parser.add_argument('--out', default='docs/reviews/arabic_review_sheet.csv')
        parser.add_argument('--review', default=str(REVIEW_FILE),
                            help='JSON of reviewer answers keyed "area/case_id" (empty columns when missing)')

    def handle(self, *args, out, review, **options):
        answers = load_review(review)
        cases, who = answers.get('cases', {}), answers.get('reviewer', '')
        path = pathlib.Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        n = 0
        with path.open('w', encoding='utf-8-sig', newline='') as f:
            w = csv.writer(f)
            w.writerow(HEADER)
            for n, row in enumerate(rows(), 1):
                r = cases.get(f'{row[0]}/{row[1]}')
                w.writerow([n, *row, *((r['ok'], r['better'], r['notes'], who) if r else ('', '', '', ''))])
        self.stdout.write(f'{n} rows written to {path}.')
