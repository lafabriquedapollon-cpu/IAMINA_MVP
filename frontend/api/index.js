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


// Admitted protected relay availability; backend authoritative phase enforces birth versus native routes.
const D1_REGISTRATION_SOURCE_ADMITTED = false;
const D1_NATIVE_CONTINUATION_SOURCE_ADMITTED = false;
const D1_NATIVE_LOGIN = 'auth/login';
const D1_NATIVE_LOGOUT = 'auth/logout';
const D1_PRODUCT_NATIVE_PATHS = new Set([
  'd1/webauthn/enroll/begin','d1/webauthn/enroll/finish',
  'd1/product/initial/begin','d1/product/initial/finish',
  'd1/product/open/begin','d1/product/open/finish',
]);
const D1_NATIVE_RESPONSE_LIMIT = 32768;
const D1_RIGHTS_RESPONSE_LIMIT = 4096;
const D1_ERASURE_R2_SOURCE_ADMITTED = false;
const D1_ERASURE_STATUS = 'account/rights/erase-status';
const D1_ERASURE_EVIDENCE = 'account/rights/erase-evidence';
const D1_RIGHTS_PATHS = new Set([
  'account/rights/access','account/rights/rectify-names','account/rights/export-metadata',
  'account/rights/withdraw-consent','account/rights/status','account/rights/erase',
]);
if (D1_ERASURE_R2_SOURCE_ADMITTED) D1_RIGHTS_PATHS.add(D1_ERASURE_EVIDENCE);
const D1_BEARER = /^Bearer iamina\.[A-Za-z0-9_.-]+:[A-Za-z0-9]+:[A-Za-z0-9_-]+$/;
const D1_REGISTRATION_ORIGIN = 'https://iamina-review.vercel.app';
// Reserved protected target; admission requires existence, access and immutable
// candidate binding to be demonstrated. Never the Certified production alias.
const D1_REGISTRATION_TARGET = 'https://iamina-certified-d1-reg-review-achraf-benmoussa-s-projects.vercel.app';
const D1_REGISTRATION_CSRF = 'auth/register/csrf';
const D1_REGISTRATION_POST = 'auth/register';
const D1_REGISTRATION_RESPONSE_LIMIT = 8192;
const { isIP } = require('node:net');

function registrationFailure(res, status, ambiguous = false) {
  res.statusCode = status;
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', 'no-store');
  res.end(JSON.stringify(ambiguous ?
    { detail: 'Registration outcome unverified; sign in or recover.', code: 'D1_REGISTRATION_OUTCOME_UNVERIFIED' } :
    { detail: 'Registration transport unavailable' }));
}

function canonicalProviderIp(value) {
  if (typeof value !== 'string' || value.length > 45 || value.includes('%')) return null;
  const kind = isIP(value);
  if (kind === 4) return value;
  if (kind !== 6) return null;
  return new URL('http://[' + value + ']/').hostname.slice(1, -1);
}

function browserCsrfCookie(value) {
  if (value === undefined) return { csrftoken: null };
  if (typeof value !== 'string' || value.length > 8192) return null;
  let csrf = null;
  for (const part of value.split(';')) {
    const item = part.trim();
    const at = item.indexOf('=');
    if (at <= 0) return null;
    const name = item.slice(0, at);
    const v = item.slice(at + 1);
    if (name.toLowerCase() === 'sessionid') return null;
    if (name === 'csrftoken') {
      if (csrf !== null || !/^[A-Za-z0-9]{32}$/.test(v)) return null;
      csrf = v;
    }
  }
  return { csrftoken: csrf };
}

