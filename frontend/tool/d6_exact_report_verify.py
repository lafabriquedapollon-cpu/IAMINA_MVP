"""D6 exact synthetic artifacts, independent Fraction oracle and real PDF render."""
import csv, hashlib, io, json, os, re, subprocess, threading, http.server
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from functools import partial
from playwright.sync_api import sync_playwright
from PIL import Image
root=Path(os.environ["D6_EXACT_ROOT"])
out=root/"proof"/"fixtures"
manifest=json.loads((out/"manifest.json").read_text())
tokens=[("7.83","mmol/L"),("100","mg/dL"),("90.98","mg/dL"),
 ("3.89","mmol/L"),("30","mg/dL"),("54","mg/dL"),("70","mg/dL"),
 ("180","mg/dL"),("250","mg/dL"),("600","mg/dL"),("5.55","mmol/L"),("8.2","mmol/L")]
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def decimal(n):
    q,r=divmod(n.numerator,n.denominator);s=str(q)
    if not r:return s
    s+="."
    while r:
        d,r=divmod(r*10,n.denominator);s+=str(d)
        assert len(s)<80
    return s
def iso(at):return at.isoformat(timespec="milliseconds").replace("+00:00","Z")
start=datetime(2026,11,1,tzinfo=timezone.utc)
end=datetime(2026,11,30,tzinfo=timezone.utc)
generated=datetime(2026,12,1,tzinfo=timezone.utc)
def rows(n):
    return [(iso(start+timedelta(days=i+1,hours=8)),raw,unit,
      decimal(Fraction(raw)*(Fraction("18.01559") if unit=="mmol/L" else 1)))
      for i,(raw,unit) in enumerate(tokens[:n])]
assert len(manifest)==10 and len({x["file"] for x in manifest})==10
assert {x["file"] for x in manifest}=={f"{size}.{fmt}" for size in ("compact","dense") for fmt in ("csv","json")}|{f"{size}-{lang}.html" for size in ("compact","dense") for lang in ("fr","ar","en")}
for c in manifest:assert digest(out/c["file"])==c["sha256"]
for size,n in [("compact",3),("dense",12)]:
    expected=rows(n)
    period_end=expected[-1][0] if n==3 else iso(end)
    j=json.loads((out/f"{size}.json").read_text())
    assert j["fixture_scope"]=="synthetic_only" and j["generated_at_utc"]==iso(generated)
    c=list(csv.DictReader(io.StringIO((out/f"{size}.csv").read_text())))
    fields=("label","value","unit","source")
    assert [{k:r[k] for k in fields} for r in c]==j["lines"]
    assert all(r["fixture_scope"]=="synthetic_only" for r in c)
    assert [(x["label"],x["value"]) for x in j["lines"][:2]]==[("period_start_utc",iso(start)),("period_end_utc",period_end)]
    assert len(j["lines"])==2+3*n
    for i,(at,raw,unit,canonical) in enumerate(expected):
        assert j["lines"][2+3*i:5+3*i]==[
          dict(label=at+":canonical",value=canonical,unit="mg/dL",source="user_entered"),
          dict(label=at+":original",value=raw,unit=unit,source="user_entered"),
          dict(label=at+":conversion_policy",value="glucose-molar-mass-v1",unit="version",source="user_entered")]
results=[]
handler=partial(http.server.SimpleHTTPRequestHandler,directory=str(root))
with http.server.ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        origin=f"http://127.0.0.1:{server.server_port}"
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            try:
                for size,n in [("compact",3),("dense",12)]:
                    for lang in ("fr","ar","en"):
                        stem=f"{size}-{lang}";ctx=browser.new_context(service_workers="block")
                        blocked=[]; errors=[]
                        def guard(route):
                            if route.request.method=="GET" and route.request.url.startswith(origin+"/"):
                                route.continue_()
                            else:blocked.append(route.request.url);route.abort()
                        ctx.route("**/*",guard)
                        page=ctx.new_page();page.on("pageerror",lambda error:errors.append(str(error)))
                        page.goto(origin+"/proof/fixtures/"+stem+".html",wait_until="load")
                        page.evaluate("document.fonts.ready")
                        assert page.locator("html").get_attribute("lang")==lang
                        assert page.locator("html").get_attribute("dir")==("rtl" if lang=="ar" else "ltr")
                        assert page.evaluate("document.fonts.check('11pt Inter') && (document.documentElement.dir!=='rtl' || document.fonts.check('11pt NotoArabic'))")
                        assert page.locator("tbody tr").count()==n
                        for i,(at,raw,unit,canonical) in enumerate(rows(n)):
                            cells=page.locator("tbody tr").nth(i).locator("td")
                            assert cells.nth(0).inner_text()==at
                            assert cells.nth(1).inner_text().splitlines()==[canonical+" mg/dL",raw+" "+unit]
                            assert "user_entered" in cells.nth(2).inner_text()
                            assert "glucose-molar-mass-v1" in cells.nth(2).inner_text()
                            assert cells.nth(1).get_attribute("dir")=="ltr"
                        assert page.evaluate("Array.from(document.querySelectorAll('td')).every(e=>e.scrollWidth<=e.clientWidth+1)")
                        pdf=out/(stem+".pdf")
                        page.pdf(path=str(pdf),prefer_css_page_size=True,print_background=True,tagged=True)
                        assert pdf.read_bytes().startswith(b"%PDF-") and not blocked and not errors
                        extracted=subprocess.check_output(["pdftotext","-layout",str(pdf),"-"],text=True)
                        for at,raw,unit,canonical in rows(n):
                            assert at in extracted and canonical+" mg/dL" in extracted and raw+" "+unit in extracted,(stem,at,extracted)
                        assert "user_entered" in extracted and "glucose-molar-mass-v1" in extracted
                        assert "12345678-1234" not in extracted
                        if lang=="ar":assert len(re.findall(r"[\u0600-\u06ff]",extracted))>20
                        else:assert ("DONNÉES SYNTHÉTIQUES" if lang=="fr" else "SYNTHETIC ONLY") in extracted
                        info=subprocess.check_output(["pdfinfo",str(pdf)],text=True)
                        count=int(re.search(r"Pages:\s+(\d+)",info)[1])
                        assert 1<=count<=3 and (n!=3 or count==1),info
                        prefix=out/(stem+"-page")
                        subprocess.run(["pdftoppm","-scale-to","1200","-png",str(pdf),str(prefix)],check=True)
                        images=sorted(out.glob(stem+"-page-*.png"))
                        assert len(images)==count
                        for im in images:
                            with Image.open(im) as image:assert any(a!=b for a,b in image.convert("RGB").getextrema())
                        results.append(dict(file=pdf.name,sha256=digest(pdf),pages=count,
                          rows=n,locale=lang,frames=[dict(file=i.name,sha256=digest(i)) for i in images],blocked=blocked,errors=errors))
                        ctx.close()
            finally:browser.close()
    finally:server.shutdown();thread.join()
(out/"verified.json").write_text(json.dumps({"head":os.environ["GITHUB_SHA"],"results":results},indent=2))
print("D6_EXACT_REPORT_PASS CSV=2 JSON=2 PDF=6; synthetic only")
