"""
Arabic-script folding for search and place matching (T-5011, M5 UAE track).

People type Arabic without diacritics and with keyboard variants of the same letter:
"دبى" for "دبي", "الامارات" for "الإمارات", "مرسى" with or without harakat, Arabic-Indic
digits for prices. Search must treat these as one spelling, on both sides: the query
(``fold`` in Python) and the stored listing document (``realtron_fold_arabic`` in SQL,
built from the same tables below so the two cannot drift).

* Removed: harakat and Quranic marks U+064B–U+065F, superscript alef U+0670, tatweel U+0640.
  Python's ``\\w`` does not match these marks, so without this a voweled word split into letters.
* Folded: alef forms أ إ آ ٱ → ا; ى ی ئ → ي; ک → ك; ة → ه; ؤ → و;
  Arabic-Indic and Persian digits → 0-9.

Latin text is unchanged. Urdu text is folded the same way on both sides, so it still matches
itself; the folding is only a matching key, never shown.
"""
from __future__ import annotations

import re

FOLD_FROM = 'أإآٱىیئکةؤ' + '٠١٢٣٤٥٦٧٨٩' + '۰۱۲۳۴۵۶۷۸۹'
FOLD_TO = 'ااااييي' + 'كهو' + '0123456789' + '0123456789'
STRIP = 'ً-ٰٟـ'

assert len(FOLD_FROM) == len(FOLD_TO)  # nosec B101 - import-time table check

_TABLE = str.maketrans(FOLD_FROM, FOLD_TO)
_STRIP_RE = re.compile(f'[{STRIP}]')
_ARABIC_SCRIPT = re.compile('[؀-ۿ]')


def has_arabic_script(text: str | None) -> bool:
    return bool(_ARABIC_SCRIPT.search(text or ''))


def fold(text: str | None) -> str:
    text = text or ''
    if not _ARABIC_SCRIPT.search(text):
        return text
    return _STRIP_RE.sub('', text.translate(_TABLE))


def _sql_escape_class() -> str:
    """The strip set as a Postgres ARE bracket expression (``\\uXXXX`` escapes)."""
    out = []
    for part in re.findall(r'\\u[0-9A-Fa-f]{4}(?:-\\u[0-9A-Fa-f]{4})?', STRIP.encode('unicode_escape').decode()):
        out.append(part)
    return '[' + ''.join(out) + ']'


# IMMUTABLE so it may be used in triggers and index expressions; PARALLEL SAFE for plans.
SQL_FUNCTION = f"""
CREATE OR REPLACE FUNCTION realtron_fold_arabic(t text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT regexp_replace(translate(t, '{FOLD_FROM}', '{FOLD_TO}'), E'{_sql_escape_class().replace(chr(92), chr(92) * 2)}', '', 'g')
$$;
"""