function approvedCsrfSetCookie(cookie) {
  if (typeof cookie !== 'string' || cookie.length > 512) return false;
  const parts = cookie.split(';').map(x => x.trim());
  if (!/^csrftoken=[A-Za-z0-9]{32}$/.test(parts.shift() || '')) return false;
  const seen = new Set();
  for (const attr of parts) {
    const at = attr.indexOf('=');
    const key = (at < 0 ? attr : attr.slice(0, at)).toLowerCase();
    const value = at < 0 ? null : attr.slice(at + 1);
    if (seen.has(key)) return false;
    seen.add(key);
    if (key === 'secure' || key === 'httponly') { if (value !== null) return false; }
    else if (key === 'path') { if (value !== '/') return false; }
    else if (key === 'samesite') { if (value?.toLowerCase() !== 'strict') return false; }
    else if (key === 'max-age') { if (!/^[1-9][0-9]{0,8}$/.test(value || '') || Number(value) > 31449600) return false; }
    else if (key === 'expires') { if (!/^(Mon|Tue|Wed|Thu|Fri|Sat|Sun), [0-9]{2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) [0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2} GMT$/.test(value || '')) return false; }
    else return false; // no Domain, session cookie, or unexpected attribute
  }
  return ['secure','httponly','path','samesite'].every(k => seen.has(k));
}

async function boundedRegistrationResponse(upstream, maxBytes = D1_REGISTRATION_RESPONSE_LIMIT) {
  const length = upstream.headers.get('content-length');
  if (length !== null && (!/^[0-9]{1,8}$/.test(length) || Number(length) > maxBytes)) return null;
  if (!upstream.body) return null;
  const reader = upstream.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > maxBytes) { await reader.cancel(); return null; }
      chunks.push(Buffer.from(value));
    }
  } finally { reader.releaseLock(); }
  return size ? Buffer.concat(chunks, size) : null;
}

