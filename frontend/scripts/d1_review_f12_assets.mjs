import {lstatSync, readdirSync, readFileSync, mkdirSync, writeFileSync} from 'node:fs';
import {resolve, join, dirname} from 'node:path';
import {createHash} from 'node:crypto';
const manifest = Object.freeze({
  "d1_release/d1_admission_store.mjs": {
    "bytes": 3830,
    "sha256": "995c356e348621d214351192043023b659e41bce728da592465dcf05d8fb5b2c"
  },
  "d1_release/d1_archive_candidate.mjs": {
    "bytes": 3218,
    "sha256": "7e656ce36ab328280c47ae7ffdb86c3f24ddb8c6a0223456b34f90ddb0bf605d"
  },
  "d1_release/d1_erasure_r2_evidence_web.mjs": {
    "bytes": 4139,
    "sha256": "7adc873a1e36350930338e5cdd494dd81f0012ea0b7c730e0d6922b04c8ca1fb"
  },
  "d1_release/d1_journal_business_payload_v1.mjs": {
    "bytes": 3956,
    "sha256": "cbfa7996d6f3331774a43d9389dec2347dacfd4fcc2cdf03a68288f5ace43fd7"
  },
  "d1_release/d1_patient_journal_codec.mjs": {
    "bytes": 27560,
    "sha256": "910618d9c434ec3be7dd5e390e6afcbbc349c2f6dd1938aa2a4ca6c95373cbc0"
  },
  "d1_release/d1_product_prf_native.mjs": {
    "bytes": 23144,
    "sha256": "05296058bc76efd21efeae0fd1377a51e3e317e4ece56ef7d78e2b2f834e227c"
  },
  "d1_release/d1_product_release_bootstrap.mjs": {
    "bytes": 12557,
    "sha256": "775410c3ac860a92bf07569d94caa1ee4fab8f77e46d49999cfca4136577adac"
  },
  "d1_release/d1_product_release_bridge.mjs": {
    "bytes": 34040,
    "sha256": "56165351487f7dfd86474d6525348279402e50593a4f8b4ac707aca70d55450f"
  },
  "d1_webauthn_http.mjs": {
    "bytes": 7515,
    "sha256": "84c23c635fc2fe15b36f4092a4abbf7f883b9cee732b2c1c47b98aaea65e16fd"
  },
  "iamina_app_lock.js": {
    "bytes": 11247,
    "sha256": "5d75fc8393723ef8f6b2ac1a7ea9eb55fd93bf5dddc75d5af13bf30e674080e5"
  }
});
const release = 'review_f13_readback_r1';
const root = resolve('build/web');
if (process.env.VERCEL_PROJECT_ID !== 'prj_AYaUi32KTDHak8I7dmdQpDrqd8SI' ||
    process.env.VERCEL_ENV !== 'production' ||
    process.env.IAMINA_D1_REGISTRATION_REVIEW_ENABLED !== '1' ||
    process.env.IAMINA_D1_PROTECTED_NATIVE_CONTINUATION_ENABLED !== '1') {
  throw Error('F13 protected Review build gate refused');
}
const sha = b => createHash('sha256').update(b).digest('hex');
const dir = p => { if (!lstatSync(p).isDirectory() || lstatSync(p).isSymbolicLink()) throw Error('F13 directory refused'); };
const read = p => { if (!lstatSync(p).isFile() || lstatSync(p).isSymbolicLink()) throw Error('F13 file refused'); return readFileSync(p); };
dir(root); dir(join(root,'d1_release'));
const expected = Object.keys(manifest).filter(x => x.startsWith('d1_release/')).map(x => x.slice(11)).sort();
if (JSON.stringify(readdirSync(join(root,'d1_release')).sort()) !== JSON.stringify(expected)) throw Error('F13 module inventory refused');
const files = Object.entries(manifest).map(([path, pin]) => {
  const bytes = read(join(root,path));
  if (bytes.length !== pin.bytes || sha(bytes) !== pin.sha256) throw Error('F13 asset pin refused');
  return [path,bytes,pin];
});
const indexPath = join(root,'index.html');
const original = read(indexPath).toString('utf8');
const substitutions = [
  ['<script src="iamina_app_lock.js"></script>', '<script src="review_f13_readback_r1/iamina_app_lock.js"></script>'],
  ["await import('./d1_release/d1_product_release_bootstrap.mjs');", "await import('./review_f13_readback_r1/d1_release/d1_product_release_bootstrap.mjs');"],
  ["flutter.src = 'flutter_bootstrap.js';", "flutter.src = 'flutter_bootstrap.js?review_build=F13_LOCAL_READBACK_R1';"]
];
function exact(s,a,b) {
  if (s.split(a).length !== 2 || s.includes(b)) throw Error('F13 index substitution refused');
  return s.replace(a,b);
}
let index = original;
for (const [a,b] of substitutions) index = exact(index,a,b);
let inverse = index;
for (const [a,b] of substitutions.slice().reverse()) inverse = exact(inverse,b,a);
if (inverse !== original) throw Error('F13 index inverse refused');
const target = join(root,release);
mkdirSync(target); mkdirSync(join(target,'d1_release'));
for (const [path,bytes,pin] of files) {
  const p = join(target,path);
  writeFileSync(p,bytes,{flag:'wx'});
  if (sha(read(p)) !== pin.sha256) throw Error('F13 asset readback refused');
}
writeFileSync(indexPath,index,{encoding:'utf8'});
if (read(indexPath).toString('utf8') !== index) throw Error('F13 index readback refused');
console.log('D1_REVIEW_F13_ASSET_GRAPH_VERIFIED count=10 version=F13_LOCAL_READBACK_R1');
