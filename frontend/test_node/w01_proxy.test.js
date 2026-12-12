'use strict';
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { Readable } = require('node:stream');
const proxy = require('../api/index.js');
const ENV = {
  VERCEL_ENV: 'preview',
  VERCEL_PROJECT_ID: 'prj_AYaUi32KTDHak8I7dmdQpDrqd8SI',
  IAMINA_REVIEW_PREVIEW_API_BASE_URL: 'https://iamina-certified-hmmwtj2iu-achraf-benmoussa-s-projects.vercel.app',
};
function response() {
  return {
    statusCode: 200,
    headers: {},
    setHeader(name, value) { this.headers[name.toLowerCase()] = value; },
    end(bytes) { this.body = bytes; this.done = true; },
  };
}
function request(path='auth/login', token='web-oidc') {
  const req = Readable.from([Buffer.from('{"email":"synthetic@example.invalid","password":"synthetic"}')]);
  req.url = '/api/index.js?forward=' + path;
  req.method = 'POST';
  req.query = { forward: path };
  req.headers = {
    'x-vercel-oidc-token': token,
    'content-type': 'application/json',
    authorization: 'Bearer synthetic-test',
    cookie: 'never-forwarded',
    'x-vercel-protection-bypass': 'must-not-forward',
  };
  return req;
}
test('same-origin preview proxy targets only immutable synthetic API with short-lived OIDC and no browser cookies', async () => {
  const res = response(); let didFetch = false;
  await proxy(request(), res, { env: ENV, fetchImpl: async (url, opts) => {
    didFetch = true;
    assert.equal(url, `${ENV.IAMINA_REVIEW_PREVIEW_API_BASE_URL}/api/v1/auth/login`);
    assert.equal(opts.headers.get('x-vercel-trusted-oidc-idp-token'), 'web-oidc');
    assert.equal(opts.headers.get('cookie'), null);
    assert.equal(opts.headers.get('x-vercel-protection-bypass'), null);
    assert.equal(opts.headers.get('authorization'), 'Bearer synthetic-test');
    assert.equal(opts.redirect, 'manual');
    assert.equal(opts.duplex, 'half');
    return new Response('{"detail":"Authenticated"}', {status: 200, headers: {'content-type':'application/json'}});
  }});
  assert.equal(didFetch, true); assert.equal(res.statusCode, 200);
  assert.equal(String(res.body), '{"detail":"Authenticated"}');
});
test('fails closed in Production or wrong Vercel project', async () => {
  for (const env of [{...ENV, VERCEL_ENV:'production'}, {...ENV, VERCEL_PROJECT_ID:'other'}]) {
    const r=response();await proxy(request(),r,{env,fetchImpl:()=>{throw Error('Must not fetch');}});
    assert.equal(r.statusCode,404);
  }
});
test('fails closed for missing OIDC, invalid origin, traversal, and upstream redirect', async () => {
  for (const [req,env,expected] of [
    [request('auth/login',''),ENV,503],
    [request(),{...ENV,IAMINA_REVIEW_PREVIEW_API_BASE_URL:'https://iamina-certified.vercel.app'},503],
    [request('../auth/login'),ENV,400],
    [request('https://malicious.example'),ENV,400],
  ]) {
    const r=response();await proxy(req,r,{env,fetchImpl:()=>{throw Error('Must not fetch');}});
    assert.equal(r.statusCode,expected);
  }
  const r=response(); await proxy(request(),r,{env:ENV,fetchImpl:async()=>new Response(null,{status:302,headers:{location:'https://other.example/'}})});
  assert.equal(r.statusCode,502);assert.equal(r.headers.location,undefined);
});
test('forwards real backend authentication denial (401) without misclassifying status', async () => {
  const r=response();await proxy(request(),r,{env:ENV,fetchImpl:async()=>new Response('{"detail":"Invalid authentication credential"}',{status:401,headers:{'content-type':'application/json'}})});
  assert.equal(r.statusCode,401);
});
test('preserves query parameters but removes proxy-only path parameter', async () => {
  const q=request('measurements');q.method='GET';q.url='/api/index.js?forward=measurements&page=2';
  const r=response();await proxy(q,r,{env:ENV,fetchImpl:async url=>{
    assert.equal(url,ENV.IAMINA_REVIEW_PREVIEW_API_BASE_URL+'/api/v1/measurements?page=2');
    return new Response('[]',{status:200});
  }});
  assert.equal(r.statusCode,200);
});

const D1_ENV = {...ENV, VERCEL_URL: 'iamina-review-abcdef123.vercel.app',
  IAMINA_D1_WEB_ORIGIN: 'https://iamina-review-abcdef123.vercel.app'};