function exactKeys(value, keys) {
  return value && typeof value === 'object' && !Array.isArray(value) &&
    Object.keys(value).sort().join(',') === [...keys].sort().join(',');
}
function nativeResponseShape(path, value) {
  const hex = x => typeof x === 'string' && /^[a-f0-9]{64}$/.test(x);
  const b64 = (x,max) => typeof x === 'string' && x.length <= max && /^[A-Za-z0-9_-]+$/.test(x);
  if (path === D1_NATIVE_LOGOUT) return exactKeys(value,['detail']) && value.detail === 'Signed out';
  if (path === 'd1/webauthn/enroll/begin') return exactKeys(value,['ceremonyId','createChallenge','proofChallenge','userHandle','credentialId','admissionAuthorized']) &&
    hex(value.ceremonyId) && b64(value.createChallenge,43) && b64(value.proofChallenge,43) && b64(value.userHandle,43) &&
    value.credentialId === null && value.admissionAuthorized === false;
  if (path === 'd1/webauthn/enroll/finish') return exactKeys(value,['proofVerified','admissionAuthorized']) &&
    value.proofVerified === true && value.admissionAuthorized === false;
  if (path.endsWith('/begin')) return exactKeys(value,['ceremonyId','proofChallenge','userHandle','credentialId','admissionAuthorized']) &&
    hex(value.ceremonyId) && b64(value.proofChallenge,43) && b64(value.userHandle,43) && b64(value.credentialId,1366) &&
    value.admissionAuthorized === false;
  return exactKeys(value,['productLifecycleVerified','admissionAuthorized','owner','profileAnchor','origin','sessionDigest','credentialDigest','bindingDigest','ceremonyId','operationId','initialConsumedNow']) &&
    value.productLifecycleVerified === true && value.admissionAuthorized === false &&
    Number.isSafeInteger(value.owner) && value.owner>0 && Number.isSafeInteger(value.profileAnchor) && value.profileAnchor>0 &&
    value.origin === D1_REGISTRATION_ORIGIN && value.initialConsumedNow === path.includes('/initial/') &&
    [value.sessionDigest,value.credentialDigest,value.bindingDigest,value.ceremonyId,value.operationId].every(hex);
}
function rightsResponseShape(path, value) {
  const metadata = d => exactKeys(d,['email','first_name','last_name','created_at']) &&
    ['email','first_name','last_name','created_at'].every(k => typeof d[k] === 'string') &&
    d.email.length<=254 && [...d.first_name].length<=150 && [...d.last_name].length<=150 &&
    d.created_at.length<=80;
  if (path === 'account/rights/access' || path === 'account/rights/rectify-names')
    return exactKeys(value,['scope','data']) && value.scope === 'PROTECTED_DEV' && metadata(value.data);
  if (path === 'account/rights/export-metadata')
    return exactKeys(value,['scope','coverage','full_export','vault','data']) &&
      value.scope === 'PROTECTED_DEV' && value.coverage === 'SERVER_ACCOUNT_METADATA_ONLY' &&
      value.full_export === false && value.vault === 'NOT_INCLUDED' && metadata(value.data);
  if (path === 'account/rights/erase') return false; // never accept a successful erase in this scope
  return exactKeys(value,['operation_id','scope','purpose','status','revision','account_erased','local_vault_changed']) &&
    typeof value.operation_id==='string' && /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value.operation_id) &&
    value.scope==='PROTECTED_DEV' &&
    (value.purpose==='WITHDRAW_CONSENT' || (path==='account/rights/status' && value.purpose==='ERASE_ACCOUNT' && value.status!=='COMPLETED')) &&
    ['PENDING','INCOMPLETE','REVIEW_REQUIRED','COMPLETED'].includes(value.status) &&
    Number.isSafeInteger(value.revision) && value.revision>=0 &&
    value.account_erased===false && value.local_vault_changed===false;
}
function r2RequestAction(path,value) {
  const uuid=x=>typeof x==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(x)&&x!=='00000000-0000-0000-0000-000000000000';
  const password=x=>typeof x==='string'&&x.length>0&&x.length<=1024;
  if (path===D1_ERASURE_EVIDENCE)
    return exactKeys(value,['operation','password','kind'])&&uuid(value.operation)&&password(value.password)&&
      ['STATUS_POSSESSION','LOCAL_DEVICE_INTENT','LOCAL_B_DISPOSITION'].includes(value.kind)?'evidence':null;
  if (path===D1_ERASURE_STATUS)
    return exactKeys(value,['operation','status_capability'])&&uuid(value.operation)&&
      typeof value.status_capability==='string'&&/^[a-f0-9]{64}$/.test(value.status_capability)?'status':null;
  if (value?.action==='prepare')
    return exactKeys(value,['action','password','confirmation'])&&password(value.password)&&
      value.confirmation==='ERASE_SYNTHETIC_B_ONLY'?'prepare':null;
  if (value?.action==='custody'||value?.action==='local-disposition')
    return exactKeys(value,['action','password','operation','receipt'])&&password(value.password)&&
      uuid(value.operation)&&uuid(value.receipt)?value.action:null;
  return null;
}
function r2ResponseShape(action,value) {
  if (action==='evidence') {
    const p=value?.payload;
    return exactKeys(value,['payload','signature'])&&typeof value.signature==='string'&&/^[a-f0-9]{128}$/.test(value.signature)&&
      exactKeys(p,['version','reference','operation','owner_reference','scope','policy','kind','outcome','source_digest','observed_at','expires_at'])&&
      p.version===1&&p.scope==='PROTECTED_DEV'&&p.policy==='D1_R2_SYNTHETIC_B_30D'&&
      p.owner_reference==='31424019-8b95-4b9e-8d35-3d9c1f91d930'&&
      ['STATUS_POSSESSION','LOCAL_DEVICE_INTENT','LOCAL_B_DISPOSITION'].includes(p.kind)&&
      ({STATUS_POSSESSION:'VERIFIED',LOCAL_DEVICE_INTENT:'AUTHORIZED_DEVICE_SCOPE_ONLY',LOCAL_B_DISPOSITION:'VERIFIED_DEVICE_SCOPE_ONLY'})[p.kind]===p.outcome&&
      ['reference','operation'].every(k=>typeof p[k]==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(p[k])&&p[k]!=='00000000-0000-0000-0000-000000000000')&&p.reference!==p.operation&&
      typeof p.source_digest==='string'&&/^[a-f0-9]{64}$/.test(p.source_digest)&&
      ['observed_at','expires_at'].every(k=>typeof p[k]==='string'&&p[k].endsWith('+00:00'));
  }
  if (!value||value.scope!=='PROTECTED_DEV') return false;
  if (action==='prepare') return exactKeys(value,['operation','status','scope','status_capability','backup_disposition'])&&
    typeof value.operation==='string'&&/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value.operation)&&
    value.operation!=='00000000-0000-0000-0000-000000000000'&&value.status==='PENDING'&&
    typeof value.status_capability==='string'&&/^[a-f0-9]{64}$/.test(value.status_capability)&&
    value.backup_disposition==='RETAINED_RECOVERY_ONLY_NO_RESTORE';
  if (action==='custody'||action==='local-disposition')
    return exactKeys(value,['status','scope'])&&value.status===(action==='custody'?'PENDING_LOCAL':'PENDING_TERMINAL');
  return action==='status'&&exactKeys(value,['status','scope','backup_disposition','retention_days'])&&
    ['PENDING','REVIEW_REQUIRED','COMPLETED'].includes(value.status)&&
    value.backup_disposition==='RETAINED_RECOVERY_ONLY_NO_RESTORE'&&value.retention_days===30;
}
function rightsErrorShape(value) {
  return exactKeys(value,['code','detail']) && typeof value.code==='string' &&
    /^[A-Z_]{1,80}$/.test(value.code) && value.detail==='Rights operation unavailable or refused.';
}
function nativeFailure(res,status) {
  res.statusCode=status;res.setHeader('Content-Type','application/json; charset=utf-8');
  res.setHeader('Cache-Control','no-store');res.end(JSON.stringify({detail:'Protected native transport unavailable'}));
}
async function protectedRegistration(req, res, env, fetchImpl) {
  const path = req.query?.forward;
  const method = String(req.method || '').toUpperCase();
  const isGet = path === D1_REGISTRATION_CSRF && method === 'GET';
  const isPost = path === D1_REGISTRATION_POST && method === 'POST';
  const isLogin = path === D1_NATIVE_LOGIN && method === 'POST';
  const isRights = method === 'POST' && D1_RIGHTS_PATHS.has(path);
  const isR2Erase = D1_ERASURE_R2_SOURCE_ADMITTED && isRights && (path==='account/rights/erase'||path===D1_ERASURE_EVIDENCE);
  const isR2Status = D1_ERASURE_R2_SOURCE_ADMITTED && method==='POST' && path===D1_ERASURE_STATUS;
  let r2Action=null;
  const isBearer = method === 'POST' && (path === D1_NATIVE_LOGOUT || D1_PRODUCT_NATIVE_PATHS.has(path) || isRights);
  const native = isLogin || isBearer || isR2Status;
  // Both route families belong to this exact admitted protected source only.
  // The backend alone determines registration versus native runtime phase.
  const maxBody = isBearer && path.endsWith('/finish') ? D1_WEBAUTHN_MAX_FINISH : D1_MAX_BODY;
  const reject = (status, ambiguous=false) => native ? nativeFailure(res,status) : registrationFailure(res,status,ambiguous);
  if (!D1_REGISTRATION_SOURCE_ADMITTED || !D1_NATIVE_CONTINUATION_SOURCE_ADMITTED ||
      env.VERCEL_ENV !== 'production' || env.VERCEL_PROJECT_ID !== EXPECTED_PROJECT ||
      req.headers?.host !== 'iamina-review.vercel.app' || (!isGet && !isPost && !native)) {
    fail(res, 404, 'Not found'); return;
  }
  const headersIn = req.headers || {};
  const rawUrl = req.url;
  if (typeof rawUrl !== 'string' || rawUrl.length > 512 || rawUrl.split('?')[0] !== '/api/v1/' + path) {
    if (isGet) {
      try { console.warn(typeof rawUrl !== 'string' || rawUrl.length > 512
        ? 'D1_GET_F1_RAW_FORM'
        : ['/api/index','/api/index.js'].includes(rawUrl.split('?')[0])
          ? 'D1_GET_F1_DESTINATION_PATH' : 'D1_GET_F1_OTHER_PATH'); } catch (_) {}
    }
    reject(403); return;
  }
  const incoming = new URL(rawUrl, D1_REGISTRATION_ORIGIN);
  const forwards = incoming.searchParams.getAll('forward');
  const captures = incoming.searchParams.getAll('path');
  const hasCapture = Object.prototype.hasOwnProperty.call(req.query || {}, 'path');
  incoming.searchParams.delete('forward');
  incoming.searchParams.delete('path');
  // Vercel publishes the :path* rewrite capture alongside forward. Both are
  // optional in the raw URL but, when present, must be unique and identical
  // to the already validated exact original route. No other query allowed.
  if (Object.keys(req.query || {}).some(k => k !== 'forward' && k !== 'path') ||
      (hasCapture && req.query.path !== path) || captures.length > 1 || (captures.length && captures[0] !== path) ||
      incoming.origin !== D1_REGISTRATION_ORIGIN || incoming.pathname !== "/api/v1/" + path ||
      incoming.search || forwards.length > 1 || (forwards.length && forwards[0] !== path) ||
      (!isBearer && headersIn.authorization !== undefined) ||
      headersIn['content-encoding'] !== undefined ||
      (headersIn['sec-fetch-site'] !== undefined && headersIn['sec-fetch-site'] !== 'same-origin') ||
      (isGet ? (headersIn.origin !== undefined && headersIn.origin !== D1_REGISTRATION_ORIGIN) : headersIn.origin !== D1_REGISTRATION_ORIGIN)) {
    if (isGet) {
      try { console.warn(Object.keys(req.query || {}).some(k => k !== 'forward' && k !== 'path') ? 'D1_GET_F2_QUERY_KEYS'
        : hasCapture && req.query.path !== path ? 'D1_GET_F2_CAPTURE_QUERY'
        : captures.length > 1 || (captures.length && captures[0] !== path) ? 'D1_GET_F2_CAPTURE_RAW'
        : incoming.origin !== D1_REGISTRATION_ORIGIN || incoming.pathname !== '/api/v1/' + path ? 'D1_GET_F2_URL_ORIGIN_PATH'
        : incoming.search ? 'D1_GET_F2_QUERY_RESIDUE'
        : forwards.length > 1 || (forwards.length && forwards[0] !== path) ? 'D1_GET_F2_FORWARD'
        : headersIn.authorization !== undefined ? 'D1_GET_F2_AUTH_HEADER'
        : headersIn['content-encoding'] !== undefined ? 'D1_GET_F2_ENCODING_HEADER'
        : headersIn['sec-fetch-site'] !== undefined && headersIn['sec-fetch-site'] !== 'same-origin' ? 'D1_GET_F2_FETCH_SITE'
        : 'D1_GET_F2_ORIGIN_HEADER'); } catch (_) {}
    }
    reject(403); return;
  }
  const cookie = browserCsrfCookie(headersIn.cookie);
  const ip = canonicalProviderIp(headersIn['x-vercel-forwarded-for']);
  const oidc = headersIn['x-vercel-oidc-token']; // provider injection, independently verified upstream
  if (!cookie || !ip || typeof oidc !== 'string' || oidc.length > 16384 || !/^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/.test(oidc)) {
    if (isGet) {
      try { console.warn(!cookie ? 'D1_GET_F3_COOKIE_SHAPE'
        : !ip ? (headersIn['x-vercel-forwarded-for'] === undefined ? 'D1_GET_F3_IP_ABSENT' : 'D1_GET_F3_IP_SHAPE')
        : oidc === undefined ? 'D1_GET_F3_OIDC_ABSENT' : 'D1_GET_F3_OIDC_SHAPE'); } catch (_) {}
    }
    reject(403); return;
  }
  if (isGet) { try { console.warn('D1_GET_F123_PASS'); } catch (_) {} }
  // These two OIDC headers originate only from the injected provider token;
  // client-supplied copies and arbitrary forwarded IP headers never enter them.
  const headers = new Headers({
    'accept': 'application/json', 'origin': D1_REGISTRATION_ORIGIN,
    'x-vercel-trusted-oidc-idp-token': oidc, 'x-iamina-d1-relay-oidc': oidc,
    'x-iamina-d1-relay-ip': ip,
  });
  const opts = { method, headers, redirect: 'manual', signal: AbortSignal.timeout(20000) };
  const declared = headersIn['content-length'];
  if (isGet) {
    if ((declared !== undefined && declared !== '0') || headersIn['transfer-encoding'] !== undefined ||
        headersIn['x-csrftoken'] !== undefined) { reject(400); return; }
  } else {
    const token = headersIn['x-csrftoken'];
    const bearer = headersIn.authorization;
    const validAuth = isR2Status ? bearer===undefined && token===undefined : isBearer ? (typeof bearer === 'string' && bearer.length<=4103 &&
        D1_BEARER.test(bearer) && token === undefined) :
        (cookie.csrftoken && typeof token === 'string' && /^[A-Za-z0-9]{64}$/.test(token));
    if (headersIn['content-type'] !== 'application/json' || !validAuth) {
      reject(403); return;
    }
    if (declared !== undefined && (typeof declared !== 'string' || !/^[1-9][0-9]{0,4}$/.test(declared) ||
        Number(declared) > maxBody)) { reject(413); return; }
    const chunks = []; let size = 0;
    try {
      for await (const value of req) {
        const chunk = Buffer.isBuffer(value) ? value : Buffer.from(value);
        size += chunk.length;
        if (size > maxBody) { reject(413); return; }
        chunks.push(chunk);
      }
    } catch (_) { reject(400); return; }
    if (!size || (declared !== undefined && Number(declared) !== size)) {
      reject(400); return;
    }
    headers.set('content-type', 'application/json');
    headers.set('content-length', String(size));
    if (isBearer) headers.set('authorization', bearer);
    else if (!isR2Status) { headers.set('cookie', 'csrftoken=' + cookie.csrftoken); headers.set('x-csrftoken', token); }
    // Browser protection cookies may reach this same-origin function, but
    // no browser cookies or CSRF tokens are forwarded on bearer routes.
    opts.body = Buffer.concat(chunks, size);
    if (isR2Erase || isR2Status) {
      try { r2Action=r2RequestAction(path,JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(opts.body))); }
      catch (_) { reject(400); return; }
      if (!r2Action) { reject(400); return; }
    }
    if (path === D1_NATIVE_LOGOUT && opts.body.toString('utf8') !== '{}') { reject(400); return; }
  }
  let upstream, bytes, decoded;
  try {
    upstream = await fetchImpl(D1_REGISTRATION_TARGET + '/api/v1/' + path, opts);
    if (upstream.status >= 300 && upstream.status < 400) throw new Error('redirect');
    if (!/^application\/json(?:;\s*charset=utf-8)?$/i.test(upstream.headers.get('content-type') || '')) throw new Error('type');
    bytes = await boundedRegistrationResponse(upstream, (isRights || isR2Status) ? D1_RIGHTS_RESPONSE_LIMIT : isBearer ? D1_NATIVE_RESPONSE_LIMIT : D1_REGISTRATION_RESPONSE_LIMIT);
    if (!bytes) throw new Error('body');
    decoded = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(bytes));
    if (!decoded || typeof decoded !== 'object' || Array.isArray(decoded)) throw new Error('json');
    const cookies = upstream.headers.getSetCookie();
    if (isGet && upstream.status === 200) {
      if (!exactKeys(decoded,['csrfToken','phase']) || !['registration','native'].includes(decoded.phase) ||
          typeof decoded.csrfToken !== 'string' ||
          !/^[A-Za-z0-9]{64}$/.test(decoded.csrfToken) || cookies.length !== 1 ||
          !approvedCsrfSetCookie(cookies[0])) throw new Error('csrf');
      res.setHeader('Set-Cookie', cookies[0]); // validated sole first-party CSRF cookie
    } else if (cookies.length !== 0 || isGet) throw new Error('cookie-or-bootstrap-status');
    if (isPost || isLogin) {
      const errors = {
        400: ['Registration refused.', 'D1_REGISTRATION_REFUSED'],
        409: ['Account already exists.', 'D1_EXISTING_IDENTITY'],
        429: ['Too many authentication attempts. Try again later.', 'auth_rate_limited'],
        503: ['Registration outcome unverified; sign in or recover.', 'D1_REGISTRATION_OUTCOME_UNVERIFIED'],
      };
      if (upstream.status === 200) {
        const u = decoded.user;
        if (Object.keys(decoded).sort().join(',') !== 'access_token,message,token_type,user' ||
            decoded.message !== (isLogin ? 'Authenticated' : 'Account created') || decoded.token_type !== 'Bearer' ||
            typeof decoded.access_token !== 'string' || decoded.access_token.length > 4096 ||
            !/^iamina\.[A-Za-z0-9_.-]+:[A-Za-z0-9]+:[A-Za-z0-9_-]+$/.test(decoded.access_token) ||
            !u || typeof u !== 'object' || Array.isArray(u) ||
            Object.keys(u).sort().join(',') !== 'created_at,email,first_name,id,last_name' ||
            !Number.isSafeInteger(u.id) || u.id <= 0 ||
            !['created_at','email','first_name','last_name'].every(k => typeof u[k] === 'string')) throw new Error('auth-response');
      } else if (!isLogin && errors[upstream.status] && upstream.status !== 503) {
        const [detail, code] = errors[upstream.status];
        if (Object.keys(decoded).sort().join(',') !== 'code,detail' || decoded.detail !== detail || decoded.code !== code ||
            (upstream.status === 429 && !/^[1-9][0-9]{0,5}$/.test(upstream.headers.get('retry-after') || ''))) throw new Error('rejection');
      } else {
        // Everything else is ambiguous after forwarding, including provider errors,
        // unknown statuses, 403, and committed-but-no-bearer outcomes.
        if (isLogin && upstream.status === 429) {
          const retry=upstream.headers.get('retry-after');
          if (retry && /^[1-9][0-9]{0,5}$/.test(retry)) res.setHeader('Retry-After',retry);
        }
        reject(isLogin && [401,403,429].includes(upstream.status) ? upstream.status : 503, true); return;
      }
    }
    if (isRights || isR2Status) {
      if (upstream.status === 200) {
        if (!(isR2Erase || isR2Status ? r2ResponseShape(r2Action,decoded) : rightsResponseShape(path,decoded))) throw new Error('rights-response');
      } else if (![400,401,403,404,409,422,429,503].includes(upstream.status) || !rightsErrorShape(decoded)) {
        throw new Error('rights-rejection');
      }
    } else if (isBearer) {
      if (upstream.status !== 200) {
        const retry=upstream.headers.get('retry-after');
        if (upstream.status===429 && retry && /^[1-9][0-9]{0,5}$/.test(retry)) res.setHeader('Retry-After',retry);
        reject([401,403,429].includes(upstream.status) ? upstream.status : 503); return;
      }
      if (!nativeResponseShape(path,decoded)) throw new Error('native-response');
    }
  } catch (_) { reject(502, isPost); return; }
  res.statusCode = upstream.status;
  res.setHeader('Content-Type', 'application/json; charset=utf-8');
  res.setHeader('Cache-Control', 'no-store');
  if (upstream.status === 429) {
    const retry = upstream.headers.get('retry-after');
    if (retry && /^[1-9][0-9]{0,5}$/.test(retry)) res.setHeader('Retry-After', retry);
  }
  res.end(bytes);
}

async function proxy(req, res, options = {}) {
  const env = options.env || process.env;
  const fetchImpl = options.fetchImpl || fetch;

  if (env.VERCEL_ENV === 'production' && env.VERCEL_PROJECT_ID === EXPECTED_PROJECT) {
    return protectedRegistration(req, res, env, fetchImpl);
  }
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
  if (relativePath===D1_ERASURE_STATUS||relativePath===D1_ERASURE_EVIDENCE) { fail(res,404,'Not found'); return; }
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
