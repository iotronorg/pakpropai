"""KI-053: the local seed command runs (twice, idempotently)."""
from io import StringIO

from django.core.management import call_command
from django.test import TestCase


class SeedDataTest(TestCase):
    def test_seed_runs_twice(self):
        call_command('seed_data', stdout=StringIO())
        call_command('seed_data', stdout=StringIO())
