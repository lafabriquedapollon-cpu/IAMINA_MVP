// D30: online-only Web bootstrap, including existing hosted cleanup.
// Synthetic VM only: no browser, network, account or patient storage.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(
  new URL('../frontend/web/flutter_bootstrap.js', import.meta.url),
  'utf8',
).replaceAll('{{flutter_js}}', '').replaceAll('{{flutter_build_config}}', '');

async function runCase(hostname, available = true, reject = false) {
  const origin = 'https://' + hostname;
  const state = {loads:0, registrations:0, updates:0, fetches:0,
    registrationQueries:0, cacheQueries:0, unregistered:[], deleted:[], warnings:[]};
  const sw = {
    register() { state.registrations++; throw Error('registration forbidden'); },
    async getRegistrations() {
      state.registrationQueries++;
      if (reject) throw Error('synthetic unavailable registrations');
      return [
        {scope:origin+'/', unregister:async()=>{state.unregistered.push('own');}},
        {scope:'https://other.example.invalid/', unregister:async()=>{state.unregistered.push('foreign');}},
      ];
    },
  };
  const context = {
    _flutter:{loader:{load(){state.loads++;}}},
    window:{location:{hostname,origin}},
    navigator:available?{serviceWorker:sw}:{},
    fetch:async()=>{state.fetches++;throw Error('network forbidden');},
    caches:{
      async keys(){state.cacheQueries++;if(reject)throw Error('synthetic unavailable caches');return ['iamina-app-shell-test','unrelated-cache'];},
      async delete(name){state.deleted.push(name);return true;},
    },
    console:{warn(...args){state.warnings.push(args.join(' '));}},
    Promise,
  };
  vm.runInNewContext(source,context,{filename:'flutter_bootstrap.js'});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(state.loads,1);
  assert.equal(state.registrations,0);
  assert.equal(state.fetches,0);
  return state;
}

for(const host of ['localhost','iamina.example.invalid','other.vercel.app']){
  const r=await runCase(host);
  assert.equal(r.registrationQueries,0);
  assert.equal(r.cacheQueries,0);
  assert.deepEqual(r.unregistered,[]);
  assert.deepEqual(r.deleted,[]);
}
for(const host of ['iamina-review.vercel.app','iamina-review-preview.vercel.app']){
  const r=await runCase(host);
  assert.equal(r.registrationQueries,1);
  assert.equal(r.cacheQueries,1);
  assert.deepEqual(r.unregistered,['own']);
  assert.deepEqual(r.deleted,['iamina-app-shell-test']);
}
const unavailable=await runCase('iamina-review.vercel.app',false);
assert.equal(unavailable.registrationQueries,0);
assert.equal(unavailable.cacheQueries,0);
const failed=await runCase('iamina-review.vercel.app',true,true);
assert.equal(failed.warnings.length,2);
assert.deepEqual(failed.unregistered,[]);
assert.deepEqual(failed.deleted,[]);
console.log('D30 Web online-only bootstrap PASS 7/7');
