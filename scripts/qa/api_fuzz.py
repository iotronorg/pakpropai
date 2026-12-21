"""
API fuzzer (QA engagement 2026-12-15): every operation in the OpenAPI schema, as anonymous and as each
role in TOKENS_JSON, with odd path values, query values and JSON bodies. Any 5xx or connection error is
reported; exit status 1 if there is one.

Only against a throw-away stack (scripts/qa/api_fuzz.sh starts it), never a shared or real deployment:
it sends tens of thousands of requests, and as a super admin it calls every write endpoint.

  python scripts/qa/api_fuzz.py BASE_URL SCHEMA_YAML TOKENS_JSON
"""
import json
import re
import sys
import uuid

import requests
import yaml

BASE, SPEC, TOKENS = sys.argv[1], sys.argv[2], json.load(open(sys.argv[3]))
spec = yaml.safe_load(open(SPEC))

ODD_SCALARS = ['nan', 'inf', '-1', '1e400', '99999999999999999999999', 'abc', "x'\"<>", 'a\x00b', '[]', '{}',
               '2026-13-45', '١٢']
PATH_VALUES = [str(uuid.uuid4()), '0', 'abc', '99999999999999999999']
BODIES = [[], 'x', None, {}, {'_': 1}]

found = {}
session = requests  # module-level calls: thread-safe, one connection per request


def hit(method, url, who, **kw):
    headers = {'Accept': 'application/json'}
    if who != 'anon':
        headers['Authorization'] = f'Bearer {TOKENS[who]}'
    headers['X-Organization-ID'] = TOKENS.get(f'{who}_org', '') if who != 'anon' else ''
    if not headers['X-Organization-ID']:
        headers.pop('X-Organization-ID')
    try:
        r = session.request(method, url, headers=headers, timeout=30, allow_redirects=False, **kw)
    except requests.RequestException as exc:
        return f'EXC {type(exc).__name__}'
    return r.status_code


def fill(path, value):
    return re.sub(r'\{[^}]+\}', value, path)


def record(key, desc):
    found.setdefault(key, []).append(desc)


ops = []
for path, item in spec['paths'].items():
    for method, op in item.items():
        if method not in ('get', 'post', 'put', 'patch', 'delete'):
            continue
        params = [p for p in op.get('parameters', []) + item.get('parameters', []) if isinstance(p, dict)]
        props = {}
        try:
            content = op.get('requestBody', {}).get('content', {})
            schema = (content.get('application/json') or next(iter(content.values()), {})).get('schema', {})
            ref = schema.get('$ref')
            if ref:
                schema = spec['components']['schemas'][ref.split('/')[-1]]
            props = schema.get('properties', {}) or {}
        except Exception:
            pass
        ops.append((path, method.upper(), [p['name'] for p in params if p.get('in') == 'query'], props))

whos = ['anon'] + [k for k in TOKENS if not k.endswith('_org')]
print(f'{len(ops)} operations, roles {whos}', flush=True)


def bad(code):
    return isinstance(code, str) or code >= 500


def run(op, who):
    path, method, qparams, props = op
    pvs = PATH_VALUES if '{' in path else ['']
    for i, pv in enumerate(pvs):
        url = BASE + fill(path, pv)
        if method == 'GET':
            if bad(code := hit('GET', url, who)):
                record(f'GET {path}', f'{who} path={pv!r} -> {code}')
            if i == 0:
                for q in qparams:
                    for v in ODD_SCALARS:
                        if bad(code := hit('GET', url, who, params={q: v})):
                            record(f'GET {path}', f'{who} {q}={v!r} -> {code}')
        elif method == 'DELETE':
            if pv and bad(code := hit('DELETE', url, who)):
                record(f'DELETE {path}', f'{who} path={pv!r} -> {code}')
        else:
            for body in (BODIES if i == 0 else [{}]):
                if bad(code := hit(method, url, who, json=body)):
                    record(f'{method} {path}', f'{who} path={pv!r} body={body!r} -> {code}')
            if i == 0:
                for field in list(props)[:15]:
                    for v in ('a\x00b', 99999999999999999999999, [], {'x': 1}):
                        if bad(code := hit(method, url, who, json={field: v})):
                            record(f'{method} {path}', f'{who} {field}={str(v)[:20]!r} -> {code}')


from concurrent.futures import ThreadPoolExecutor
jobs = [(op, who) for op in ops for who in whos]
with ThreadPoolExecutor(6) as pool:
    for n, _ in enumerate(pool.map(lambda j: run(*j), jobs)):
        if n % 200 == 0:
            print(f'.. {n}/{len(jobs)} jobs, {len(found)} failing', flush=True)

# Designed answers, not defects: only this operation and only this code are excused.
#   502: Meta refused the test message (FBG-060 `send_failed`); the stand-in API refuses random numbers.
DESIGNED = {'POST /api/v1/whatsapp/config/test-message/': '-> 502'}
for key, tail in DESIGNED.items():
    if key in found and all(d.endswith(tail) for d in found[key]):
        print(f'designed: {key} ({len(found.pop(key))} × {tail[3:]})')

print('\n==== FAILURES ====')
for k, v in sorted(found.items()):
    print(k)
    for d in v[:6]:
        print('   ', d)
    if len(v) > 6:
        print(f'    ... {len(v) - 6} more')
print(f'TOTAL failing operations: {len(found)}')
sys.exit(1 if found else 0)
