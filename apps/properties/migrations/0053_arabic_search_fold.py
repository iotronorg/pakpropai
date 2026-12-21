"""
Arabic-script folding in the stored search document (T-5011, M5 UAE track, ADR-084).

1. ``realtron_fold_arabic(text)``: strips harakat/tatweel, folds alef/yaa/kaf/ta-marbuta/hamza-carrier
   variants and Arabic-Indic/Persian digits. Frozen copy of ``apps.core.arabic.SQL_FUNCTION``
   (tests/test_arabic_search.py fails if they drift). Latin text is unchanged.
2. The 0035 trigger now folds the document before ``to_tsvector``. The query side folds in
   ``text_search.build_prefix_tsquery``.
3. Backfill: only rows whose text contains Arabic script, in keyset batches (non-atomic; short
   row locks). Rows without Arabic script already hold the right document.

Rolling-safe: old pods send unfolded queries; until they are replaced, an Arabic query typed
with hamza or harakat may miss. Reverse restores the 0035 trigger and drops the function.
"""
from django.db import migrations

FUNCTION = r"""
CREATE OR REPLACE FUNCTION realtron_fold_arabic(t text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT regexp_replace(translate(t, 'أإآٱىیئکةؤ٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', 'اااايييكهو01234567890123456789'), E'[\\u064b-\\u065f\\u0670\\u0640]', '', 'g')
$$;
"""

TRIGGER = """
CREATE OR REPLACE FUNCTION properties_search_tsv_refresh() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.search_tsv := to_tsvector('simple'::regconfig, realtron_fold_arabic(
        COALESCE(NEW.title, '') || ' ' || COALESCE(NEW.city, '') || ' ' ||
        COALESCE(NEW.location, '') || ' ' || COALESCE(NEW.description, '') || ' ' ||
        COALESCE(NEW.ref_no, '')));
    RETURN NEW;
END
$$;
"""

REVERSE = """
CREATE OR REPLACE FUNCTION properties_search_tsv_refresh() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    NEW.search_tsv := to_tsvector('simple'::regconfig,
        COALESCE(NEW.title, '') || ' ' || COALESCE(NEW.city, '') || ' ' ||
        COALESCE(NEW.location, '') || ' ' || COALESCE(NEW.description, '') || ' ' ||
        COALESCE(NEW.ref_no, ''));
    RETURN NEW;
END
$$;
DROP FUNCTION IF EXISTS realtron_fold_arabic(text);
"""

ARABIC_ROW = ("(COALESCE(title, '') || COALESCE(city, '') || COALESCE(location, '') || "
              r"COALESCE(description, '')) ~ '[\u0600-\u06FF]'")
BATCH = 2000


def backfill(apps, schema_editor):
    """Recompute the document of rows with Arabic-script text (touching search_tsv fires the trigger)."""
    last = None
    with schema_editor.connection.cursor() as cur:
        while True:
            cur.execute(f"SELECT id FROM properties WHERE {ARABIC_ROW}"  # nosec B608 - only module constants are interpolated; the id is a parameter
                        + (" AND id > %s" if last else "") + f" ORDER BY id LIMIT {BATCH}",
                        [last] if last else [])
            ids = [r[0] for r in cur.fetchall()]
            if not ids:
                return
            cur.execute('UPDATE properties SET search_tsv = NULL WHERE id = ANY(%s)', [ids])
            last = ids[-1]


class Migration(migrations.Migration):
    atomic = False

    dependencies = [
        ('properties', '0052_newest_index'),
    ]

    operations = [
        migrations.RunSQL(FUNCTION + TRIGGER, REVERSE),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
