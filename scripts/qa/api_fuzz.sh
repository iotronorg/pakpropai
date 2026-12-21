#!/usr/bin/env bash
# API fuzz on a throw-away local stack (QA engagement 2026-12-15; README in scripts/qa/api_fuzz.py).
#   KEEP=1 scripts/dev/e2e.sh && scripts/qa/api_fuzz.sh
# Starts one more web server (gunicorn gthread, as production serves HTTP) on the kept e2e stack, with rate
# limits off, mints client / org owner / super admin tokens, fuzzes every operation of the schema the code
# itself generates. Exit 1 if any request answered 5xx. Remove the stack afterwards:
#   docker rm -f $(docker ps -aq --filter name=pakpropai-e2e-); docker network rm pakpropai-e2e
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
N=pakpropai-e2e; IMAGE=pakpropai-test:dev
docker network inspect "$N" >/dev/null 2>&1 || { echo "Start the stack first: KEEP=1 scripts/dev/e2e.sh"; exit 2; }
ENVS=(-e DATABASE_URL="postgres://e2e:e2e@$N-pg:5432/e2e" -e REDIS_URL="redis://$N-redis:6379/5"
  -e SECRET_KEY=e2e-only-not-for-production -e DJANGO_SETTINGS_MODULE=fuzz_settings -e PYTHONPATH=/app:/app/scripts/qa
  -e REALTRON_PLATFORM_DOMAIN="$N-fuzzweb" -e AI_BACKEND=local -e OLLAMA_BASE_URL="http://$N-stub:9000" -e LOCAL_MODEL=stub
  -e WA_API_URL="http://$N-stub:9000/wa" -e WA_APP_SECRET=e2e-secret -e WA_PHONE_NUMBER_ID=e2e-number
  -e WA_ACCESS_TOKEN=e2e-token -e WA_VERIFY_TOKEN=e2e-verify)
docker rm -f "$N-fuzzweb" >/dev/null 2>&1 || true
docker run -d --name "$N-fuzzweb" --network "$N" -v "$ROOT:/app" -w /app "${ENVS[@]}" "$IMAGE" \
  gunicorn config.wsgi:application -k gthread --workers 2 --threads 8 -b 0.0.0.0:8000 --timeout 120 >/dev/null
for _ in $(seq 1 90); do
  docker exec "$N-fuzzweb" python -c "import urllib.request as u; u.urlopen('http://localhost:8000/api/v1/auth/csrf/', timeout=3)" \
    >/dev/null 2>&1 && break
  sleep 2
done
docker exec "$N-fuzzweb" python manage.py spectacular --file /tmp/schema.yaml >/dev/null 2>&1
docker exec "$N-fuzzweb" sh -c 'python scripts/qa/fuzz_mint.py 2>/dev/null > /tmp/tokens.json'
status=0
docker exec "$N-fuzzweb" python scripts/qa/api_fuzz.py http://localhost:8000 /tmp/schema.yaml /tmp/tokens.json || status=$?
echo "── server errors in the log:"
docker logs "$N-fuzzweb" 2>&1 | grep -c "Internal Server Error" || true
docker rm -f "$N-fuzzweb" >/dev/null
exit $status
