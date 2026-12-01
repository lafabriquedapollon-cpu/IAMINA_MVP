'use strict';

// Synthetic W01 Preview only: same-origin API bridge.
// Browser credentials are never forwarded to another Vercel deployment.
// Vercel injects the short-lived OIDC token into the function request; the
// destination API project must independently trust Web Preview -> API Preview.
const EXPECTED_PROJECT = 'prj_AYaUi32KTDHak8I7dmdQpDrqd8SI';
const API_URL_PATTERN = /^https:\/\/iamina-certified-[a-z0-9-]+-achraf-benmoussa-s-projects\.vercel\.app\/?$/;
const MAX_RESPONSE_BYTES = 25 * 1024 * 1024;
const D1_MAX_BODY = 4096;
const D1_PROOF_PATHS = new Set(['d1/session/begin', 'd1/session/finish']);
const D1_WEBAUTHN_PATHS = new Set(['d1/webauthn/enroll/begin', 'd1/webauthn/enroll/finish',
  'd1/webauthn/assert/begin', 'd1/webauthn/assert/finish']);
const D1_WEBAUTHN_MAX_FINISH = 98304;
const D1_WEB_URL = /^iamina-review-[a-z0-9]{9}(?:-achraf-benmoussa-s-projects)?\.vercel\.app$/;
const METHODS = new Set(['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD']);
const REQUEST_HEADERS = [
  'accept', 'authorization', 'content-type', 'if-match', 'if-none-match',
  'idempotency-key', 'x-request-id',
];
const RESPONSE_HEADERS = [
  'content-type', 'content-disposition', 'etag', 'cache-control', 'last-modified',
  'x-request-id',
];

function fail(res, status, message) {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', 'no-store');
  res.end(JSON.stringify({ detail: message }));
}

function validTarget(origin) {
  if (typeof origin !== 'string' || !API_URL_PATTERN.test(origin)) return null;
  return origin.replace(/\/$/, '');
}

function validPath(value) {
  if (typeof value !== 'string' || !value || value.length > 512) return null;
  if (!/^[A-Za-z0-9_./-]+$/.test(value)) return null;
  if (value.startsWith('/') || value.includes('//') || value.split('/').includes('..')) return null;
  return value;
}

