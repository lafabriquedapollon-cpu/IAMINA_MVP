'use strict';
// Test-only browser relay. HTTP intercepted, Django handles each actual route.
// No external networking, no product route, no persistent browser profile.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const readline=require('node:readline');
const {Readable}=require('node:stream');
const https=require('node:https');
const os=require('node:os');
const {spawnSync}=require('node:child_process');
const {X509Certificate,createHash}=require('node:crypto');
const proxy=require('../api/index.js');
const {chromium}=require(process.env.D1_PLAYWRIGHT_MODULE||'playwright');
const lines=readline.createInterface({input:process.stdin,crlfDelay:Infinity});
const next=lines[Symbol.asyncIterator]();
async function receive(){const r=await next.next();assert(!r.done);return JSON.parse(r.value);}
async function relay(v){process.stdout.write(JSON.stringify(v)+'\n');return receive();}
(async()=>{
  const fixture=await receive();
  const {origin,viaProxy,viaFlutter,password,emailA,emailB,bootOnly=false,control=false,locale='fr-MA'}=fixture;
  assert(['fr-MA','ar-MA'].includes(locale),'explicit supported CI locale');
  if(bootOnly)assert(viaFlutter&&viaProxy&&password===undefined&&emailA===undefined&&emailB===undefined);
  assert.equal(origin,viaProxy?'https://iamina-review-qa0000001.vercel.app':'https://iamina-web.example.invalid');
  // These are syntax-valid fixture strings only. fetchImpl never contacts them.
  const env={VERCEL_ENV:'preview',VERCEL_PROJECT_ID:'prj_AYaUi32KTDHak8I7dmdQpDrqd8SI',
    VERCEL_URL:new URL(origin).host,IAMINA_D1_WEB_ORIGIN:origin,
    IAMINA_D1_WEBAUTHN_HTTP_ENABLED:'1',
    IAMINA_REVIEW_PREVIEW_API_BASE_URL:'https://iamina-certified-qa0000001-achraf-benmoussa-s-projects.vercel.app'};
  async function throughProxy(req,u,h){
    const relative=u.pathname.slice('/api/v1/'.length);
    const raw=req.postData()??'';
    const input=Readable.from([Buffer.from(raw)]);
    input.method='POST';input.url='/api/index.js?forward='+relative;
    input.query={forward:relative};
    input.headers={...h,'x-vercel-oidc-token':'synthetic-ci-oidc'};
    const output={statusCode:200,headers:{},setHeader(k,v){this.headers[k.toLowerCase()]=v;},
      end(value){this.body=String(value??'');}};
    let forwarded=0;
    await proxy(input,output,{env,fetchImpl:async(target,opts)=>{
      forwarded++;
      assert.equal(target,env.IAMINA_REVIEW_PREVIEW_API_BASE_URL+u.pathname);
      assert.equal(opts.redirect,'manual');
      assert.equal(opts.headers.get('x-vercel-trusted-oidc-idp-token'),'synthetic-ci-oidc');
      assert.equal(opts.headers.get('x-vercel-oidc-token'),null);
      assert.equal(opts.headers.get('cookie'),null);
      assert.equal(opts.headers.get('authorization'),h.authorization??null);
      const proof=relative.startsWith('d1/');
      assert.equal(opts.headers.get('origin'),proof?origin:null);
      const chunks=[];
      if(proof){assert.equal(opts.headers.get('content-length'),String(Buffer.byteLength(raw)));chunks.push(opts.body);}
      else for await(const chunk of opts.body)chunks.push(chunk);
      const body=Buffer.concat(chunks).toString('utf8');
      assert.equal(body,raw);
      const r=await relay({path:u.pathname,origin:opts.headers.get('origin'),
        authorization:opts.headers.get('authorization'),body});
      return new Response(r.body,{status:r.status,headers:{'content-type':r.contentType,'cache-control':r.cacheControl}});
    }});
    assert.equal(forwarded,1);
    assert.equal(output.headers['cache-control'],'no-store');
    return {status:output.statusCode,body:output.body,contentType:output.headers['content-type'],cacheControl:output.headers['cache-control']};
  }
  const mod=fs.readFileSync(path.join(__dirname,'../web/d1_webauthn_http.mjs'),'utf8');
  // A real static HTTPS listener replaces asset interception in the Flutter
  // case. Pin only the ephemeral test certificate's SPKI; do not disable
  // certificate checks globally or connect to the public fixture hostname.
  const root=viaFlutter?fs.realpathSync(path.resolve(__dirname,control?'../build/d1-boot-control':'../build/web')):null;
  const seen=new Set();
  let server=null,certdir=null,browser=null;
  const host=new URL(origin).hostname;
  const args=['--disable-background-networking','--disable-sync','--no-first-run',
    '--no-default-browser-check','--no-proxy-server'];
  if(viaFlutter){
    assert.equal(host,'iamina-review-qa0000001.vercel.app');
    assert.equal(process.env.GITHUB_ACTIONS,'true');
    certdir=fs.mkdtempSync(path.join(os.tmpdir(),'d1-static-'));
    const keyfile=path.join(certdir,'key.pem'),certfile=path.join(certdir,'cert.pem');
    const made=spawnSync('openssl',['req','-x509','-newkey','rsa:2048','-nodes','-days','1',
      '-subj','/CN='+host,'-addext','subjectAltName=DNS:'+host,
      '-keyout',keyfile,'-out',certfile],{stdio:'ignore',timeout:10000});
    assert.equal(made.status,0,'ephemeral static certificate');
    const cert=fs.readFileSync(certfile);
    const pin=createHash('sha256').update(new X509Certificate(cert).publicKey.export({type:'spki',format:'der'})).digest('base64');
    const mime={'.js':'application/javascript','.mjs':'application/javascript',
      '.wasm':'application/wasm','.json':'application/json','.html':'text/html',
      '.ttf':'font/ttf','.otf':'font/otf','.png':'image/png','.svg':'image/svg+xml'};
    server=https.createServer({key:fs.readFileSync(keyfile),cert,minVersion:'TLSv1.2'},(req,res)=>{
      try{
        const u=new URL(req.url,origin);
        if(req.method!=='GET'||req.headers.host!==host||u.origin!==origin||
            u.pathname.startsWith('/api/')){res.writeHead(403);return res.end();}
        let body,type;
        if(u.pathname==='/'){
          type='text/html';
          body=Buffer.from('<!doctype html><html><head><base href="/"><meta charset="utf-8"><title>Native qualification</title></head><body><script src="/flutter_bootstrap.js" async></script></body></html>');
        }else if(u.pathname==='/d1_webauthn_http.mjs'){
          type='application/javascript';body=Buffer.from(mod);
        }else{
          const f=path.resolve(root,'.'+decodeURIComponent(u.pathname));
          if(!f.startsWith(root+path.sep)||!fs.existsSync(f)||!fs.statSync(f).isFile()){
            res.writeHead(404);return res.end();
          }
          const actual=fs.realpathSync(f);
          assert(actual.startsWith(root+path.sep));
          type=mime[path.extname(actual)]||'application/octet-stream';
          body=fs.readFileSync(actual);
        }
        seen.add(u.pathname);
        res.writeHead(200,{'Content-Type':type,'Content-Length':body.length,
          'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});
        res.end(body);
      }catch(_){res.writeHead(403);res.end();}
    });
    server.requestTimeout=10000;server.headersTimeout=10000;
    await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
    assert.equal(server.address().address,'127.0.0.1');
    args.push('--host-resolver-rules=MAP '+host+' 127.0.0.1:'+server.address().port+', MAP * ~NOTFOUND',
      '--ignore-certificate-errors-spki-list='+pin);
  }else args.push('--host-resolver-rules=MAP * ~NOTFOUND');
  browser=await chromium.launch({headless:true,args});
  let phase='browser_context';
  try{
    const ctx=await browser.newContext({serviceWorkers:'block',locale});
    let unexpected=0;
    const bootErrors=[];
    const paths=new Set(['/api/v1/auth/login','/api/v1/auth/logout',
      ...['enroll/begin','enroll/finish','assert/begin','assert/finish'].map(s=>'/api/v1/d1/webauthn/'+s)]);
    await ctx.route('**/*',async route=>{
      const req=route.request(),u=new URL(req.url());
      if(viaFlutter&&u.origin===origin&&req.method()==='GET'&&!u.pathname.startsWith('/api/')){
        // Static assets now traverse Chromium's normal HTTP stack.
        return route.continue();
      }
      if(req.url()===origin+'/')return route.fulfill({contentType:'text/html',body:'<!doctype html><title>Native route qualification</title>'});
      if(req.url()===origin+'/d1_webauthn_http.mjs')return route.fulfill({contentType:'text/javascript',body:mod});
      if(u.origin!==origin||u.search||!paths.has(u.pathname)||req.method()!=='POST'){
        unexpected++;
        if(viaFlutter)console.error('D1_FLUTTER_BLOCKED_RESOURCE '+(u.origin===origin?'same_origin':'foreign_origin')+' '+(u.pathname.endsWith('.wasm')?'wasm':u.pathname.endsWith('.js')?'js':u.pathname.endsWith('.ttf')?'font':'other'));
        return route.abort();
      }
      if(bootOnly){unexpected++;return route.abort();}
      const h=req.headers();
      assert.equal(h.origin,origin);assert.equal(h.cookie,undefined);
      if(u.pathname!=='/api/v1/auth/logout')assert.equal(h['content-type'],'application/json');
      const r=viaProxy?await throughProxy(req,u,h):await relay({path:u.pathname,origin:h.origin,
        authorization:h.authorization??null,body:req.postData()??''});
      return route.fulfill({status:r.status,contentType:r.contentType,
        headers:{'Cache-Control':r.cacheControl},body:r.body});
    });
    const page=await ctx.newPage(),cdp=await ctx.newCDPSession(page);
    // Attest actual Chromium language tags before any application script.
    const language=await page.evaluate(()=>({
      primary:navigator.language,
      languages:[...navigator.languages],
      canonical:[...navigator.languages].map(x=>new Intl.Locale(x).toString())
    }));
    assert.equal(language.primary,locale);
    assert(language.languages.length>0&&language.canonical.every(x=>typeof x==='string'));
    console.error('D1_BROWSER_LOCALE_PASS '+JSON.stringify(language));
    if(viaFlutter){
      page.on('pageerror',e=>{
        if(bootOnly){
          // No accounts, tokens or API requests exist in this mode.
          bootErrors.push(String(e.message));
          console.error('D1_FLUTTER_BOOT_EXCEPTION '+String(e.stack||e.message).slice(0,2500));
          return;
        }
        const m=String(e.message).toLowerCase();
        console.error('D1_FLUTTER_PAGEERROR '+(['wasm','canvas','webgl','fetch','network','null','script','syntax'].find(k=>m.includes(k))||'other'));
      });
      page.on('console',m=>{if(m.type()==='error')console.error('D1_FLUTTER_CONSOLE_ERROR'+(bootOnly?' '+m.text().slice(0,700):''));});
      if(bootOnly){
        page.on('response',r=>{if(r.status()>=400)console.error('D1_BOOT_HTTP '+r.status()+' '+new URL(r.url()).pathname.slice(0,180));});
        page.on('requestfailed',r=>console.error('D1_BOOT_FETCH_FAILED '+new URL(r.url()).pathname.slice(0,180)+' '+r.failure()?.errorText));
      }
    }
    if(!bootOnly){
    await cdp.send('WebAuthn.enable');
    await cdp.send('WebAuthn.addVirtualAuthenticator',{options:{protocol:'ctap2',
      transport:'internal',hasResidentKey:true,hasUserVerification:true,
      isUserVerified:true,automaticPresenceSimulation:true,hasPrf:true}});
    }
    phase='navigate';
    await page.goto(origin+'/',{waitUntil:'domcontentloaded'});
    if(viaFlutter){
      phase='flutter_boot';
      try{
        await page.waitForFunction(c=>c?window.d1FlutterControl==='ready':typeof window.d1RunNativeFlutter==='function',control,{timeout:bootOnly?25000:60000});
      }catch(e){
        const stage=await page.evaluate(()=>typeof window.d1FlutterStage==='string'?window.d1FlutterStage:'not_started');
        console.error('D1_FLUTTER_STATIC_OBSERVED '+JSON.stringify({root:seen.has('/'),bootstrap:seen.has('/flutter_bootstrap.js'),main:seen.has('/main.dart.js'),count:seen.size}));
        console.error('D1_FLUTTER_BOOT_STAGE '+(['not_started','entered','binding_ready','gate_refused','gate_pass','ready'].includes(stage)?stage:'unknown'));
        throw e;
      }
      assert(seen.has('/')&&seen.has('/flutter_bootstrap.js')&&seen.has('/main.dart.js'));
      console.error('D1_FLUTTER_STATIC_HTTPS_PASS '+seen.size+' local assets');
      console.error('D1_FLUTTER_BOOT_READY');
      if(bootOnly){
        assert.equal(bootErrors.length,0,'uncaught bootstrap exception');
        assert.equal(unexpected,0,'unexpected request');
        await page.waitForSelector('flutter-view, flt-glass-pane',{timeout:10000});
        console.log('D1_FLUTTER_BOOT_ONLY_PASS '+(control?'control':'native_entry')+' '+locale);
        return;
      }
      await page.evaluate(async()=>{
        const {createNativeWebAuthnProof}=await import('/d1_webauthn_http.mjs');
        window.d1FlutterNativeProof=async(action,token,password,pending)=>{
          const client=createNativeWebAuthnProof({origin:location.origin,isPending:pending});
          try{
            const r=await client[action](token,password);
            return JSON.stringify({proofVerified:r.proofVerified,admissionAuthorized:r.admissionAuthorized,
              credentialId:r.credentialId});
          }catch(_){return JSON.stringify({refused:true});}
        };
      });
      phase='flutter_auth_proof';
      const result=await page.evaluate(async f=>JSON.parse(await window.d1RunNativeFlutter(f.emailA,f.emailB,f.password)),fixture);
      console.error('D1_FLUTTER_RESULT_KEYS '+Object.keys(result).filter(k=>/^[a-zA-Z]+$/.test(k)).join(','));
      assert.deepEqual(result,{distinct:true,sameA:true,sameB:true,proof:true,revoked:true,logout:true,
        identityBound:true,localRetired:true,staleRefused:true,noAdmission:true});
    }else{
    const result=await page.evaluate(async ({origin,password,emailA,emailB})=>{
      const {createNativeWebAuthnProof}=await import('/d1_webauthn_http.mjs');
      const post=async(path,body,token)=>fetch(origin+path,{method:'POST',
        credentials:'omit',cache:'no-store',redirect:'error',
        headers:{'Content-Type':'application/json',...(token?{Authorization:'Bearer '+token}:{})},
        body:JSON.stringify(body)});
      const login=async email=>{
        const r=await post('/api/v1/auth/login',{email,password});
        if(r.status!==200)throw Error('login refused');
        return (await r.json()).access_token;
      };
      const a=await login(emailA),b=await login(emailB);
      const client=createNativeWebAuthnProof({origin,isPending:()=>true});
      const ea=await client.enroll(a,password);
      const eb=await client.enroll(b,password);
      const aa=await client.assert(a,password);
      // Start B's assertion and send its proof through the real B route
      // after logout A. No direct token or credential substitution.
      const logout=await post('/api/v1/auth/logout',{},a);
      let revoked=false;
      try{await client.assert(a,password);}catch(_){revoked=true;}
      const ab=await client.assert(b,password);
      // Repeat B assertion once to demonstrate the account remains usable.
      // The second B proof advances its DB counter; no vault grant exists.
      const again=await client.assert(b,password);
      return {distinct:ea.credentialId!==eb.credentialId,
        sameA:aa.credentialId===ea.credentialId,
        sameB:ab.credentialId===eb.credentialId&&again.credentialId===eb.credentialId,
        proof:[ea,eb,aa,ab,again].every(x=>x.proofVerified&&!x.admissionAuthorized),
        revoked,logout:logout.status===200};
    },fixture);
    assert.deepEqual(result,{distinct:true,sameA:true,sameB:true,proof:true,revoked:true,logout:true});
    }
    assert.equal(unexpected,0);
    process.stdout.write(JSON.stringify({done:true})+'\n');
  }catch(e){console.error('D1_NATIVE_BROWSER_FAILED_PHASE '+phase+' '+(e.name==='TimeoutError'?'timeout':'refused'));throw e;}
  finally{await browser.close();if(server){server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}if(certdir)fs.rmSync(certdir,{recursive:true,force:true});lines.close();}
})().catch(()=>{lines.close();process.exitCode=1;});
