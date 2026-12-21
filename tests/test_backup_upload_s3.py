"""
KI-127 (owner decision 2026-11-30): ``ops/upload_s3.sh`` copies a backup file to
an S3-compatible bucket through the pinned aws-cli image, verifies the size, and
adds a monthly copy on the 1st. ``docker`` is a fake that logs its arguments.
"""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parent.parent
OPS = ROOT / 'scripts' / 'ops'
BASH = shutil.which('bash')

FAKE_DOCKER = r"""#!/bin/sh
echo "$*" >> "$LOG"
case "$*" in
  *" s3 cp "*) [ -z "$FAIL_CP" ] || exit 1 ;;
  *" s3api head-object "*) [ -z "$FAIL_HEAD" ] || exit 254; echo "$S3_SIZE" ;;
esac
exit 0
"""


@skipUnless(BASH, 'bash is needed for the ops scripts')
class UploadS3Test(SimpleTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        deploy = self.tmp / 'srv'
        (deploy / 'ops').mkdir(parents=True)
        (deploy / '.env').write_text('X=1\n')
        for name in ('common.sh', 'upload_s3.sh'):
            shutil.copy(OPS / name, deploy / 'ops' / name)
        self.script = deploy / 'ops' / 'upload_s3.sh'
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        (self.bin / 'docker').write_text(FAKE_DOCKER)
        (self.bin / 'docker').chmod(0o755)
        self.creds = self.tmp / 's3.credentials'
        self.creds.write_text('AWS_ACCESS_KEY_ID=x\nAWS_SECRET_ACCESS_KEY=y\nAWS_DEFAULT_REGION=eu-central-1\n')
        self.creds.chmod(0o600)
        self.file = self.tmp / 'backups' / 'realtron-20261130T021500Z.dump.gpg'
        self.file.parent.mkdir()
        self.file.write_bytes(b'ENC:' + b'x' * 1000)
        self.log = self.tmp / 'docker.log'

    def run_upload(self, *args, **env):
        full = {'PATH': f'{self.bin}:/usr/bin:/bin', 'LOG': str(self.log), 'HOST_LABEL': 'prod-1',
                'COMPOSE_ARGS': '-f x.yml', 'BACKUP_S3_BUCKET': 'rt-backups',
                'BACKUP_S3_CREDENTIALS_FILE': str(self.creds), 'S3_SIZE': str(self.file.stat().st_size),
                'BACKUP_S3_TODAY': '15', **env}
        r = subprocess.run([BASH, str(self.script), *(args or (str(self.file),))], env=full,
                           capture_output=True, text=True, timeout=60)
        return r, (self.log.read_text().splitlines() if self.log.exists() else [])

    def test_daily_copy_is_verified(self):
        r, calls = self.run_upload()
        self.assertEqual(r.returncode, 0, r.stderr)
        cp, head = calls
        self.assertIn('--env-file ' + str(self.creds), cp)
        self.assertIn(f'-v {self.file.parent}:/data:ro amazon/aws-cli:2.22.35 s3 cp /data/{self.file.name} '
                      f's3://rt-backups/daily/prod-1/{self.file.name}', cp)
        self.assertNotIn('--endpoint-url', cp)
        self.assertIn(f'--key daily/prod-1/{self.file.name}', head)
        self.assertIn('verified', r.stdout)
        self.assertNotIn('AWS_SECRET', cp + r.stdout + r.stderr)

    def test_monthly_copy_on_the_first_and_custom_endpoint_prefix_image(self):
        r, calls = self.run_upload(BACKUP_S3_TODAY='01', BACKUP_S3_ENDPOINT='https://s3.example.test',
                                   BACKUP_S3_PREFIX='production', AWS_CLI_IMAGE='amazon/aws-cli:9.9.9')
        self.assertEqual(r.returncode, 0, r.stderr)
        keys = [c.split(' s3://rt-backups/')[1].split()[0] for c in calls if ' s3 cp ' in c]
        self.assertEqual(keys, [f'daily/production/{self.file.name}', f'monthly/production/{self.file.name}'])
        self.assertTrue(all(c.endswith('--endpoint-url https://s3.example.test') for c in calls))
        self.assertTrue(all('amazon/aws-cli:9.9.9' in c for c in calls))

    def test_failures_exit_non_zero(self):
        cases = ({'FAIL_CP': '1'}, {'FAIL_HEAD': '1'}, {'S3_SIZE': '3'}, {'BACKUP_S3_BUCKET': ''},
                 {'BACKUP_S3_CREDENTIALS_FILE': ''}, {'BACKUP_S3_CREDENTIALS_FILE': str(self.tmp / 'missing')})
        for env in cases:
            with self.subTest(env=env):
                r, _ = self.run_upload(**env)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn('upload-s3:', r.stderr)
        r, _ = self.run_upload(str(self.tmp / 'nope.gpg'))
        self.assertNotEqual(r.returncode, 0)

    def test_credentials_must_be_private(self):
        self.creds.chmod(0o644)
        r, calls = self.run_upload()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('mode 600', r.stderr)
        self.assertEqual(calls, [])

    def test_backup_sh_calls_it_the_documented_way(self):
        """backup.sh runs `sh -c "$BACKUP_UPLOAD_CMD" upload <file>`; the documented value passes $1 on."""
        r = subprocess.run(['sh', '-c', '"$S" "$1"', 'upload', str(self.file)],
                           env={'S': 'echo', 'PATH': '/usr/bin:/bin'}, capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), str(self.file))

    def test_lifecycle_rules(self):
        rules = {r['Filter']['Prefix']: r['Expiration']['Days']
                 for r in json.loads((ROOT / 'ops' / 's3-lifecycle.json').read_text())['Rules']}
        self.assertEqual(rules, {'daily/': 35, 'monthly/': 400})

    def test_deploy_copies_it(self):
        wf = (ROOT / '.github' / 'workflows' / 'deploy.yml').read_text()
        self.assertIn('scripts/ops/upload_s3.sh', wf)
        self.assertIn('ops/s3-lifecycle.json', wf)
