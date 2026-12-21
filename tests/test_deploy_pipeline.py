"""MVP criterion 13: staging deploys automatically, production by approval, same image (ADR-053)."""
import ast
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import yaml
from django.test import SimpleTestCase, TestCase, override_settings

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / '.github' / 'workflows'
SCRIPT = ROOT / 'scripts' / 'deploy' / 'remote_deploy.sh'
TAG = '0123456789ab'


def workflow(name):
    return yaml.safe_load((WORKFLOWS / name).read_text())


class PipelineShapeTest(SimpleTestCase):
    def setUp(self):
        self.ci = workflow('ci.yml')
        self.jobs = self.ci['jobs']

    def test_production_needs_staging_gate_and_build(self):
        prod = self.jobs['deploy-production']
        self.assertEqual(set(prod['needs']), {'build', 'deploy-staging', 'production-gate'})
        self.assertEqual(prod['with']['environment'], 'production')
        self.assertEqual(self.jobs['deploy-staging']['with']['environment'], 'staging')
        # Both deploy the image built once for this commit.
        for job in ('deploy-staging', 'deploy-production'):
            self.assertEqual(self.jobs[job]['with']['image_tag'], '${{ needs.build.outputs.image_tag }}')
            self.assertEqual(self.jobs[job]['uses'], './.github/workflows/deploy.yml')

    def test_build_runs_after_checks_on_main_only(self):
        build = self.jobs['build']
        self.assertEqual(set(build['needs']), {'test', 'security'})
        self.assertIn("refs/heads/main", build['if'])
        self.assertIn("github.event_name == 'push'", build['if'])

    def test_main_is_never_cancelled(self):
        self.assertIn("github.ref != 'refs/heads/main'", str(self.ci['concurrency']['cancel-in-progress']))
        deploy = workflow('deploy.yml')['jobs']['deploy']
        self.assertIs(deploy['concurrency']['cancel-in-progress'], False)
        self.assertEqual(deploy['environment']['name'], '${{ inputs.environment }}')

    def test_gate_checks_required_reviewers(self):
        steps = ' '.join(s.get('run', '') for s in self.jobs['production-gate']['steps'])
        self.assertIn('required_reviewers', steps)
        self.assertIn('exit 1', steps)

    def test_ci_checks(self):
        text = (WORKFLOWS / 'ci.yml').read_text()
        for check in ('makemigrations --check', 'run_ai_evals', 'pip-audit', 'bandit', 'trufflehog', 'pytest',
                      'promtool'):
            self.assertIn(check, text)
        self.assertNotIn('|| true', text)                    # no step that passes whatever happens
        for uses in re.findall(r'uses: (\S+)', text):
            self.assertNotRegex(uses, r'@(main|master)$', uses)
        self.assertNotIn('ecs', text.lower())                # owner decision: Docker over SSH

    def test_ssh_host_keys_are_checked(self):
        text = (WORKFLOWS / 'deploy.yml').read_text()
        self.assertNotIn('StrictHostKeyChecking=no', text)
        self.assertEqual(text.count('ssh -i') + text.count('scp -i'),
                         text.count('StrictHostKeyChecking=yes'))
        self.assertIn('--password-stdin', text)


# ── The script that runs on the server, with a fake docker ───────────────────

FAKE_DOCKER = r"""#!/bin/sh
echo "IMAGE_TAG=$IMAGE_TAG $*" >> "$LOG"
case "$*" in
  "image inspect realtron-db:current") [ -z "$NO_DB_IMAGE" ] || exit 1 ;;
  "pull "*) [ -z "$FAIL_DB_PULL" ] || exit 1 ;;
  *ingest_knowledge*) [ -z "$FAIL_INGEST" ] || exit 1 ;;
  *check_release*) [ -z "$FAIL_RELEASE_CHECK" ] || exit 1 ;;
  *" run --rm --no-deps migrate"*) [ -z "$FAIL_MIGRATE" ] || exit 1 ;;
  *" exec -T web "*)
    if [ "$FAKE_VERSION" = "$IMAGE_TAG" ]; then echo "$IMAGE_TAG ok"; exit 0; fi
    echo "$FAKE_VERSION ok"; exit 1 ;;
esac
exit 0
"""


