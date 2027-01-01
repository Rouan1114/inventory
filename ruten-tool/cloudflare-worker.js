const ALLOWED_TARGETS = [
  'https://rtapi.ruten.com.tw/api/search/v3/index.php/core/seller/3200085/prod',
  'https://rapi.ruten.com.tw/api/items/v2/list',
  'https://rapi.ruten.com.tw/api/categories/v1/tokyocomics2009/class',
];
const ALLOWED_ORIGIN = 'https://rouan1114.github.io';

function cors(extra) {
  return Object.assign({
    'Access-Control-Allow-Origin': ALLOWED_ORIGIN,
    'Access-Control-Allow-Methods': 'GET, OPTIONS',
    'Access-Control-Max-Age': '86400',
    'Vary': 'Origin',
  }, extra || {});
}

export default {
  async fetch(request) {
    if (request.method === 'OPTIONS') return new Response(null, { headers: cors() });
    if (request.method !== 'GET') return new Response('method not allowed', { status: 405, headers: cors() });
    const origin = request.headers.get('Origin');
    if (origin && origin !== ALLOWED_ORIGIN) return new Response('forbidden origin', { status: 403, headers: cors() });
    const target = new URL(request.url).searchParams.get('u');
    if (!target) return new Response('ruten proxy ok', { headers: cors({ 'Content-Type': 'text/plain; charset=utf-8' }) });
    let url;
    try {
      url = new URL(target);
    } catch (e) {
      return new Response('bad url', { status: 400, headers: cors() });
    }
    if (!ALLOWED_TARGETS.includes(url.origin + url.pathname)) {
      return new Response('target not allowed', { status: 403, headers: cors() });
    }
    const res = await fetch(url.toString(), {
      headers: {
        'User-Agent': 'RutenStockUpdater/1.1 (inventory tracking; low-rate)',
        'Accept': 'application/json',
      },
      cf: { cacheTtl: 0 },
    });
    const headers = cors({ 'Content-Type': res.headers.get('Content-Type') || 'application/json; charset=utf-8', 'Cache-Control': 'no-store' });
    const retry = res.headers.get('Retry-After');
    if (retry) headers['Retry-After'] = retry;
    return new Response(res.body, { status: res.status, headers });
  },
};
