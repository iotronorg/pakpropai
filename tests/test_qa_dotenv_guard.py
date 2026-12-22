"""QA-BE-048: only the development and deployment settings read ``.env`` (it can hold real provider keys)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase


class DotenvGuardTest(SimpleTestCase):
    def reads(self, module: str) -> bool:
        """Whether settings loaded under this name call ``read_env`` (nothing of the file is read or shown)."""
        code = ('import environ, sys\n'
                'environ.Env.read_env = classmethod(lambda cls, *a, **k: print("READ"))\n'
                'import importlib; importlib.import_module(sys.argv[1])\n')
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'my_overlay.py').write_text('from config.settings.dev import *\n')
            env = {**os.environ, 'DJANGO_SETTINGS_MODULE': module, 'PYTHONPATH': f'{settings.BASE_DIR}:{d}',
                   'SECRET_KEY': 'x' * 40}
            out = subprocess.run([sys.executable, '-c', code, module], env=env, capture_output=True, text=True,
                                 cwd=d, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr[-500:])
        return 'READ' in out.stdout

    def test_throw_away_overlays_never_read_it(self):
        for module in ('my_overlay', 'config.settings.test', 'config.settings.e2e'):
            with self.subTest(module):
                self.assertFalse(self.reads(module))

    def test_development_reads_it(self):
        self.assertTrue(self.reads('config.settings.dev'))
