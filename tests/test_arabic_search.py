"""
T-5011 (M5 UAE track): Arabic-script folding on both sides of listing search.
"""
import importlib

from django.db import connection
from django.test import SimpleTestCase, TestCase

from apps.core import arabic
from apps.properties.models import Property
from apps.properties.text_search import apply_text_search, build_prefix_tsquery
from tests.factories import make_org, make_property

MIG = importlib.import_module('apps.properties.migrations.0053_arabic_search_fold')
SAMPLES = ['مَرْسَى دُبَيّ', 'دبـــي', 'الإمارات', '٣ غرف', '۴ بیڈ', 'Gulberg Phase 5', 'شقة في دبى', '']


class FoldTest(SimpleTestCase):
    def test_python_fold(self):
        self.assertEqual(arabic.fold('مَرْسَى دُبَيّ'), 'مرسي دبي')
        self.assertEqual(arabic.fold('دبـــي'), 'دبي')
        self.assertEqual(arabic.fold('الإمارات'), arabic.fold('الامارات'))
        self.assertEqual(arabic.fold('٣ غرف'), '3 غرف')
        self.assertEqual(arabic.fold('Gulberg Phase 5'), 'Gulberg Phase 5')
        self.assertEqual(arabic.fold(None), '')

    def test_voweled_query_is_one_token_per_word(self):
        self.assertEqual(build_prefix_tsquery('مَرْسَى دُبَيّ'), 'مرسي:* & دبي:*')

    def test_migration_uses_the_current_function(self):
        self.assertEqual(MIG.FUNCTION.strip(), arabic.SQL_FUNCTION.strip())


class SqlFoldTest(TestCase):
    def test_sql_matches_python(self):
        with connection.cursor() as cur:
            for text in SAMPLES:
                cur.execute('SELECT realtron_fold_arabic(%s)', [text])
                self.assertEqual(cur.fetchone()[0], arabic.fold(text), text)


class ArabicSearchTest(TestCase):
    def setUp(self):
        self.org = make_org(operational_mode='production')

    def test_spelling_variants_find_the_listing(self):
        p = make_property(org=self.org, title='شقة فاخرة في مَرْسَى دُبَيّ', description='إطلالة على البحر')
        qs = Property.objects.all()
        for q in ['مرسى دبي', 'مرسي دبى', 'مَرْسَى', 'اطلاله', 'إطلالة', 'شقه فاخره']:
            self.assertEqual(list(apply_text_search(qs, q).values_list('pk', flat=True)), [p.pk], q)

    def test_latin_search_is_unchanged(self):
        p = make_property(org=self.org, title='Corner villa in Gulberg', description='Near park')
        self.assertEqual(list(apply_text_search(Property.objects.all(), 'gulb villa').values_list('pk', flat=True)),
                         [p.pk])

    def test_backfill_refolds_only_arabic_rows(self):
        a = make_property(org=self.org, title='شقة في دبى')
        b = make_property(org=self.org, title='Plain villa')
        with connection.cursor() as cur:
            cur.execute('SET session_replication_role = replica')
            try:
                cur.execute("UPDATE properties SET search_tsv = to_tsvector('simple', 'stale')")
            finally:
                cur.execute('SET session_replication_role = DEFAULT')
        MIG.backfill(None, connection.schema_editor())
        self.assertEqual(apply_text_search(Property.objects.all(), 'شقه دبي').count(), 1)
        stale = set(Property.objects.filter(search_tsv='stale').values_list('pk', flat=True))
        self.assertEqual(stale, {b.pk})
        self.assertNotIn(a.pk, stale)


class FoldedPatternSpellingTest(SimpleTestCase):
    """Patterns matched against folded text must be written in folded spelling (T-5013)."""

    def test_no_letter_that_folding_removes(self):
        import re

        import apps.ai.untrusted as U
        import apps.properties.criteria as C
        for name, rx in (('criteria._SUBJECTIVE_AR', C._SUBJECTIVE_AR), ('criteria._PROXIMITY_AR', C._PROXIMITY_AR),
                         ('untrusted._DIRECTED_AR', U._DIRECTED_AR)):
            bad = sorted(set(re.findall(f'[{arabic.FOLD_FROM}{arabic.STRIP}]', rx.pattern)))
            self.assertEqual(bad, [], name)
