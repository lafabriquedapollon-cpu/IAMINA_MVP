"""Package synthetic browser probes only. Never open a listening server in CI."""
import hashlib
import json
import os
from pathlib import Path
import shutil

root=Path(os.environ["RUNNER_TEMP"])
out=root/"d22-device-packet"
out.mkdir(exist_ok=False)
boot="""(() => {
  const q=new URLSearchParams(location.search);
  const ar=q.get('lang')==='ar', large=q.get('scale')==='200';
  const deadline=Date.now()+30000;
  const fail=(e)=>{document.body.textContent='Diagnostic mount failed: '+String(e);};
  const timer=setInterval(()=>{
    if(typeof window.d4Mount==='function'){
      clearInterval(timer);
      Promise.resolve(window.d4Mount(ar,false,large,true)).catch(fail);
    }else if(Date.now()>deadline){clearInterval(timer);fail('timeout');}
  },100);
})();"""
for variant in ("before","after"):
    target=out/variant
    shutil.copytree(root/("d4-ac-"+variant),target,
                    ignore=shutil.ignore_patterns(".*", "flutter_service_worker.js",
                                                  "iamina_service_worker.js", "__pycache__"))
    bootstrap=target/"flutter_bootstrap.js"
    b=bootstrap.read_bytes()
    anchor=b"const IAMINA_HOSTED_REVIEW ="
    assert b.count(anchor)==1
    b=b.split(anchor)[0]+b"// D22 diagnostic only: no service worker registration.\n"
    assert b.count(b"_flutter.loader.load();")==1
    bootstrap.write_bytes(b)
    index=target/"index.html"
    s=index.read_text()
    anchor='  <meta charset="UTF-8">\n'
    assert s.count(anchor)==1
    s=s.replace(anchor,anchor+'  <meta name="viewport" content="width=device-width, initial-scale=1">\n')
    for line in ('  <meta name="mobile-web-app-capable" content="yes">\n',
                 '  <meta name="apple-mobile-web-app-capable" content="yes">\n',
                 '  <link rel="manifest" href="manifest.json">\n'):
        assert s.count(line)==1
        s=s.replace(line,"")
    assert s.count("</body>")==1
    index.write_text(s.replace("</body>",'<script src="d22-device-boot.js"></script></body>'))
    (target/"d22-device-boot.js").write_text(boot)
    # A diagnostic is not installed as a PWA.
    assert (target/"sqlite3.wasm").is_file(), "synthetic SQL fixture missing"
    assert (target/"main.dart.js").is_file(), "compiled app missing"

links=[]
for variant in ("before","after"):
    for lang in ("fr","ar"):
        for scale in (100,200):
            links.append(f'<li><a href="/{variant}/?lang={lang}&amp;scale={scale}">{variant.upper()} — {lang.upper()} {scale}%</a></li>')
(out/"index.html").write_text('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>D22 synthetic lab</title><style>body{font:18px system-ui;margin:24px}li{padding:12px}</style><h1>IAMINA D22 — laboratoire local</h1><p>Données synthétiques uniquement. Ne pas saisir de données personnelles ni enregistrer une mesure réelle.</p><ul>'+''.join(links)+'</ul>')
server='''"""Local synthetic test server. Default loopback; no upload or write route."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial
from pathlib import Path
import argparse
import ipaddress

p=argparse.ArgumentParser()
p.add_argument("--bind",default="127.0.0.1")
p.add_argument("--port",type=int,default=8765)
a=p.parse_args()
ip=ipaddress.ip_address(a.bind)
if not (ip.is_loopback or (ip.version==4 and any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16")))):
    p.error("Specify loopback or one private LAN IPv4 address, never 0.0.0.0 or a public IP.")
class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self' 'unsafe-inline' 'unsafe-eval' 'wasm-unsafe-eval' blob:; style-src 'self' 'unsafe-inline'; connect-src 'self' blob: data:; img-src 'self' blob: data:; font-src 'self' data:; manifest-src 'self'; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; form-action 'none'; frame-src 'none'")
        super().end_headers()
    def list_directory(self,path):
        self.send_error(403)
        return None
with ThreadingHTTPServer((a.bind,a.port),partial(Handler,directory=str(Path(__file__).resolve().parent))) as s:
    print(f"http://{a.bind}:{a.port}/ — synthetic only; Ctrl+C to stop",flush=True)
    s.serve_forever()
'''
(out/"serve_local.py").write_text(server)
(out/"README.txt").write_text("""IAMINA D22 — paquet de diagnostic privé, NON déployable en production.
1. Extraire l'archive dans un répertoire temporaire. Vérifier manifest.json.
2. Exécuter python serve_local.py : loopback uniquement.
3. Pour un iPhone sur le même réseau privé, après autorisation du propriétaire,
   arrêter le serveur puis le relancer avec --bind ADRESSE_IPV4_PRIVEE_DU_PC.
   Ouvrir uniquement l'adresse locale affichée dans Safari. Ne pas ouvrir de
   port Internet ni modifier les règles pare-feu sans autorisation.
4. Ouvrir les huit liens BEFORE/AFTER FR/AR 100/200. Capturer les états vide,
   saisie synthétique 126 et avertissement 69, sans appuyer sur Enregistrer.
   Noter iOS/Safari, orientation, échelle et résultats visibles. Arrêter le
   serveur après la recette. Les données sont synthétiques et en mémoire.
5. Ce test ne qualifie ni les sauvegardes ni le produit complet.
""")
proof=root/"d4-ac-browser-proof"
shutil.copytree(proof,out/"provenance",ignore=shutil.ignore_patterns(".*","__pycache__"))
entries={}
for f in sorted(out.rglob("*")):
    if f.is_file():
        entries[str(f.relative_to(out))]={"size":f.stat().st_size,"sha256":hashlib.sha256(f.read_bytes()).hexdigest()}
(out/"manifest.json").write_text(json.dumps({"base":os.environ["EXPECTED_SHA"],"donor":os.environ["GITHUB_SHA"],"qualifiedTouchDonor":"312bbbeb78cb7c8c5cd12bafc0d54c97e20e2086","packagingRevision":"touch-v2","files":entries},indent=2))
print("D22_DEVICE_PACKET",len(entries),"files")
