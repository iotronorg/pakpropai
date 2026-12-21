"""
KI-127 (owner decision 2026-12-12: Cloudinary): ``ops/upload_cloudinary.sh`` copies an encrypted backup
file to Cloudinary as a private raw file in signed pieces, checks the size Cloudinary reports, adds a
monthly copy on the 1st, never puts the API secret on a command line, and can fetch a copy back.
``curl`` is a fake that records its arguments and the bytes it was sent; no request leaves the machine.
"""
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path
from unittest import skipUnless

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parent.parent
OPS = ROOT / 'scripts' / 'ops'
BASH = shutil.which('bash')
SECRET = 'S3cr3tValue'

# Records one line per call (its arguments) and appends what it read on stdin to $BODY.
# Answers like Cloudinary: the total size once the last piece arrives.
FAKE_CURL = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$LOG"
range=""; out=""; prev=""
for a in "$@"; do
  case "$prev" in -H) case "$a" in "Content-Range: "*) range=${a#Content-Range: bytes } ;; esac ;; -o) out=$a ;; esac
  prev=$a
done
if [ -n "$out" ]; then [ -z "$FAIL" ] || exit 22; printf 'ENC-DOWNLOADED' > "$out"; exit 0; fi
cat >> "$BODY"
[ -z "$FAIL" ] || exit 7
if [ -n "$REFUSE" ]; then echo '{"error":{"message":"File size too large"}}'; exit 0; fi
total=${range#*/}; end=${range%/*}; end=${end#*-}
if [ $((end + 1)) -lt "$total" ]; then echo '{"done":false}'; exit 0; fi
echo "{\"public_id\":\"x\",\"bytes\":${REPORT_SIZE:-$total},\"type\":\"authenticated\"}"
"""


@skipUnless(BASH, 'bash is needed for the ops scripts')
class UploadCloudinaryTest(SimpleTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        deploy = self.tmp / 'srv'
        (deploy / 'ops').mkdir(parents=True)
        (deploy / '.env').write_text('X=1\n')
        for name in ('common.sh', 'upload_cloudinary.sh'):
            shutil.copy(OPS / name, deploy / 'ops' / name)
        self.script = deploy / 'ops' / 'upload_cloudinary.sh'
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        (self.bin / 'curl').write_text(FAKE_CURL)
        (self.bin / 'curl').chmod(0o755)
        self.creds = self.tmp / 'cloudinary.credentials'
        self.creds.write_text(f'CLOUDINARY_URL=cloudinary://123456:{SECRET}@demo-cloud\n')
        self.creds.chmod(0o600)
        self.file = self.tmp / 'backups' / 'realtron-20261130T021500Z.dump.gpg'
        self.file.parent.mkdir()
        self.file.write_bytes(b'ENC:' + bytes(range(256)) * 40)      # 10 244 bytes
        self.log = self.tmp / 'curl.log'
        self.body = self.tmp / 'body.bin'

    def run_script(self, *args, **env):
        full = {'PATH': f'{self.bin}:/usr/bin:/bin', 'LOG': str(self.log), 'BODY': str(self.body),
                'HOST_LABEL': 'prod-1', 'COMPOSE_ARGS': '-f x.yml',
                'BACKUP_CLOUDINARY_CREDENTIALS_FILE': str(self.creds), 'BACKUP_CLOUDINARY_TODAY': '15', **env}
        r = subprocess.run([BASH, str(self.script), *(args or (str(self.file),))], env=full,
                           capture_output=True, text=True, timeout=60)
        return r, (self.log.read_text().splitlines() if self.log.exists() else [])

    def test_uploads_a_private_raw_file_and_checks_the_size(self):
        r, calls = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(calls), 1)
        call = calls[0]
        self.assertIn('https://api.cloudinary.com/v1_1/demo-cloud/raw/upload', call)
        self.assertIn('public_id=realtron-backups/daily/prod-1/realtron-20261130T021500Z.dump.gpg', call)
        self.assertIn('type=authenticated', call)
        self.assertIn('Content-Range: bytes 0-10243/10244', call)
        self.assertEqual(self.body.read_bytes(), self.file.read_bytes())
        self.assertIn('verified', r.stdout)

    def test_the_signature_is_correct_and_the_secret_never_on_a_command_line(self):
        r, calls = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        call = calls[0]
        self.assertNotIn(SECRET, call)
        self.assertNotIn(SECRET, r.stdout + r.stderr)
        ts = call.split('timestamp=')[1].split()[0]
        public_id = 'realtron-backups/daily/prod-1/realtron-20261130T021500Z.dump.gpg'
        expected = hashlib.sha1(
            f'overwrite=false&public_id={public_id}&timestamp={ts}&type=authenticated{SECRET}'.encode()
        ).hexdigest()
        self.assertIn(f'signature={expected}', call)

    def test_a_large_file_goes_in_pieces_with_one_upload_id(self):
        self.file.write_bytes(b'z' * (12 * 1024 * 1024 + 5))
        r, calls = self.run_script(BACKUP_CLOUDINARY_CHUNK_MB='5')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(calls), 3)
        total = 12 * 1024 * 1024 + 5
        mb5 = 5 * 1024 * 1024
        self.assertIn(f'Content-Range: bytes 0-{mb5 - 1}/{total}', calls[0])
        self.assertIn(f'Content-Range: bytes {2 * mb5}-{total - 1}/{total}', calls[2])
        ids = {c.split('X-Unique-Upload-Id: ')[1].split()[0] for c in calls}
        self.assertEqual(len(ids), 1)
        self.assertEqual(self.body.read_bytes(), self.file.read_bytes())

    def test_monthly_copy_on_the_first(self):
        r, calls = self.run_script(BACKUP_CLOUDINARY_TODAY='01')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([c.split('public_id=')[1].split('/')[1] for c in calls], ['daily', 'monthly'])

    def test_prefix_and_folder_can_be_set(self):
        r, calls = self.run_script(BACKUP_CLOUDINARY_FOLDER='rt', BACKUP_CLOUDINARY_PREFIX='staging')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('public_id=rt/daily/staging/', calls[0])

    def test_failures_are_reported(self):
        for env, words in (({'FAIL': '1'}, 'failed'),
                           ({'REFUSE': '1'}, 'Cloudinary refused realtron-20261130T021500Z.dump.gpg: File size too large'),
                           ({'REPORT_SIZE': '7'}, 'has 7 bytes on Cloudinary, the file has 10244')):
            with self.subTest(env=env):
                r, _ = self.run_script(**env)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(words, r.stderr)
                self.assertNotIn(SECRET, r.stderr)

    def test_settings_are_checked(self):
        self.creds.chmod(0o644)
        r, calls = self.run_script()
        self.assertIn('mode 600 or 400', r.stderr)
        self.assertEqual(calls, [])
        self.creds.chmod(0o600)
        self.creds.write_text('CLOUDINARY_URL=https://wrong\n')
        r, _ = self.run_script()
        self.assertIn('must hold CLOUDINARY_URL=cloudinary://', r.stderr)
        self.creds.write_text(f'CLOUDINARY_URL=cloudinary://123456:{SECRET}@demo-cloud\n')
        r, _ = self.run_script(BACKUP_CLOUDINARY_CHUNK_MB='2')
        self.assertIn('≥ 5', r.stderr)
        r, _ = self.run_script(BACKUP_CLOUDINARY_CREDENTIALS_FILE='')
        self.assertIn('is not set', r.stderr)
        r, _ = self.run_script(str(self.tmp / 'missing.gpg'))
        self.assertIn('no such file', r.stderr)

    def test_download_fetches_a_copy_with_a_signed_request(self):
        out = self.tmp / 'restored.dump.gpg'
        pid = 'realtron-backups/daily/prod-1/realtron-20261130T021500Z.dump.gpg'
        r, calls = self.run_script('--download', pid, str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(out.read_bytes(), b'ENC-DOWNLOADED')
        call = calls[0]
        self.assertIn('https://api.cloudinary.com/v1_1/demo-cloud/raw/download', call)
        self.assertNotIn(SECRET, call)
        ts = call.split('timestamp=')[1].split()[0]
        expected = hashlib.sha1(f'public_id={pid}&timestamp={ts}&type=authenticated{SECRET}'.encode()).hexdigest()
        self.assertIn(f'signature={expected}', call)
