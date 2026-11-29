"""Independent synthetic format oracle; no patient input or product download."""
import csv, hashlib, json, io, re, os, subprocess, threading, http.server, zipfile
from pathlib import Path
from functools import partial
from openpyxl import load_workbook
from playwright.sync_api import sync_playwright
root=Path(os.environ["D6_FORMAT_ROOT"])
proof=root/"proof"/"fixtures"
cases=json.loads((proof/"manifest.json").read_text())
assert len(cases)==36 and len({c["file"] for c in cases})==36
expected_owners={"alpha": [(40,180),(10,140),(1,100)],"beta":[(40,210),(10,170),(1,130)]}
from datetime import datetime,timedelta
end=datetime.fromisoformat("2026-11-29T12:00:00.000+00:00")
def iso(dt): return dt.isoformat(timespec="milliseconds").replace("+00:00","Z")
for c in cases:
    expected=[[iso(end-timedelta(days=d)),v] for d,v in expected_owners[c["owner"]] if d<=c["days"]]+[[iso(end-timedelta(hours=1)),None]]
    assert c["rows"]==expected and c["start"]==iso(end-timedelta(days=c["days"])) and c["end"]==iso(end)
    p=proof/c["file"];data=p.read_bytes()
    assert hashlib.sha256(data).hexdigest()==c["sha256"]
    if c["format"]=="csv":
        rows=list(csv.DictReader(io.StringIO(data.decode("utf-8"),newline="")))
        assert len(rows)==len(expected)+2 and all(r["fixture_scope"]=="synthetic_only" for r in rows)
        assert rows[0]["value"]==c["start"] and rows[1]["value"]==c["end"]
        assert [[r["label"], None if r["value"]=="not_available" else int(r["value"])] for r in rows[2:]]==expected
        assert all(r["unit"]=="mg/dL" and r["source"]=="synthetic_manual" for r in rows[2:])
    elif c["format"]=="xlsx":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert z.testzip() is None
            assert set(z.namelist())=={"[Content_Types].xml","_rels/.rels","xl/workbook.xml","xl/_rels/workbook.xml.rels","xl/worksheets/sheet1.xml"}
            assert all(b'TargetMode="External"' not in z.read(n) for n in z.namelist())
        wb=load_workbook(io.BytesIO(data),read_only=False,data_only=False)
        ws=wb["Synthetic"]
        assert ws["A1"].value=="SYNTHETIC ONLY - NOT A PATIENT REPORT"
        assert ws["B2"].value==c["start"] and ws["B3"].value==c["end"]
        assert ws.sheet_view.rightToLeft==(c["locale"]=="ar")
        assert [[ws.cell(i,1).value,ws.cell(i,2).value] for i in range(6,6+len(expected))]==expected
        assert all(cell.data_type!="f" for row in ws for cell in row)
        assert all(ws.cell(i,3).value=="synthetic_manual" for i in range(6,6+len(expected)))
        wb.close()
for owner in expected_owners:
    for locale in ["fr","ar"]:
        for days in [7,21,90]:
            subset=[c for c in cases if (c["owner"],c["locale"],c["days"])==(owner,locale,days)]
            assert {c["format"] for c in subset}=={"csv","xlsx","pdf"} and len({c["snapshot"] for c in subset})==1

handler=partial(http.server.SimpleHTTPRequestHandler,directory=str(root))
with http.server.ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        origin=f"http://127.0.0.1:{server.server_port}"
        with sync_playwright() as pw:
            browser=pw.chromium.launch()
            try:
                for c in (x for x in cases if x["format"]=="pdf"):
                    ctx=browser.new_context(service_workers="block")
                    blocked=[]
                    def guard(route):
                        if route.request.url.startswith(origin+"/") and route.request.method=="GET":route.continue_()
                        else:blocked.append(route.request.url);route.abort()
                    ctx.route("**/*",guard);page=ctx.new_page()
                    page.goto(origin+"/proof/fixtures/"+c["file"],wait_until="load")
                    page.evaluate("document.fonts.ready")
                    assert page.locator("html").get_attribute("dir")==("rtl" if c["locale"]=="ar" else "ltr")
                    assert page.evaluate("document.fonts.check(\"11pt \" + (document.documentElement.dir === 'rtl' ? 'NotoArabic' : 'Inter'))")
                    assert page.locator("tbody tr").count()==len(c["rows"])
                    for i,(at,v) in enumerate(c["rows"]):
                        cells=page.locator("tbody tr").nth(i).locator("td")
                        assert cells.nth(0).inner_text()==at
                        assert cells.nth(1).inner_text()==("N/A" if v is None else f"{v} mg/dL")
                    pdf=proof/(Path(c["file"]).stem+".pdf")
                    page.pdf(path=str(pdf),prefer_css_page_size=True,print_background=True,tagged=True)
                    assert pdf.read_bytes().startswith(b"%PDF-") and not blocked
                    extracted=subprocess.check_output(["pdftotext","-layout",str(pdf),"-"],text=True)
                    assert "N/A" in extracted and "mg/dL" in extracted
                    for at,v in c["rows"]:
                        assert at in extracted and (v is None or str(v) in extracted), (c["file"],at,extracted)
                    if c["locale"]=="ar":assert len(re.findall(r"[\u0600-\u06ff]",extracted))>20,extracted
                    else:assert "DONNÉES SYNTHÉTIQUES" in extracted,extracted
                    info=subprocess.check_output(["pdfinfo",str(pdf)],text=True)
                    assert re.search(r"Pages:\s+1\b",info),info
                    prefix=proof/(Path(c["file"]).stem+"-pdf")
                    subprocess.run(["pdftoppm","-f","1","-singlefile","-scale-to","1000","-png",str(pdf),str(prefix)],check=True)
                    c["pdfSha256"]=hashlib.sha256(pdf.read_bytes()).hexdigest()
                    ctx.close()
            finally:browser.close()
    finally:server.shutdown();thread.join()
(proof/"verified.json").write_text(json.dumps(cases,ensure_ascii=False,indent=2))
print("D6_FORMAT_FIXTURE_PASS csv=12/12 xlsx=12/12 pdf=12/12")
