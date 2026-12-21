"""FBG-159: Django's ``parse_date``/``parse_datetime`` answer None for a malformed value but raise ValueError
for a well-formed one the calendar lacks (``2026-02-31``). These answer None for both, so callers give one 400."""
from django.utils import dateparse


def parse_date(value):
    try:
        return dateparse.parse_date(value)
    except (ValueError, TypeError):
        return None


def parse_datetime(value):
    try:
        return dateparse.parse_datetime(value)
    except (ValueError, TypeError):
        return None