function d1req(path = 'd1/session/begin', data = '{"password":"synthetic","publicKey":"AQID"}') {
  const req = Readable.from([Buffer.from(data)]);
  req.url = '/api/index.js?forward=' + path;
  req.method = 'POST';
  req.query = {forward: path};
  req.headers = {'x-vercel-oidc-token': 'web-oidc',
    'content-type': 'application/json', authorization: 'Bearer iamina.synthetic:abc:signature',
    origin: D1_ENV.IAMINA_D1_WEB_ORIGIN, cookie: 'never-forwarded',
    'x-forwarded-host': 'evil.example.invalid', 'x-forwarded-proto': 'http',
    'content-length': '99999'};
  return req;
}
test('D1 proof forwards only exact immutable origin and measured body length', async () => {
  for (const path of ['d1/session/begin', 'd1/session/finish']) {
    const res = response(); let count = 0;
    await proxy(d1req(path), res, {env: D1_ENV, fetchImpl: async (url, opts) => {
      count++;
      assert.equal(url, D1_ENV.IAMINA_REVIEW_PREVIEW_API_BASE_URL + '/api/v1/' + path);
      assert.equal(opts.headers.get('origin'), D1_ENV.IAMINA_D1_WEB_ORIGIN);
      assert.equal(opts.headers.get('content-length'), String(opts.body.length));
      assert.equal(opts.headers.get('cookie'), null);
      assert.equal(opts.headers.get('x-forwarded-host'), null);
      assert.equal(opts.headers.get('x-forwarded-proto'), null);
      assert.equal(opts.headers.get('x-vercel-trusted-oidc-idp-token'), 'web-oidc');
      assert.equal(opts.redirect, 'manual');
      return new Response('{"admissionAuthorized":false}', {status:200});
    }});
    assert.equal(count, 1);
    assert.equal(res.statusCode, 200);
    assert.equal(res.headers['cache-control'], 'no-store');
  }
});
test('D1 proof refuses missing configuration, alternate origin/method/query and bearer', async () => {
  const cases = [
    [d1req(), ENV],
    [d1req('d1/./session/begin'), D1_ENV],
    [d1req(), {...D1_ENV, VERCEL_URL:'iamina-review.vercel.app'}],
    [d1req(), {...D1_ENV, IAMINA_D1_WEB_ORIGIN:'https://evil.example.invalid'}],
  ];
  for (const change of [
    req => {delete req.headers.origin;},
    req => {req.headers.origin = 'https://evil.example.invalid';},
    req => {req.method = 'GET';},
    req => {req.url += '&owner=900001';},
    req => {delete req.headers.authorization;},
    req => {req.headers.authorization = 'Bearer firebase';},
    req => {req.headers['content-type'] = 'text/plain';},
  ]) {
    const req=d1req();change(req);cases.push([req,D1_ENV]);
  }
  for (const [req,env] of cases) {
    const res=response();await proxy(req,res,{env,fetchImpl:()=>{throw Error('must not fetch');}});
    assert.equal(res.statusCode,403);
  }
});
test('D1 proof bounds actual body even when length header is wrong', async () => {
  for (const [data, status] of [['x'.repeat(4097),413],['',400]]) {
    const req=d1req('d1/session/begin',data);
    req.headers['content-length']='1';
    const res=response();await proxy(req,res,{env:D1_ENV,fetchImpl:()=>{throw Error('must not fetch');}});
    assert.equal(res.statusCode,status);
  }
});
test('Origin is not forwarded on legacy paths even when D1 configured', async () => {
  const req=request();req.headers.origin=D1_ENV.IAMINA_D1_WEB_ORIGIN;
  const res=response();await proxy(req,res,{env:D1_ENV,fetchImpl:async (_url,opts)=>{
    assert.equal(opts.headers.get('origin'),null);
    return new Response('{}',{status:200});
  }});
  assert.equal(res.statusCode,200);
});


test('WebAuthn proof paths require explicit opt-in, exact origin and actual bounded bytes', async () => {
  const env={...D1_ENV,IAMINA_D1_WEBAUTHN_HTTP_ENABLED:'1'};
  const paths=['d1/webauthn/enroll/begin','d1/webauthn/enroll/finish',
               'd1/webauthn/assert/begin','d1/webauthn/assert/finish'];
  for (const path of paths) {
    const r=response();
    await proxy(d1req(path),r,{env:D1_ENV,fetchImpl:()=>assert.fail('disabled path fetched')});
    assert.equal(r.statusCode,403);
    const data='x'.repeat(path.endsWith('/finish')?90000:100);
    const ok=response();
    await proxy(d1req(path,data),ok,{env,fetchImpl:async(url,opts)=>{
      assert.equal(url,env.IAMINA_REVIEW_PREVIEW_API_BASE_URL+'/api/v1/'+path);
      assert.equal(opts.headers.get('origin'),env.IAMINA_D1_WEB_ORIGIN);
      assert.equal(opts.headers.get('cookie'),null);
      assert.equal(opts.body.length,data.length);
      assert.equal(opts.headers.get('content-length'),String(data.length));
      return new Response('{"admissionAuthorized":false}',{status:200});
    }});
    assert.equal(ok.statusCode,200);
    const tooLarge=response();
    await proxy(d1req(path,'x'.repeat(path.endsWith('/finish')?98305:4097)),tooLarge,
        {env,fetchImpl:()=>assert.fail('oversize fetched')});
    assert.equal(tooLarge.statusCode,413);
  }
  for (const path of ['d1/./webauthn/enroll/begin','d1/webauthn/./assert/finish']) {
    const r=response();
    await proxy(d1req(path),r,{env,fetchImpl:()=>assert.fail('alias fetched')});
    assert.equal(r.statusCode,403);
  }
});