class RemoteDeployScriptTest(SimpleTestCase):
    def run_script(self, previous=None, **env):
        tmp = Path(tempfile.mkdtemp())
        (tmp / 'docker').mkdir()
        (tmp / 'docker' / 'docker-compose.prod.yml').write_text('services: {}\n')
        (tmp / '.env').write_text('X=1\n')
        (tmp / 'remote_deploy.sh').write_text(SCRIPT.read_text())
        if previous:
            (tmp / '.deployed_tag').write_text(previous + '\n')
        bin_dir = tmp / 'bin'
        bin_dir.mkdir()
        fake = bin_dir / 'docker'
        fake.write_text(FAKE_DOCKER)
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        log = tmp / 'docker.log'
        full_env = {'PATH': f'{bin_dir}:/usr/bin:/bin', 'LOG': str(log), 'IMAGE_TAG': TAG,
                    'WEB_IMAGE': 'ghcr.io/acme/app/web', 'WORKER_IMAGE': 'ghcr.io/acme/app/worker',
                    'FAKE_VERSION': TAG, 'HEALTH_TIMEOUT_S': '2', 'HEALTH_INTERVAL_S': '0', **env}
        r = subprocess.run(['sh', str(tmp / 'remote_deploy.sh')], env=full_env, capture_output=True, text=True,
                           timeout=60)
        # One entry per docker call (the health probe's inline Python spans several lines).
        calls = [c for c in log.read_text().splitlines() if c.startswith('IMAGE_TAG=')] if log.exists() else []
        tag = (tmp / '.deployed_tag').read_text().strip() if (tmp / '.deployed_tag').exists() else None
        return r, calls, tag

    def test_healthy_deploy_records_the_tag(self):
        r, calls, tag = self.run_script(previous='aaaaaaaaaaaa')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(tag, TAG)
        order = [next(i for i, c in enumerate(calls) if p in c)
                 for p in (' pull ', ' up -d --no-build --wait db redis', 'run --rm --no-deps migrate',
                           'check_release', ' up -d --no-build web ws worker')]
        self.assertEqual(order, sorted(order))
        bad = [c for c in calls if not c.startswith(f'IMAGE_TAG={TAG} compose -p realtron --env-file .env -f ')
               and not c.endswith(' image inspect realtron-db:current')]
        self.assertEqual(bad, [])

    def test_knowledge_refresh_runs_before_the_switch_and_only_warns(self):
        """T-4040c: market packs are re-ingested each deploy; a failure never blocks the release."""
        r, calls, tag = self.run_script()
        self.assertEqual(r.returncode, 0, r.stderr)
        i = next(i for i, c in enumerate(calls) if 'ingest_knowledge --market-packs' in c)
        self.assertLess(next(i for i, c in enumerate(calls) if 'check_release' in c), i)
        self.assertLess(i, next(i for i, c in enumerate(calls) if ' up -d --no-build web' in c))
        r, calls, tag = self.run_script(FAIL_INGEST='1')
        self.assertEqual((r.returncode, tag), (0, TAG))
        self.assertIn('knowledge refresh failed', r.stderr)

    def test_database_image_is_pulled_and_tagged_before_db_starts(self):
        """T-4040b / ADR-079: the tested db image becomes realtron-db:current, which compose uses."""
        r, calls, _ = self.run_script(DB_IMAGE='ghcr.io/acme/app/db', DB_IMAGE_TAG='pg15.20-pgvector0.8.0-abc')
        self.assertEqual(r.returncode, 0, r.stderr)
        ref = 'ghcr.io/acme/app/db:pg15.20-pgvector0.8.0-abc'
        order = [next(i for i, c in enumerate(calls) if c.endswith(p))
                 for p in (f' pull {ref}', f' tag {ref} realtron-db:current', ' image inspect realtron-db:current')]
        self.assertEqual(order, sorted(order))
        self.assertLess(order[-1], next(i for i, c in enumerate(calls) if ' up -d --no-build --wait db' in c))

    def test_missing_or_unpullable_database_image_switches_nothing(self):
        for env, msg in (({'NO_DB_IMAGE': '1'}, 'realtron-db:current is missing'),
                         ({'DB_IMAGE': 'ghcr.io/acme/app/db', 'DB_IMAGE_TAG': 't1', 'FAIL_DB_PULL': '1'},
                          'cannot pull the database image')):
            with self.subTest(env=env):
                r, calls, tag = self.run_script(previous='aaaaaaaaaaaa', **env)
                self.assertEqual(r.returncode, 1)
                self.assertIn(msg, r.stderr)
                self.assertFalse(any(' up -d' in c for c in calls))
                self.assertEqual(tag, 'aaaaaaaaaaaa')

    def test_compose_uses_the_local_database_image_only(self):
        import yaml
        db = yaml.safe_load((ROOT / 'docker' / 'docker-compose.prod.yml').read_text())['services']['db']
        self.assertEqual((db['image'], db['pull_policy'], db['build']['dockerfile']),
                         ('realtron-db:current', 'never', 'Dockerfile.db'))

    def test_workflows_pass_the_database_image(self):
        ci = (ROOT / '.github' / 'workflows' / 'ci.yml').read_text()
        deploy = (ROOT / '.github' / 'workflows' / 'deploy.yml').read_text()
        self.assertIn('file: docker/Dockerfile.db', ci)
        action = (ROOT / '.github' / 'actions' / 'start-db' / 'action.yml').read_text()
        self.assertIn('file: docker/Dockerfile.db', action)
        live = (ROOT / '.github' / 'workflows' / 'ai-evals-live.yml').read_text()
        for wf in (ci, live):
            self.assertIn('uses: ./.github/actions/start-db', wf)
            self.assertNotIn('postgis/postgis:15-3.4-alpine', wf)
        self.assertEqual(ci.count('db_image_tag: ${{ needs.build.outputs.db_image_tag }}'), 2)
        self.assertIn("DB_IMAGE='$DB_IMAGE' DB_IMAGE_TAG='$DB_IMAGE_TAG'", deploy)
        self.assertIn('BASE_IMAGE=postgis/postgis:15-3.5-alpine', action)   # tests keep PostGIS
        dockerfile = (ROOT / 'docker' / 'Dockerfile.db').read_text()
        self.assertIn('ARG BASE_IMAGE=postgres:15.20-alpine', dockerfile)  # production base: no data conversion
        self.assertIn('sha256sum -c', dockerfile)

    def test_failed_migration_switches_nothing(self):
        r, calls, tag = self.run_script(previous='aaaaaaaaaaaa', FAIL_MIGRATE='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('migration failed', r.stderr)
        self.assertFalse(any(' up -d --no-build web' in c for c in calls))
        self.assertEqual(tag, 'aaaaaaaaaaaa')

    def test_failed_release_check_switches_nothing(self):
        r, calls, tag = self.run_script(previous='aaaaaaaaaaaa', FAIL_RELEASE_CHECK='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('release check failed', r.stderr)
        self.assertTrue(any('run --rm --no-deps migrate-uk' in c for c in calls))
        self.assertFalse(any(' up -d --no-build web' in c for c in calls))
        self.assertEqual(tag, 'aaaaaaaaaaaa')

    def test_release_check_is_skipped_by_builds_without_it(self):
        # A rollback to a build older than T-6040 must still deploy.
        cmd = next(line for line in SCRIPT.read_text().splitlines() if 'help check_release' in line)
        self.assertIn('skipped', cmd)
        r = subprocess.run(['sh', '-c', cmd.strip().rstrip('\\').strip().strip("'").replace('python manage.py', 'false')],
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0)
        self.assertIn('skipped', r.stdout)

    def test_unhealthy_build_is_rolled_back(self):
        r, calls, tag = self.run_script(previous='aaaaaaaaaaaa', FAKE_VERSION='something-else')
        self.assertEqual(r.returncode, 1)
        self.assertIn('rolling back to aaaaaaaaaaaa', r.stderr)
        self.assertTrue(calls[-1].startswith('IMAGE_TAG=aaaaaaaaaaaa compose'))
        self.assertIn(' up -d --no-build web ws worker worker-hr beat', calls[-1])
        self.assertEqual(tag, 'aaaaaaaaaaaa')

    def test_rejects_unsafe_input(self):
        for env in ({'IMAGE_TAG': 'latest'}, {'IMAGE_TAG': f"{TAG}';rm -rf /;'"},
                    {'WEB_IMAGE': 'ghcr.io/x;reboot'}, {'HEALTH_HOST': 'a b'},
                    {'DB_IMAGE': 'ghcr.io/x', 'DB_IMAGE_TAG': 'a;reboot'}, {'DB_IMAGE_TAG': 't1'}):
            with self.subTest(env):
                r, calls, _ = self.run_script(**env)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(calls, [])


# ── /health/ in production ───────────────────────────────────────────────────

def _prod_setting(name):
    tree = ast.parse((ROOT / 'config' / 'settings' / 'prod.py').read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == name:
            return ast.literal_eval(node.value)
    raise KeyError(name)


@override_settings(ALLOWED_HOSTS=['*'])
class HealthInProductionTest(TestCase):
    def test_version_is_reported(self):
        with override_settings(APP_VERSION=TAG):
            self.assertEqual(self.client.get('/health/').json()['version'], TAG)

    def test_internal_probes_are_not_redirected_to_https(self):
        """KI-117: production redirected the healthcheck and the Prometheus scrape to https://web:8000."""
        with override_settings(SECURE_SSL_REDIRECT=True, SECURE_REDIRECT_EXEMPT=_prod_setting('SECURE_REDIRECT_EXEMPT')):
            self.assertNotEqual(self.client.get('/health/', HTTP_HOST='web:8000').status_code, 301)
            self.assertNotEqual(self.client.get('/metrics/', HTTP_HOST='web:8000').status_code, 301)
            self.assertEqual(self.client.get('/api/v1/theme/', HTTP_HOST='web:8000').status_code, 301)

    def test_errors_do_not_leak_details(self):
        secret = 'connection to db-host.internal user realtron failed'
        with patch('apps.core.views.cache', MagicMock(set=MagicMock(side_effect=RuntimeError(secret)))), \
                override_settings(DEBUG=False):
            body = self.client.get('/health/').json()
        self.assertEqual(body['checks']['redis'], {'status': 'error', 'detail': 'RuntimeError'})


# ── Smoke test used after each deploy ────────────────────────────────────────

class SmokeTestScriptTest(SimpleTestCase):
    def load(self):
        sys.path.insert(0, str(ROOT / 'scripts'))
        self.addCleanup(sys.path.remove, str(ROOT / 'scripts'))
        import importlib
        import smoke_test
        return importlib.reload(smoke_test)

    def resp(self, status, body=None):
        r = MagicMock(status_code=status)
        r.json.return_value = body or {}
        return r

    def test_health_needs_ok_and_the_deployed_version(self):
        st = self.load()
        with patch.dict(os.environ, {'SMOKE_EXPECT_VERSION': TAG}):
            for status, body, ok in ((200, {'status': 'ok', 'version': TAG}, True),
                                     (200, {'status': 'ok', 'version': 'old'}, False),
                                     (503, {'status': 'degraded', 'version': TAG}, False)):
                with self.subTest(status=status, body=body), patch.object(st.requests, 'get',
                                                                          return_value=self.resp(status, body)):
                    self.assertIs(st.probe_health(), ok)

    def test_unsigned_webhook_must_be_refused(self):
        st = self.load()
        with patch.object(st.requests, 'post', return_value=self.resp(200)):
            self.assertFalse(st.probe_webhook_post())
            with patch.dict(os.environ, {'SMOKE_ALLOW_UNSIGNED': '1'}):
                self.assertTrue(st.probe_webhook_post())
        with patch.object(st.requests, 'post', return_value=self.resp(403)):
            self.assertTrue(st.probe_webhook_post())


class EntrypointTest(SimpleTestCase):
    def test_web_entrypoint_runs_a_given_command(self):
        """KI-119: the migrate services ran the server instead of `manage.py migrate`."""
        r = subprocess.run(['sh', str(ROOT / 'docker' / 'entrypoint.web.sh'), 'echo', 'ran the command'],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, 'ran the command'))

    def _start(self, **env):
        """Runs the entrypoint with `python`, `gunicorn` and `daphne` stubbed: returns (result, calls)."""
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ['rm', '-rf', str(tmp)])
        bin_dir = tmp / 'bin'
        bin_dir.mkdir()
        log = tmp / 'calls.log'
        for name in ('python', 'gunicorn', 'daphne'):
            stub = bin_dir / name
            stub.write_text(f'#!/bin/sh\necho "{name} $*" >> "$LOG"\n')
            stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
        r = subprocess.run(['sh', str(ROOT / 'docker' / 'entrypoint.web.sh')], capture_output=True, text=True,
                           timeout=30, env={'PATH': f'{bin_dir}:/usr/bin:/bin', 'LOG': str(log),
                                            'PROMETHEUS_MULTIPROC_DIR': str(tmp / 'prom'), **env})
        return r, (log.read_text().splitlines() if log.exists() else []), tmp

    def test_web_runs_gunicorn_gthread_by_default(self):
        """KI-132 (option A): HTTP is served by gunicorn gthread 2x8 (ADR-041), not daphne."""
        r, calls, tmp = self._start()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(calls[0], 'python manage.py collectstatic --noinput')
        server = calls[-1].split()
        self.assertEqual(server[:2], ['gunicorn', 'config.wsgi:application'])
        args = dict(zip(server[2::2], server[3::2]))
        self.assertEqual((args['--worker-class'], args['--workers'], args['--threads'], args['--timeout']),
                         ('gthread', '2', '8', '120'))
        self.assertTrue((tmp / 'prom').is_dir())   # multiprocess metrics directory, emptied on start

    def test_web_sizes_come_from_the_environment(self):
        r, calls, _ = self._start(GUNICORN_WORKERS='4', GUNICORN_THREADS='4', PORT='9000')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('--workers 4 --threads 4', calls[-1])
        self.assertIn('--bind 0.0.0.0:9000', calls[-1])

    def test_ws_runs_daphne_without_collectstatic(self):
        r, calls, _ = self._start(WEB_SERVER='daphne')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith('daphne config.asgi:application --bind 0.0.0.0 --port 8000'))

    def test_unknown_web_server_is_refused(self):
        r, calls, _ = self._start(WEB_SERVER='runserver')
        self.assertEqual(r.returncode, 64)
        self.assertIn('WEB_SERVER must be gunicorn or daphne', r.stderr)
        self.assertEqual(calls, [])

    def test_images_create_the_directories_they_write(self):
        for name, dirs in (('Dockerfile.web', ('/app/staticfiles', '/app/media')), ('Dockerfile.worker', ('/app/media',))):
            text = (ROOT / 'docker' / name).read_text()
            for d in dirs:
                self.assertRegex(text, rf'mkdir -p [^\n]*{d}', name)
            self.assertIn('chown realtron:realtron /app ', text)
            self.assertLess(text.index('chown realtron:realtron /app '), text.index('USER realtron'))


