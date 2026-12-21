/**
 * T-6020 — NFR load test: REST p95 ≤ 300 ms (NFR-PERF-001), search p95 ≤ 400 ms at 100k listings
 * (NFR-PERF-002). Run against data from `manage.py seed_load_data` (docs/runbooks/load-test.md).
 *
 * Open model: each scenario starts requests at a fixed rate whatever the latency, so a slow server
 * shows as latency and dropped iterations instead of quietly lowering the load.
 *
 *   k6 run -e BASE_URL=http://rt-load-web:8000 -e TOKEN=<agent JWT> -e RATE=20 load_tests/nfr.js
 *
 * RATE is the total requests per second (default 20), split by MIX below. DURATION defaults to 3m.
 * Behind production settings, requests carry X-Forwarded-Proto: https (what the HTTPS proxy sends).
 */
import http from 'k6/http';
import { check } from 'k6';

const BASE = __ENV.BASE_URL || 'http://localhost:8000';
const TOKEN = __ENV.TOKEN || '';
const RATE = Number(__ENV.RATE || 20);
const DURATION = __ENV.DURATION || '3m';
const HOST = __ENV.HOST_HEADER || '';

// Share of RATE per scenario: what consumers and agents do most (search first).
const MIX = {
  search_v2: 0.30, public_search: 0.20, public_detail: 0.20, price_context: 0.05,
  agent_rest: TOKEN ? 0.25 : 0,
};

function scenario(name, share) {
  const rate = Math.max(1, Math.round(RATE * share));
  return {
    executor: 'constant-arrival-rate', exec: name, rate, timeUnit: '1s', duration: DURATION,
    preAllocatedVUs: Math.max(5, rate * 2), maxVUs: Math.max(20, rate * 10), tags: { scenario: name },
  };
}

export const options = {
  scenarios: Object.fromEntries(Object.entries(MIX).filter(([, s]) => s > 0).map(([n, s]) => [n, scenario(n, s)])),
  thresholds: {
    'http_req_failed': ['rate<0.01'],
    'http_req_duration{kind:search}': ['p(95)<400'],   // NFR-PERF-002
    'http_req_duration{kind:rest}': ['p(95)<300'],     // NFR-PERF-001
    'dropped_iterations': ['count<10'],
    // Report-only, so the summary breaks latency down per endpoint.
    ...Object.fromEntries(['POST /search/', 'GET /public/listings/search/', 'GET /public/listings/{id}/',
      'GET /price-context/', 'GET /api/v1/leads/', 'GET /api/v1/enquiries/', 'GET /api/v1/leads/stats/',
      'GET /api/v1/notifications/'].map((n) => [`http_req_duration{name:${n}}`, ['max>=0']])),
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
};

const CITIES = ['Lahore', 'Karachi', 'Islamabad', 'Rawalpindi', 'Faisalabad', 'Multan', 'Peshawar'];
const LOCALITIES = ['DHA', 'Bahria Town', 'Gulberg', 'Clifton', 'Johar Town', 'F-7', 'Model Town'];
const SUBTYPES = ['house', 'apartment', 'upper_portion', 'villa'];
const SORTS = ['relevance', 'relevance', 'newest', 'price_asc', 'price_desc'];
const pick = (a) => a[Math.floor(Math.random() * a.length)];
const chance = (p) => Math.random() < p;

function headers(extra = {}) {
  const h = { 'X-Forwarded-Proto': 'https', ...extra };
  if (HOST) h.Host = HOST;
  return h;
}

// A criteria object like the search page and the assistant send: always a market and purpose,
// usually a place and a budget, sometimes rooms, size, amenities or a map circle.
function criteria() {
  const sale = chance(0.7);
  const c = { market: 'PK', purpose: sale ? 'sale' : 'rent_long', category: chance(0.85) ? 'residential' : 'land' };
  if (chance(0.8)) c.location = { free_text: chance(0.5) ? pick(CITIES) : `${pick(LOCALITIES)}, ${pick(CITIES)}` };
  else if (chance(0.5)) c.location = { geo: { type: 'radius', lat: 31.52, lng: 74.35, radius_m: 5000 } };
  if (chance(0.7)) {
    const lo = sale ? Math.round(5e6 * (1 + Math.random() * 20)) : Math.round(3e4 * (1 + Math.random() * 10));
    c.price = { min: lo, max: lo * 3, currency: 'PKR' };
  }
  if (c.category === 'residential' && chance(0.5)) c.bedrooms = { min: 2 + Math.floor(Math.random() * 3) };
  if (c.category === 'residential' && chance(0.3)) c.subtypes = [pick(SUBTYPES)];
  if (chance(0.2)) c.size = { min: 5, unit: 'marla' };
  return c;
}

export function setup() {
  // A pool of real public ids for the detail scenario.
  const r = http.get(`${BASE}/api/v1/public/listings/search/?market=PK&limit=50&sort=newest`, { headers: headers() });
  const ids = [];
  try { for (const h of r.json('results')) ids.push(h.listing.id); } catch (_) { /* checked below */ }
  if (!ids.length) throw new Error(`setup: no public listings (${r.status}); seed the database first`);
  return { ids };
}

export function search_v2() {
  const body = { ...criteria(), sort: pick(SORTS), limit: 20, facets: chance(0.2) };
  const r = http.post(`${BASE}/api/v1/search/`, JSON.stringify(body), {
    headers: headers({ 'Content-Type': 'application/json' }), tags: { kind: 'search', name: 'POST /search/' },
  });
  check(r, { 'search 200': (x) => x.status === 200 });
}

export function public_search() {
  const c = criteria();
  const q = [`market=PK`, `purpose=${c.purpose}`, `sort=${pick(SORTS)}`, 'limit=20'];
  if (c.location && c.location.free_text) q.push(`location=${encodeURIComponent(c.location.free_text)}`);
  if (c.price) q.push(`min_price=${c.price.min}`, `max_price=${c.price.max}`);
  if (c.bedrooms) q.push(`min_bedrooms=${c.bedrooms.min}`);
  const r = http.get(`${BASE}/api/v1/public/listings/search/?${q.join('&')}`, {
    headers: headers(), tags: { kind: 'search', name: 'GET /public/listings/search/' },
  });
  check(r, { 'public search 200': (x) => x.status === 200 });
}

export function public_detail(data) {
  const r = http.get(`${BASE}/api/v1/public/listings/${pick(data.ids)}/`, {
    headers: headers(), tags: { kind: 'rest', name: 'GET /public/listings/{id}/' },
  });
  check(r, { 'detail 200': (x) => x.status === 200 });
}

export function price_context() {
  const r = http.get(`${BASE}/api/v1/price-context/?country=PK&city=${pick(CITIES)}&currency=PKR&size_m2=126&category=residential`, {
    headers: headers(), tags: { kind: 'rest', name: 'GET /price-context/' },
  });
  check(r, { 'price context 200': (x) => x.status === 200 });
}

const AGENT_PATHS = ['/api/v1/leads/', '/api/v1/enquiries/', '/api/v1/leads/stats/', '/api/v1/notifications/'];

export function agent_rest() {
  const path = pick(AGENT_PATHS);
  const r = http.get(`${BASE}${path}`, {
    headers: headers({ Authorization: `Bearer ${TOKEN}` }), tags: { kind: 'rest', name: `GET ${path}` },
  });
  check(r, { 'agent 200': (x) => x.status === 200 });
}
