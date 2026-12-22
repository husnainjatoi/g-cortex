// Thin fetch wrapper with in-flight GET deduplication and short-lived client-side GET cache.
// Authentication is a server-side HttpOnly session cookie; no tokens or secrets live in JS.
// Every mutation (POST/PUT/DELETE) clears the GET cache immediately so writes are never stale.
export class ApiError extends Error {
  constructor(status, detail, code, details, fields) { super(detail); this.status = status; this.code = code; this.details = details; this.fields = fields || null; this.friendly = true; }
}

const _cache = new Map();     // path -> { exp, data }
const _inflight = new Map();  // path -> Promise

const _NO_CACHE_PREFIXES = ['/api/auth/me', '/api/mess/qr', '/api/mess/me/bill', '/api/mess/admin/estimates', '/api/orchestrator/'];
const _LONG_CACHE_PATHS = new Set(['/api/courses/programs', '/api/courses/minors', '/api/req/venues', '/api/req/societies', '/api/req/sports/facilities']);

function _ttlFor(path) {
  if (_NO_CACHE_PREFIXES.some(p => path.startsWith(p))) return 0;
  const base = path.split('?')[0];
  if (_LONG_CACHE_PATHS.has(base)) return 120_000;
  return 25_000;
}

export function clearCache() {
  _cache.clear();
}

async function request(method, path, body, opts = {}) {
  const isGet = method === 'GET';
  const ttl = isGet && !opts.fresh ? (opts.ttl ?? _ttlFor(path)) : 0;

  if (isGet && ttl > 0) {
    const hit = _cache.get(path);
    if (hit && hit.exp > Date.now()) return hit.data;
  }
  if (isGet && !opts.fresh && _inflight.has(path)) {
    return _inflight.get(path);
  }
  if (!isGet) {
    _cache.clear();
  }

  const run = (async () => {
    let res;
    try {
      res = await fetch(path, {
        method, credentials: 'same-origin',
        headers: body !== undefined ? { 'Content-Type': 'application/json' } : {},
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch (_) { throw new ApiError(0, 'We could not reach the server. Please check your connection and try again.', 'network'); }
    let data = null;
    try { data = await res.json(); } catch (_) { /* empty body */ }
    if (!res.ok) {
      // The backend sends plain-language messages (and per-field messages for forms); never surface raw validation objects or status codes.
      const detail = data && typeof data.detail === 'string' ? data.detail : null;
      const fallback = res.status >= 500 ? 'Something went wrong on our side. Please try again later.' : res.status === 401 ? 'Please sign in to continue.' : res.status === 403 ? "You don't have permission to do that." : res.status === 404 ? "We couldn't find what you were looking for." : 'Some of the information you entered is missing or invalid. Please check and try again.';
      throw new ApiError(res.status, detail || fallback, data && data.code, data && data.details, data && data.fields);
    }
    if (isGet && ttl > 0) {
      if (_cache.size > 120) _cache.clear();
      _cache.set(path, { exp: Date.now() + ttl, data });
    }
    return data;
  })();

  if (isGet) {
    _inflight.set(path, run);
    try { return await run; }
    finally { _inflight.delete(path); }
  }
  return run;
}

export const api = {
  get: (p, opts) => request('GET', p, undefined, opts),
  post: (p, b = {}) => request('POST', p, b),
  put: (p, b = {}) => request('PUT', p, b),
  del: (p) => request('DELETE', p),
  clearCache,
};
export const qs = (o) => {
  const p = new URLSearchParams();
  Object.entries(o).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') p.set(k, v); });
  const s = p.toString();
  return s ? `?${s}` : '';
};
