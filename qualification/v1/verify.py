import hashlib,json,os,sys,subprocess,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'qualification/v1'
H=lambda b: hashlib.sha256(b).hexdigest()
EXTRAS={'.github/workflows/v1-account-only.yml','qualification/v1/source.json','qualification/v1/verify.py','qualification/v1/fue.py'}
def require(ok,message):
    if not ok: raise SystemExit(message)
def source():
    expected=json.loads((BASE/'source.json').read_text(encoding='utf8'))
    paths={x['path']:x['sha256'] for x in expected}
    require(len(paths)==2233,'manifest cardinality')
    tracked=set(subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().rstrip(chr(0)).split(chr(0)))
    require(tracked==set(paths)|EXTRAS,'tracked file set differs')
    require(subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip()==os.environ['GITHUB_SHA'],'HEAD mismatch')
    for p,h in paths.items(): require(H((ROOT/p).read_bytes())==h,'source mismatch: '+p)
    for p in ('vercel.json','frontend/vercel.json','backend/vercel.json'):
        require(json.loads((ROOT/p).read_text())['git']['deploymentEnabled'] is False,'Git deployments not disabled: '+p)
    print('SOURCE PASS',len(paths))
def temp(): return Path(os.environ['RUNNER_TEMP'])
def pack():
    b=temp()/'account-web-r2'; a=temp()/'v1-build.zip'
    require('"useLocalCanvasKit":true' in (b/'flutter_bootstrap.js').read_text(),'local CanvasKit missing')
    files=sorted(p for p in b.rglob('*') if p.is_file())
    require(bool(files) and (b/'main.dart.js').is_file(),'build missing')
    with zipfile.ZipFile(a,'x',compression=zipfile.ZIP_DEFLATED) as z:
        for p in files:
            require(not p.is_symlink(),'symlink in build')
            z.write(p,p.relative_to(b).as_posix())
    digest=H(a.read_bytes())
    with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf8') as f: f.write('bundle_sha='+digest+'\n')
    print('BUNDLE',len(files),digest)
def unpack():
    a=temp()/'v1-build.zip'; b=temp()/'account-web-r2'
    require(H(a.read_bytes())==os.environ['EXPECTED_BUNDLE_SHA'],'artifact hash mismatch')
    b.mkdir(exist_ok=False)
    with zipfile.ZipFile(a) as z:
        seen=set()
        for e in z.infolist():
            p=e.filename
            require(not e.is_dir() and p and not p.startswith('/') and chr(92) not in p and ':' not in p and all(x not in ('','.','..') for x in p.split('/')) and p.casefold() not in seen,'invalid artifact path')
            require((e.external_attr>>16)&0o170000!=0o120000,'artifact symlink')
            seen.add(p.casefold()); dest=b.joinpath(*p.split('/')); dest.parent.mkdir(parents=True,exist_ok=True); dest.write_bytes(z.read(e))
    require('"useLocalCanvasKit":true' in (b/'flutter_bootstrap.js').read_text(),'local CanvasKit missing')
    require((b/'main.dart.js').is_file(),'missing main JS')
    (temp()/'reconstruction-r2-build.exit').write_text('0\n')
    print('UNPACK PASS',len(seen))
if __name__=='__main__':
    {'source':source,'pack':pack,'unpack':unpack}[sys.argv[1]]()