class WebServerComposeTest(SimpleTestCase):
    """KI-132 (owner decision 2026-11-30, option A): gthread for HTTP, a daphne container for /ws/."""

    def setUp(self):
        self.services = yaml.safe_load((ROOT / 'docker' / 'docker-compose.prod.yml').read_text())['services']

    def test_web_is_gunicorn_2x8_unless_env_says_otherwise(self):
        env = self.services['web']['environment']
        self.assertEqual((env['WEB_SERVER'], env['GUNICORN_WORKERS'], env['GUNICORN_THREADS']),
                         ('gunicorn', '${GUNICORN_WORKERS:-2}', '${GUNICORN_THREADS:-8}'))

    def test_postgres_is_sized_from_env_with_postgres_defaults(self):
        """Owner decision 2026-11-30: no default server size; unset values are Postgres's own defaults."""
        cmd = self.services['db']['command']
        self.assertEqual(cmd[0], 'postgres')
        settings = dict(c.split('=', 1) for c in cmd[2::2])
        self.assertEqual(cmd[1::2], ['-c'] * len(settings))
        self.assertEqual(settings, {
            'shared_buffers': '${PG_SHARED_BUFFERS:-128MB}', 'effective_cache_size': '${PG_EFFECTIVE_CACHE_SIZE:-4GB}',
            'work_mem': '${PG_WORK_MEM:-4MB}', 'maintenance_work_mem': '${PG_MAINTENANCE_WORK_MEM:-64MB}',
            'max_connections': '${PG_MAX_CONNECTIONS:-100}'})
        example = (ROOT / '.env.example').read_text()
        for var in ('PG_SHARED_BUFFERS', 'PG_EFFECTIVE_CACHE_SIZE', 'PG_WORK_MEM', 'PG_MAINTENANCE_WORK_MEM',
                    'PG_MAX_CONNECTIONS', 'GUNICORN_WORKERS', 'GUNICORN_THREADS'):
            self.assertIn(var, example)

    def test_ws_is_daphne_on_its_own_port_with_the_web_image(self):
        ws = self.services['ws']
        self.assertEqual(ws['image'], self.services['web']['image'])
        self.assertEqual(ws['environment']['WEB_SERVER'], 'daphne')
        self.assertEqual(ws['environment']['DB_CONN_MAX_AGE'], '0')
        # Loopback only: published ports bypass the host firewall, and only the proxy may call the app.
        self.assertEqual(ws['ports'], ['127.0.0.1:${WS_PORT:-8001}:8000'])
        self.assertEqual(self.services['web']['ports'], ['127.0.0.1:${WEB_PORT:-8000}:8000'])
        self.assertIn('healthcheck', ws)
        self.assertEqual(ws['depends_on']['migrate']['condition'], 'service_completed_successfully')

    def test_deploy_pulls_starts_and_rolls_back_ws(self):
        text = SCRIPT.read_text()
        self.assertRegex(text, r'APP="[^"]*\bweb ws\b')
        self.assertEqual(text.count('up -d --no-build web ws worker worker-hr beat'), 2)

    def test_redis_never_evicts_the_celery_queues(self):
        """KI-133: broker, cache and channel layer share one Redis; only keys with an expiry may be evicted."""
        command = self.services['redis']['command']
        self.assertIn('--maxmemory-policy volatile-lru', command)
        self.assertNotIn('allkeys', command)