async function proxy(req, res, options = {}) {
  const env = options.env || process.env;
  const fetchImpl = options.fetchImpl || fetch;

  if (env.VERCEL_ENV !== 'preview' || env.VERCEL_PROJECT_ID !== EXPECTED_PROJECT) {
    fail(res, 404, 'Not found');
    return;
  }
  const origin = validTarget(env.IAMINA_REVIEW_PREVIEW_API_BASE_URL);
  if (!origin) {
    fail(res, 503, 'Preview API configuration unavailable');
    return;
  }

  const method = String(req.method || '').toUpperCase();
  if (method === 'OPTIONS') {
    res.statusCode = 204;
    res.setHeader('Allow', [...METHODS].join(', '));
    res.end();
    return;
  }
  if (!METHODS.has(method)) {
    fail(res, 405, 'Unsupported method');
    return;
  }
  const relativePath = validPath(req.query && req.query.forward);
  if (!relativePath) {
    fail(res, 400, 'Invalid API path');
    return;
  }
  // Never accept client-supplied destination URLs or follow redirects. The
  // only outbound host is the exact immutable synthetic Preview API.
  const target = new URL(`/api/v1/${relativePath}`, `${origin}/`);
  const requested = new URL(req.url || '/', 'https://preview.invalid');
  requested.searchParams.delete('forward');
  target.search = requested.searchParams.toString();

  const webauthn = D1_WEBAUTHN_PATHS.has(relativePath);
  const proof = D1_PROOF_PATHS.has(relativePath) || webauthn;
  const normalized = target.pathname.slice('/api/v1/'.length);
  const maxBody = webauthn && relativePath.endsWith('/finish') ? D1_WEBAUTHN_MAX_FINISH : D1_MAX_BODY;
  if ((!proof && (D1_PROOF_PATHS.has(normalized) || D1_WEBAUTHN_PATHS.has(normalized))) ||
      (webauthn && env.IAMINA_D1_WEBAUTHN_HTTP_ENABLED !== '1')) {
    fail(res, 403, 'D1 session transport refused');
    return;
  }
  if (proof) {
    // The server owns the immutable Web origin. No client-selected host,
    // origin wildcard, query parameters or alternate proof method.
    const host = env.VERCEL_URL;
    const configured = env.IAMINA_D1_WEB_ORIGIN;
    const bearer = req.headers?.authorization;
    if (typeof host !== 'string' || !D1_WEB_URL.test(host) ||
        configured !== `https://${host}` ||
        req.headers?.origin !== configured || method !== 'POST' ||
        target.search || req.headers?.['content-type'] !== 'application/json' ||
        typeof bearer !== 'string' || !/^Bearer iamina\.[A-Za-z0-9_.:-]+$/.test(bearer) ||
        bearer.length > 4103) {
      fail(res, 403, 'D1 session transport refused');
      return;
    }
  }

  const issuedToken = req.headers && req.headers['x-vercel-oidc-token'];
  if (typeof issuedToken !== 'string' || !issuedToken) {
    fail(res, 503, 'Protected API transport unavailable');
    return;
  }
  const headers = new Headers();
  for (const name of REQUEST_HEADERS) {
    const value = req.headers?.[name];
    if (typeof value === 'string') headers.set(name, value);
  }
  headers.set('x-vercel-trusted-oidc-idp-token', issuedToken);
  // Never forward browser cookies, x-vercel-oidc-token, or arbitrary headers.

  const hasBody = !['GET', 'HEAD'].includes(method);
  const opts = { method, headers, redirect: 'manual', signal: AbortSignal.timeout(20000) };
  if (proof) {
    // Only the exact proof requests are buffered, with a hard byte limit. This
    // gives Django an exact body length rather than an unbounded stream.
    const chunks = [];
    let size = 0;
    try {
      for await (const value of req) {
        const chunk = Buffer.isBuffer(value) ? value : Buffer.from(value);
        size += chunk.length;
        if (size > maxBody) {
          fail(res, 413, 'D1 session request too large');
          return;
        }
        chunks.push(chunk);
      }
    } catch (_) {
      fail(res, 400, 'D1 session request unavailable');
      return;
    }
    if (!size) {
      fail(res, 400, 'D1 session request unavailable');
      return;
    }
    headers.set('origin', env.IAMINA_D1_WEB_ORIGIN);
    headers.set('content-length', String(size));
    opts.body = Buffer.concat(chunks, size);
  } else if (hasBody) {
    // Vercel Node Functions expose a body stream. Disable framework parsing,
    // retaining JSON, upload, and sync request bodies unmodified.
    opts.body = req;
    opts.duplex = 'half';
  }
  let upstream;
  try {
    upstream = await fetchImpl(target.toString(), opts);
  } catch (_) {
    fail(res, 502, 'Preview API temporarily unavailable');
    return;
  }
  if (upstream.status >= 300 && upstream.status < 400) {
    fail(res, 502, 'Unexpected API redirect');
    return;
  }
  const declaredLength = Number(upstream.headers.get('content-length'));
  if (Number.isFinite(declaredLength) && declaredLength > MAX_RESPONSE_BYTES) {
    fail(res, 502, 'API response exceeds Preview limit');
    return;
  }
  let bytes;
  try {
    bytes = Buffer.from(await upstream.arrayBuffer());
  } catch (_) {
    fail(res, 502, 'API response unavailable');
    return;
  }
  if (bytes.length > MAX_RESPONSE_BYTES) {
    fail(res, 502, 'API response exceeds Preview limit');
    return;
  }
  res.statusCode = upstream.status;
  for (const name of RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) res.setHeader(name, value);
  }
  res.setHeader('Cache-Control', 'no-store');
  res.end(method === 'HEAD' ? undefined : bytes);
}

module.exports = proxy;
module.exports.proxy = proxy;
module.exports.config = { api: { bodyParser: false } };
