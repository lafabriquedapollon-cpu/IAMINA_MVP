"""B2-A actual application local-first admission and save/reload (not full FUE)."""
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import struct
import threading
import traceback
from functools import partial
from urllib.parse import urlsplit, unquote

from playwright.sync_api import sync_playwright

ROOT = (Path(os.environ["RUNNER_TEMP"]) / "d10-b2-actual-web").resolve()
PROOF = Path(os.environ["RUNNER_TEMP"]) / "d10-b2-actual-proof"
PROOF.mkdir(exist_ok=True)
SHA = os.environ["EXPECTED_SHA"]
LANG = os.environ.get("D10_LANG", "en")
WIDTH = int(os.environ.get("D10_WIDTH", "390"))
HEIGHT = int(os.environ.get("D10_HEIGHT", "844"))
assert LANG in ("en", "fr", "ar")
assert (WIDTH, HEIGHT) in ((390,844),(768,1024),(1440,1000))
LANG_LABEL = {"en":"English","fr":"Français","ar":"العربية"}[LANG]
COUNTRY_LABEL = {"en":"Morocco","fr":"Maroc","ar":"المغرب"}[LANG]
COUNTRY_SEARCH = {"en":"Search for a country","fr":"Rechercher un pays","ar":"ابحث عن بلد"}[LANG]
START_LABEL = {"en":"Start","fr":"Commencer","ar":"ابدأ"}[LANG]
FOOD_QUERY = {"en":"egg","fr":"oeuf","ar":"بيض"}[LANG]
DIRECTION = "rtl" if LANG == "ar" else "ltr"
LIFECYCLE = os.environ.get("D10_LIFECYCLE","0") == "1"
assert not LIFECYCLE or (LANG,WIDTH,HEIGHT)==("fr",390,844)
HABITS = os.environ.get("D10_HABITS","0") == "1"
assert not HABITS or LIFECYCLE
ENGINE = os.environ.get("D10_ENGINE","chromium")
KEYBOARD = os.environ.get("D10_KEYBOARD","0") == "1"
COUNTRY_KEYBOARD = os.environ.get("D10_COUNTRY_KEYBOARD","0") == "1"
assert ENGINE in ("chromium","webkit")
assert not KEYBOARD or (HABITS and ENGINE=="chromium")
assert not COUNTRY_KEYBOARD or (not LIFECYCLE and not HABITS and ENGINE=="chromium" and LANG=="fr")
assert ENGINE!="webkit" or (not LIFECYCLE and not HABITS and not KEYBOARD and not COUNTRY_KEYBOARD)
receipt = {"sha": SHA, "base": "49df72ad1c61c1fa0ff8696ba5ed505164d7bd9c",
           "kind": "actual application boot + real local enrollment/lock, Chromium",
           "locale": LANG, "viewport": [WIDTH,HEIGHT], "steps": [], "frames": [],
           "blocked": [], "pageErrors": [], "verdict": "FAIL",
           "remoteAccount": "NOT_RUN", "editDelete": "NOT_RUN",
           "webkit": "NOT_RUN", "nonemptyHabits": "NOT_RUN", "fullFUE": "NOT_RUN"}

class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

server = http.server.ThreadingHTTPServer(("127.0.0.1",0), partial(Handler,directory=str(ROOT)))
threading.Thread(target=server.serve_forever,daemon=True).start()
origin = f"http://localhost:{server.server_port}"

try:
    with sync_playwright() as pw:
        browser = (pw.chromium if ENGINE=="chromium" else pw.webkit).launch(headless=True)
        receipt["engine"]=ENGINE
        receipt["browserVersion"]=browser.version
        receipt["kind"]="actual local application; "+ENGINE
        ctx = browser.new_context(viewport={"width":WIDTH,"height":HEIGHT},
                                  locale={"en":"en-US","fr":"fr-FR","ar":"ar-MA"}[LANG],device_scale_factor=1,
                                  service_workers="block",accept_downloads=False)
        page = ctx.new_page()
        page.on("pageerror",lambda _: receipt["pageErrors"].append("uncaught browser error"))
        page.on("websocket",lambda _: receipt["blocked"].append({"type":"websocket"}))
        def guard(route):
            req=route.request
            u=urlsplit(req.url)
            dest=(ROOT/unquote(u.path).lstrip("/")).resolve()
            if ((u.scheme,u.netloc)==("http",urlsplit(origin).netloc)
                and req.method=="GET" and dest.is_relative_to(ROOT)
                and (dest==ROOT or dest.is_file())) or req.url.startswith(("data:","blob:")):
                route.continue_()
            else:
                receipt["blocked"].append({"host":u.hostname,"path":u.path,"method":req.method})
                route.abort()
        ctx.route("**/*",guard)
        if ENGINE=="chromium":
            cdp=ctx.new_cdp_session(page)
            cdp.send("WebAuthn.enable",{"enableUI":False})
            auth=cdp.send("WebAuthn.addVirtualAuthenticator",{"options":{
                "protocol":"ctap2","transport":"internal","hasResidentKey":True,
                "hasUserVerification":True,"isUserVerified":True,"automaticPresenceSimulation":True
            }})["authenticatorId"]
        def observe():
            return page.evaluate("JSON.parse(d10ActualRead())")
        def wait(expr,timeout=30000):
            page.wait_for_function("()=>{if(typeof d10ActualRead!=='function')return false;const s=JSON.parse(d10ActualRead());return ("+expr+");}",timeout=timeout)
        def stage(name):
            receipt["currentStage"]=name
            print("B2-A",name,flush=True)
        def pass_step(name):
            s=observe()
            assert s["errors"]==0 and not receipt["pageErrors"] and not receipt["blocked"],receipt
            receipt["steps"].append({"name":name,"state":s})
        def semantics():
            page.wait_for_selector("flutter-view, flt-glass-pane",timeout=90000)
            placeholder=page.locator("flt-semantics-placeholder")
            if placeholder.count():
                placeholder.first.evaluate("(el)=>el.click()")
        def click_role(role,name,exact=False):
            page.get_by_role(role,name=name,exact=exact).first.click(timeout=25000)
        def navigate(path):
            # A real browser route transition; no router or controller calls.
            page.goto(origin+"/#"+path,wait_until="domcontentloaded",timeout=60000)
        def click_key(key,footer=False):
            wait("!!s.keys?.["+json.dumps(key)+"]?.length")
            for _ in range(30):
                s=observe()
                rows=s["keys"].get(key,[])
                if len(rows)!=1:
                    page.wait_for_timeout(120)
                    continue
                r=rows[0]
                x,y=r["x"]+r["w"]/2,r["y"]+r["h"]/2
                if (0<x<WIDTH and (8 if footer else 80)<y<(HEIGHT-8 if footer else HEIGHT-164)
                    and r.get("enabled",True) and r["w"]>0 and r["h"]>0):
                    page.mouse.click(x,y)
                    return
                # Use target column when wide; preserve proven mobile scroll lane.
                scroll_x = 365 if WIDTH == 390 else max(24,min(WIDTH-24,x))
                page.mouse.move(scroll_x,HEIGHT//2)
                page.mouse.wheel(0,max(-420,min(420,y-(HEIGHT//2-12))))
                page.wait_for_timeout(160)
            raise AssertionError(("actual control not reachable",key,observe()))
        def input_key(key,value):
            click_key(key)
            page.keyboard.press("ControlOrMeta+a")
            if value.isascii():
                page.keyboard.type(value,delay=55)
            else:
                page.keyboard.insert_text(value)
        def is_focused(key):
            rows=observe()["keys"].get(key,[])
            return len(rows)==1 and rows[0].get("keyboardFocused",False)
        def tab_to(key):
            # Bounded real keyboard traversal, never direct DOM/Flutter focus.
            trail=[]
            for attempt in range(80):
                page.keyboard.press("Tab")
                page.wait_for_timeout(100)
                state=observe()
                trail.append(sorted(k for k,rows in state["keys"].items()
                                    if any(r.get("keyboardFocused",False) for r in rows)))
                if is_focused(key):
                    receipt.setdefault("keyboardTraversal",[]).append({"target":key,"tabs":attempt+1,"trail":trail})
                    return
            receipt.setdefault("keyboardTraversal",[]).append({"target":key,"tabs":80,"trail":trail})
            raise AssertionError("keyboard could not reach "+key)
        def enter_glucose_112():
            # Real UI: settle geometry and confirm focus before one atomic
            # text insertion, then require the exact synthetic value.
            attempt={"stage":receipt["currentStage"]}
            receipt.setdefault("glucoseInputAttempts",[]).append(attempt)
            try:
                click_key("glucose-input")
                stable = None
                previous = None
                for _ in range(25):
                    rows = observe()["keys"].get("glucose-input",[])
                    if len(rows)==1:
                        row=rows[0]
                        rect=tuple(round(row[k],1) for k in ("x","y","w","h"))
                        x,y=row["x"]+row["w"]/2,row["y"]+row["h"]/2
                        if rect==previous and 0<x<WIDTH and 80<y<HEIGHT-164:
                            stable=row
                            break
                        previous=rect
                    page.wait_for_timeout(140)
                assert stable is not None,"glucose field geometry not stable"
                attempt["beforeFocus"]=stable
                for _ in range(3):
                    if is_focused("glucose-input"):
                        break
                    click_key("glucose-input")
                    try:
                        wait("s.keys['glucose-input']?.[0]?.keyboardFocused===true",timeout=2000)
                        break
                    except Exception:
                        continue
                if not is_focused("glucose-input"):
                    tab_to("glucose-input")
                wait("s.keys['glucose-input']?.[0]?.keyboardFocused===true")
                attempt["focused"]=observe()["keys"]["glucose-input"]
                page.keyboard.press("ControlOrMeta+a")
                page.keyboard.insert_text("112")
                wait("s.keys['glucose-input']?.[0]?.text==='112'&&s.keys['save-log-button']?.[0]?.enabled")
                attempt["afterInput"]=observe()["keys"]["glucose-input"]
            except Exception:
                attempt["failure"]=observe()
                receipt["glucoseInputFailure"]=attempt["failure"]
                page.screenshot(path=str(PROOF/"diagnostic-glucose-input-failure.png"),
                                animations="disabled",timeout=15000)
                raise
        def capture(name):
            # Exact PNG and observation, not a visual score.
            s=observe()
            png=page.screenshot(animations="disabled",timeout=15000)
            assert png[:8]==b"\x89PNG\r\n\x1a\n"
            assert struct.unpack(">II",png[16:24])==(WIDTH,HEIGHT)
            file=name+".png"
            (PROOF/file).write_bytes(png)
            receipt["frames"].append({"file":file,"sha256":hashlib.sha256(png).hexdigest(),
                                      "state":s,"route":urlsplit(page.url).fragment})
        def records():
            return page.evaluate("async()=>JSON.parse(await d10ActualRecords())")
        stage("fresh_guest")
        page.goto(origin,wait_until="domcontentloaded",timeout=60000)
        semantics()
        wait("s.ready&&!s.authenticated&&!s.localAdmitted&&!s.audit&&!s.remote")
        assert records()=={"denied":True}
        capture("01-guest")
        pass_step("fresh_guest")
        if ENGINE=="webkit":
            # Native platform capability only; no CDP, fake credential,
            # skip-lock action, fixture or injected authentication.
            stage("webkit_guest_protected_route")
            navigate("/ajouter")
            page.wait_for_url(re.compile("/login"),timeout=30000)
            wait("s.ready&&!s.authenticated&&!s.localAdmitted&&!s.audit&&!s.remote")
            assert records()=={"denied":True}
            capture("02-webkit-guest-denied")
            pass_step("webkit_guest_protected_route")
            stage("webkit_local_enrollment_lock_gate")
            click_role("button",re.compile(r"Continue without an account|Continuer sans compte|المتابعة بدون حساب",re.I))
            wait("s.authenticated&&!s.remote&&!s.localAdmitted&&!!s.keys['app-lock-activate']")
            capability=page.evaluate("""async()=>({
              secureContext:window.isSecureContext,
              publicKeyCredential:typeof PublicKeyCredential!=="undefined",
              uvpa:typeof PublicKeyCredential!=="undefined"&&typeof PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable==="function"
                ? await PublicKeyCredential.isUserVerifyingPlatformAuthenticatorAvailable().catch(()=>false):false
            })""")
            receipt["webkitCapability"]=capability
            assert records()=={"denied":True}
            if not capability["uvpa"]:
                wait("s.keys['app-lock-activate']?.[0]?.enabled===false")
            capture("03-webkit-lock-gate")
            pass_step("webkit_local_enrollment_lock_gate")
            stage("webkit_protected_route_requires_lock")
            navigate("/ajouter")
            page.wait_for_url(re.compile("/app-lock/setup"),timeout=30000)
            wait("s.authenticated&&!s.localAdmitted&&!s.configured&&!s.remote&&!!s.keys['app-lock-activate']")
            assert records()=={"denied":True}
            assert not observe()["keys"].get("meal-habits-card")
            capture("04-webkit-admission-denied")
            pass_step("webkit_protected_route_requires_lock")
            receipt["webkit"]="PRE_ADMISSION_PASS"
            receipt["webkitFullAdmission"]="NOT_RUN_NO_PLATFORM_AUTHENTICATOR_EXERCISED"
            assert len(receipt["steps"])==4 and len(receipt["frames"])==4
            receipt["verdict"]="PASS"
            ctx.close()
            browser.close()
            raise SystemExit(0)
        stage("local_enrollment_and_webauthn")
        click_role("button",re.compile(r"Continue without an account|Continuer sans compte|المتابعة بدون حساب",re.I))
        wait("s.authenticated&&!s.remote&&!s.localAdmitted&&!!s.keys['app-lock-activate']")
        assert records()=={"denied":True}
        click_role("button",re.compile(r"Enable secure lock|Activer le verrou sécurisé|تفعيل القفل الآمن",re.I))
        page.wait_for_url(re.compile("/onboarding"),timeout=40000)
        wait("s.localAdmitted&&s.configured&&s.unlocked&&!s.audit")
        creds=cdp.send("WebAuthn.getCredentials",{"authenticatorId":auth})["credentials"]
        assert len(creds)==1
        # Never export credential IDs, private keys, user handles or raw CDP result.
        receipt["virtualAuthenticator"]={"credentialCount":len(creds),"userVerification":True}
        del creds
        pass_step("local_enrollment_and_webauthn")
        stage("real_onboarding")
        click_role("checkbox",LANG_LABEL,True)
        country=page.get_by_role("textbox",name=COUNTRY_SEARCH,exact=True)
        if COUNTRY_KEYBOARD:
            # Independent diagnostic, after selecting the language. No
            # pointer fallback: failed keyboard search remains a RED result.
            try:
                tab_to("onboarding-country-search")
                wait("s.countryFocused===true")
                capture("02-country-keyboard-focus")
                page.keyboard.press("ControlOrMeta+a")
                page.keyboard.insert_text("Maroc")
                wait("s.countryQueryMatches===true")
                page.get_by_role("button",name=COUNTRY_LABEL,exact=True).wait_for(timeout=10000)
                capture("03-country-keyboard-query")
                # The previous receipt proves that typing populated the
                # query but Flutter focus was lost. The pinned DropdownMenu
                # excludes menu rows from focus; ArrowDown and submission
                # must be delivered to the actual EditableText.
                receipt["countryKeyboardAfterQuery"]=observe()
                if not observe()["countryFocused"]:
                    tab_to("onboarding-country-search")
                wait("s.countryFocused===true&&s.countryQueryMatches===true")
                receipt["countryKeyboardRefocused"]=observe()
                page.keyboard.press("ArrowDown")
                page.wait_for_timeout(200)
                wait("s.countryFocused===true&&s.countryQueryMatches===true")
                receipt["countryKeyboardBeforeEnter"]=observe()
                page.keyboard.press("Enter")
                wait("s.countryQueryMatches===true")
                receipt["countryKeyboardAfterEnter"]=observe()
                receipt["countryInput"]={"keyboardSearch":"PASS","keyboardSelectionAttempt":True}
                # Confirm the selection through the next actual onboarding
                # step, not merely the query text. No pointer country fallback.
                page.get_by_role("checkbox",name="mg/dL",exact=True).wait_for(timeout=15000)
            except Exception:
                receipt["countryKeyboardFailure"]=observe()
                page.screenshot(path=str(PROOF/"diagnostic-country-keyboard-failure.png"),
                                animations="disabled",timeout=15000)
                raise
        elif (LANG,WIDTH,HEIGHT)==("fr",390,844):
            # R2 evidence: click opens the actual menu but Flutter field
            # remains unfocused. Keep keyboard search as a separate RED
            # finding, and test the legitimate pointer-based country choice.
            receipt["countryInput"]={"keyboardSearch":"NOT_RUN_R2_RED",
                                     "method":"scroll_open_country_menu"}
            try:
                click_key("onboarding-country-search")
                option=page.get_by_role("button",name=COUNTRY_LABEL,exact=True)
                box=observe()["keys"]["onboarding-country-search"][0]
                menu_top=box["y"]+box["h"]
                menu_bottom=min(HEIGHT-12,menu_top+260)
                assert menu_bottom>menu_top+40
                menu_x=min(WIDTH-24,box["x"]+box["w"]*0.65)
                for attempt in range(60):
                    if option.count()==1:
                        target=option.bounding_box(timeout=1000)
                        if target and menu_top+4 < target["y"]+target["height"]/2 < menu_bottom-4:
                            receipt["countryInput"]["scrollSteps"]=attempt
                            break
                    page.mouse.move(menu_x,(menu_top+menu_bottom)/2)
                    page.mouse.wheel(0,220)
                    page.wait_for_timeout(160)
                else:
                    raise AssertionError("Maroc not reachable through visible country menu")
            except Exception:
                receipt["countryInputFailureState"]=observe()
                page.screenshot(path=str(PROOF/"diagnostic-country-failure.png"),
                                animations="disabled",timeout=15000)
                raise
        elif LANG in ("fr","en") and (WIDTH,HEIGHT)==(768,1024):
            # The tablet locator disappeared after clicking. Use the
            # actual Flutter field focus, already qualified by the mobile
            # country keyboard gate, rather than a transient semantics node.
            try:
                tab_to("onboarding-country-search")
                wait("s.countryFocused===true")
                receipt["countryTabletBeforeQuery"]=observe()
                page.keyboard.press("ControlOrMeta+a")
                page.keyboard.insert_text(COUNTRY_LABEL)
                try:
                    wait("s.countryQueryMatches===true",timeout=3000)
                    receipt["countryTabletInputMethod"]="atomic_text"
                except Exception:
                    # Preserve the failed first attempt; a Flutter focus flag
                    # alone does not prove that the browser text input is attached.
                    receipt["countryTabletFirstAttempt"]=observe()
                    page.screenshot(path=str(PROOF/"diagnostic-country-tablet-first-attempt.png"),
                                    animations="disabled",timeout=15000)
                    # A click can toggle an already-open DropdownMenu and
                    # retire its field focus. Reacquire through real Tab traversal.
                    if not observe()["countryFocused"]:
                        tab_to("onboarding-country-search")
                    wait("s.countryFocused===true",timeout=5000)
                    page.keyboard.press("ControlOrMeta+a")
                    page.keyboard.type(COUNTRY_LABEL,delay=120)
                    wait("s.countryQueryMatches===true",timeout=10000)
                    receipt["countryTabletInputMethod"]="keyboard_refocus_then_typing"
                receipt["countryTabletAfterQuery"]=observe()
                page.get_by_role("button",name=COUNTRY_LABEL,exact=True).wait_for(timeout=10000)
                receipt["countryInput"]={"method":"keyboard_query_explicit_option","queryVerified":True}
            except Exception:
                receipt["countryTabletFailure"]=observe()
                page.screenshot(path=str(PROOF/"diagnostic-country-tablet-failure.png"),
                                animations="disabled",timeout=15000)
                raise
        else:
            country.click(timeout=25000)
            if COUNTRY_LABEL.isascii():
                country.press_sequentially(COUNTRY_LABEL,delay=100)
            else:
                page.keyboard.insert_text(COUNTRY_LABEL)
        if not COUNTRY_KEYBOARD:
            click_role("button",COUNTRY_LABEL,True)
        if (LANG,WIDTH,HEIGHT)==("fr",390,844):
            wait("s.countryQueryMatches===true",timeout=10000)
            receipt["countryInput"]["selectedLabelMatches"]=True
        click_role("checkbox","mg/dL",True)
        click_role("button",START_LABEL,True)
        page.wait_for_url(re.compile("/dashboard"),timeout=45000)
        wait("s.localAdmitted&&!s.remote")
        assert records()=={"denied":False,"count":0,"allSynthetic112":True,"foods":[]}
        capture("02-dashboard")
        pass_step("real_onboarding")
        if COUNTRY_KEYBOARD:
            receipt["countryInput"]["onboardingCompleted"]=True
            assert len(receipt["steps"])==3 and len(receipt["frames"])==4
            receipt["verdict"]="PASS"
            ctx.close()
            browser.close()
            raise SystemExit(0)
        stage("actual_add_log_initial_off")
        navigate("/ajouter")
        wait("s.localAdmitted&&!!s.keys['glucose-input']&&!!s.keys['add-meal-button']")
        click_key("add-meal-button")
        wait("s.panelAdmitted&&s.scopeMatches&&s.phase==='off'&&s.photoAllowed===false&&!!s.keys['meal-habits-action']?.[0]?.enabled")
        state=observe()
        assert state["selected"]==[] and state["locale"]==LANG and state["direction"]==DIRECTION, state
        column=state["keys"]["add-log-responsive-column"]
        assert len(column)==1 and 0<column[0]["w"]<=WIDTH+1 and column[0]["x"]>=-1, column
        assert column[0]["x"]+column[0]["w"]<=WIDTH+1,column
        if WIDTH==768: assert column[0]["w"]<=641,column
        if WIDTH==1440: assert column[0]["w"]<=1121,column
        capture("03-off")
        pass_step("actual_add_log_initial_off")
        stage("explicit_opt_in_and_stop")
        click_key("meal-habits-action")
        wait("s.phase==='on'&&!!s.keys['meal-habits-empty']&&s.selected.length===0")
        capture("04-on-empty")
        click_key("meal-habits-action")
        wait("s.phase==='off'&&!!s.keys['meal-habits-action']?.[0]?.enabled&&!s.keys['meal-habits-heading']")
        pass_step("explicit_opt_in_and_stop")
        stage("manual_search_favorite_and_declared_selection")
        input_key("meal-food-search",FOOD_QUERY)
        wait("!!s.keys['meal-search-egg']&&s.keys['meal-favorite-egg']?.[0]?.enabled")
        click_key("meal-favorite-egg")
        wait("s.keys['meal-favorite-egg']?.[0]?.enabled")
        assert observe()["selected"]==[]
        click_key("meal-food-search-clear")
        wait("!!s.keys['meal-favorite-row-egg']&&s.selected.length===0")
        click_key("meal-favorite-row-egg")
        wait("JSON.stringify(s.selected)==='[\"egg\"]'&&!!s.keys['meal-selected-egg']")
        capture("05-declared-egg")
        pass_step("manual_search_favorite_and_declared_selection")
        stage("actual_save")
        enter_glucose_112()
        wait("s.keys['glucose-input']?.[0]?.text==='112'&&s.keys['save-log-button']?.[0]?.enabled")
        click_key("save-log-button",footer=True)
        wait("!!s.keys['post-save-receipt']")
        actual=records()
        assert actual=={"denied":False,"count":1,"allSynthetic112":True,"foods":[["egg"]]},actual
        receipt["savedRecord"]=actual
        capture("06-save-receipt")
        pass_step("actual_save")
        stage("physical_reload_locked_then_unlock")
        page.reload(wait_until="domcontentloaded",timeout=60000)
        semantics()
        wait("s.authenticated&&s.configured&&!s.unlocked&&!s.localAdmitted&&!!s.keys['app-lock-unlock']")
        assert records()=={"denied":True}
        capture("07-reload-locked")
        click_key("app-lock-unlock")
        wait("s.localAdmitted&&s.unlocked&&!s.remote")
        creds=cdp.send("WebAuthn.getCredentials",{"authenticatorId":auth})["credentials"]
        assert len(creds)==1 and creds[0]["signCount"]>0
        receipt["virtualAuthenticator"]["assertionCounterAdvanced"]=True
        del creds
        assert records()==actual
        pass_step("physical_reload_locked_then_unlock")
        stage("actual_add_log_return_off_and_persisted_favorite")
        navigate("/ajouter")
        wait("s.localAdmitted&&!!s.keys['add-meal-button']")
        click_key("add-meal-button")
        wait("s.panelAdmitted&&s.scopeMatches&&s.phase==='off'&&!!s.keys['meal-favorite-row-egg']&&s.selected.length===0")
        assert records()==actual and not observe()["keys"].get("meal-habits-heading")
        assert observe()["locale"]==LANG and observe()["direction"]==DIRECTION
        capture("08-return-off")
        pass_step("actual_add_log_return_off_and_persisted_favorite")
        assert len(receipt["steps"])==9 and len(receipt["frames"])==8
        if LIFECYCLE:
            # Fresh synthetic record was actually saved above. No DB seeding,
            # private ID extraction, or direct update/delete API.
            def lifecycle():
                return page.evaluate("async()=>JSON.parse(await d10ActualLifecycle())")
            # GoRouter 14.8.1 push() does not reflect the imperative route
            # in the browser URL by default. Require the actual editor and
            # its loaded reading, not an address-bar transition.
            def open_editor(expected):
                try:
                    click_key("journal-entry-details-chevron")
                    wait("s.localAdmitted&&s.keys['edit-glucose-input']?.length===1&&s.keys['edit-glucose-input'][0].synthetic"+expected+"===true")
                except Exception:
                    receipt["editorFailureState"]=observe()
                    page.screenshot(path=str(PROOF/"diagnostic-editor-failure.png"),
                                    animations="disabled",timeout=15000)
                    raise
            edited={"denied":False,"count":1,"synthetic118":True,"eggPreserved":True}
            stage("journal_open_and_edit")
            navigate("/journal")
            wait("s.localAdmitted&&!!s.keys['journal-entry-details-chevron']")
            open_editor("112")
            # Inspect stable geometry and the real Flutter editing focus
            # after the imperative route animation; no controller writes.
            try:
                page.wait_for_timeout(400)
                previous=None
                stable=False
                for _ in range(20):
                    rows=observe()["keys"].get("edit-glucose-input",[])
                    if len(rows)==1:
                        row=rows[0]
                        geometry=tuple(round(row[k],1) for k in ("x","y","w","h"))
                        if geometry==previous and row["w"]>0 and row["h"]>0:
                            stable=True
                            break
                        previous=geometry
                    page.wait_for_timeout(100)
                assert stable,"editor geometry did not stabilize"
                receipt["editInputBefore"]=observe()
                page.screenshot(path=str(PROOF/"diagnostic-edit-before.png"),
                                animations="disabled",timeout=15000)
                for attempt in range(3):
                    click_key("edit-glucose-input")
                    try:
                        wait("s.keys['edit-glucose-input']?.[0]?.focused===true",timeout=2000)
                        break
                    except Exception:
                        if attempt==2:
                            raise
                receipt["editInputFocused"]=observe()
                page.keyboard.press("ControlOrMeta+a")
                page.keyboard.insert_text("118")
                wait("s.keys['edit-glucose-input']?.[0]?.synthetic118===true")
                receipt["editInputAfter"]=observe()
            except Exception:
                receipt["editInputFailureState"]=observe()
                page.screenshot(path=str(PROOF/"diagnostic-edit-failure.png"),
                                animations="disabled",timeout=15000)
                raise
            capture("09-edit-before-save")
            click_key("save-edit-log-button",footer=True)
            page.wait_for_url(re.compile(r"/journal$"),timeout=30000)
            wait("s.localAdmitted&&!s.keys['edit-glucose-input']&&!!s.keys['journal-entry-details-chevron']")
            assert lifecycle()==edited,lifecycle()
            wait("s.journalFeedback.updated===true&&!s.journalFeedback.deleted")
            receipt["journalUpdateFeedback"]=observe()["journalFeedback"]
            capture("10-edited-journal")
            pass_step("journal_open_and_edit")
            stage("delete_cancel_preserves_record")
            open_editor("118")
            click_key("delete-edit-log-button",footer=True)
            page.get_by_text("Supprimer cette mesure ?",exact=True).wait_for(timeout=15000)
            capture("11-delete-confirmation")
            click_role("button","Annuler",True)
            page.get_by_text("Supprimer cette mesure ?",exact=True).wait_for(state="hidden",timeout=15000)
            wait("s.keys['edit-glucose-input']?.[0]?.synthetic118===true")
            assert lifecycle()==edited,lifecycle()
            assert not observe()["journalFeedback"]["deleted"]
            pass_step("delete_cancel_preserves_record")
            stage("delete_confirm_and_reload")
            click_key("delete-edit-log-button",footer=True)
            page.get_by_text("Supprimer cette mesure ?",exact=True).wait_for(timeout=15000)
            # Flutter Web does not expose a reliable nested ARIA dialog
            # locator here. Use the actual matching AlertDialog action's
            # read-only geometry, never the background delete button.
            try:
                previous=None
                for _ in range(30):
                    actions=observe()["deleteDialogActions"]
                    if len(actions)==1:
                        action=actions[0]
                        geometry=tuple(round(action[k],1) for k in ("x","y","w","h"))
                        x=action["x"]+action["w"]/2
                        y=action["y"]+action["h"]/2
                        if geometry==previous and action["w"]>0 and action["h"]>0 and 0<x<WIDTH and 0<y<HEIGHT:
                            assert lifecycle()==edited,lifecycle()
                            receipt["deleteConfirmationAction"]=action
                            page.screenshot(path=str(PROOF/"diagnostic-confirm-before.png"),
                                            animations="disabled",timeout=15000)
                            page.mouse.click(x,y)
                            break
                        previous=geometry
                    else:
                        previous=None
                    page.wait_for_timeout(100)
                else:
                    raise AssertionError("unique visible delete dialog action not stable")
                page.get_by_text("Supprimer cette mesure ?",exact=True).wait_for(state="hidden",timeout=15000)
            except Exception:
                receipt["deleteConfirmationFailureState"]=observe()
                page.screenshot(path=str(PROOF/"diagnostic-confirm-failure.png"),
                                animations="disabled",timeout=15000)
                raise
            page.wait_for_url(re.compile(r"/journal$"),timeout=30000)
            wait("s.localAdmitted&&!s.keys['edit-glucose-input']&&!s.keys['journal-entry-details-chevron']")
            try:
                # Check persisted data before presentation, so a semantics
                # mismatch cannot conceal the result of the actual deletion.
                receipt["deleteDbAfter"]=records()
                assert records()=={"denied":False,"count":0,"allSynthetic112":True,"foods":[]},records()
                wait("s.journalFeedback.deleted===true&&!s.journalFeedback.updated")
                receipt["journalDeleteFeedback"]=observe()["journalFeedback"]
                # Observe the actual journal empty-state component and its
                # exact localized title rather than an unreliable DOM locator.
                for _ in range(20):
                    panels=observe()["journalEmptyPanels"]
                    if len(panels)==1:
                        panel=panels[0]
                        if (panel["w"]>0 and panel["h"]>0 and
                            0<panel["x"]+panel["w"]/2<WIDTH and
                            80<panel["y"]<HEIGHT-164 and
                            panel["y"]+min(panel["h"],80)<HEIGHT-80):
                            receipt["journalEmptyPanel"]=panel
                            break
                        page.mouse.move(WIDTH-25,HEIGHT//2)
                        page.mouse.wheel(0, min(420,max(-420,panel["y"]-150)))
                    else:
                        page.mouse.move(WIDTH-25,HEIGHT//2)
                        page.mouse.wheel(0,180)
                    page.wait_for_timeout(180)
                else:
                    raise AssertionError("actual localized empty journal panel not visible")
                assert not observe()["journalFeedback"]["updated"]
                capture("12-deleted-journal")
                page.reload(wait_until="domcontentloaded",timeout=60000)
                semantics()
                wait("s.authenticated&&s.configured&&!s.unlocked&&!s.localAdmitted&&!!s.keys['app-lock-unlock']")
                receipt["deleteReloadLocked"]=records()
                assert records()=={"denied":True} and lifecycle()=={"denied":True}
                click_key("app-lock-unlock")
                wait("s.localAdmitted&&s.unlocked&&!s.remote")
                receipt["deleteReloadUnlocked"]=records()
                assert records()=={"denied":False,"count":0,"allSynthetic112":True,"foods":[]},records()
            except Exception:
                receipt["postDeleteFailureState"]=observe()
                page.screenshot(path=str(PROOF/"diagnostic-post-delete-failure.png"),
                                animations="disabled",timeout=15000)
                raise
            receipt["editDelete"]="PASS"
            pass_step("delete_confirm_and_reload")
            assert len(receipt["steps"])==12 and len(receipt["frames"])==12
        if HABITS:
            # Actual application UI only. Derivation excludes the six newest
            # unique declared foods; keep rice/egg older and repeated, and egg
            # explicitly favorited. Three real records, no synthetic DB seed.
            def habitual_keys():
                return sorted(k for k in observe()["keys"]
                              if k.startswith("meal-habitual-add-"))
            def open_meal():
                if observe()["keys"].get("post-save-add-another"):
                    click_key("post-save-add-another",footer=True)
                    wait("!s.keys['post-save-receipt']")
                else:
                    navigate("/ajouter")
                wait("s.localAdmitted&&!!s.keys['add-meal-button']")
                click_key("add-meal-button")
                wait("s.panelAdmitted&&s.scopeMatches&&s.phase==='off'&&s.selected.length===0&&!!s.keys['meal-habits-action']?.[0]?.enabled")
                assert not habitual_keys()
            def add_food(food_id,query,expected):
                input_key("meal-food-search",query)
                wait("!!s.keys["+json.dumps("meal-search-"+food_id)+"]")
                click_key("meal-search-"+food_id)
                wait("JSON.stringify([...s.selected].sort())==="+json.dumps(json.dumps(sorted(expected),separators=(",",":"))))
                # Selecting a food clears search in the real panel.
                wait("!s.keys['meal-food-search-clear']")
            def save_meal(expected,count):
                assert sorted(observe()["selected"])==sorted(expected)
                enter_glucose_112()
                wait("s.keys['glucose-input']?.[0]?.text==='112'&&s.keys['save-log-button']?.[0]?.enabled")
                click_key("save-log-button",footer=True)
                wait("!!s.keys['post-save-receipt']")
                saved=records()
                assert saved["denied"] is False and saved["count"]==count and saved["allSynthetic112"] and sorted(saved["foods"][0])==sorted(expected),saved
                return saved
            recent=[("apple","pomme"),("banana","banane"),("carrot","carotte"),
                    ("tomato","tomate"),("milk","lait"),("whole_grain_bread","pain complet")]
            old=["egg","rice"]
            recent_ids=[food_id for food_id,_ in recent]
            expected_records={"denied":False,"count":3,"allSynthetic112":True}
            def verify_history():
                history=records()
                assert all(history[k]==v for k,v in expected_records.items()),history
                assert [sorted(row) for row in history["foods"]]==[sorted(recent_ids),sorted(old),sorted(old)],history
                return history
            try:
                stage("habits_real_declared_history")
                for i in range(2):
                    open_meal()
                    wait("!!s.keys['meal-favorite-row-egg']")
                    click_key("meal-favorite-row-egg")
                    wait("JSON.stringify(s.selected)==='[\\\"egg\\\"]'")
                    add_food("rice","riz",old)
                    save_meal(old,i+1)
                open_meal()
                chosen=[]
                for food_id,query in recent:
                    chosen.append(food_id)
                    add_food(food_id,query,chosen)
                save_meal(recent_ids,3)
                receipt["habitsHistory"]=verify_history()
                capture("13-habits-history-saved")
                pass_step("habits_real_declared_history")
                stage("habits_off_with_history")
                open_meal()
                wait("!!s.keys['meal-favorite-row-egg']&&!s.keys['meal-habits-heading']")
                assert observe()["selected"]==[] and not habitual_keys()
                assert verify_history()==receipt["habitsHistory"]
                click_key("meal-habits-action")
                wait("s.phase==='on'&&!!s.keys['meal-habitual-add-rice']&&s.selected.length===0")
                assert habitual_keys()==["meal-habitual-add-rice"],observe()
                capture("14-habits-on-rice-only")
                pass_step("habits_off_with_history")
                stage("habits_explicit_select_and_stop")
                click_key("meal-habitual-add-rice")
                wait("s.phase==='on'&&JSON.stringify(s.selected)==='[\\\"rice\\\"]'&&!s.keys['meal-habitual-add-rice']")
                assert not habitual_keys() and verify_history()==receipt["habitsHistory"]
                capture("15-habits-explicit-rice")
                click_key("meal-habits-action")
                wait("s.phase==='off'&&!!s.keys['meal-habits-action']?.[0]?.enabled&&!s.keys['meal-habits-heading']")
                assert observe()["selected"]==["rice"] and not habitual_keys()
                assert verify_history()==receipt["habitsHistory"]
                capture("16-habits-stopped")
                pass_step("habits_explicit_select_and_stop")
                stage("habits_reload_locked_then_off")
                page.reload(wait_until="domcontentloaded",timeout=60000)
                semantics()
                wait("s.authenticated&&s.configured&&!s.unlocked&&!s.localAdmitted&&!!s.keys['app-lock-unlock']")
                assert records()=={"denied":True} and not habitual_keys()
                click_key("app-lock-unlock")
                wait("s.localAdmitted&&s.unlocked&&!s.remote")
                assert verify_history()==receipt["habitsHistory"]
                open_meal()
                wait("!!s.keys['meal-favorite-row-egg']&&!s.keys['meal-habits-heading']")
                assert observe()["selected"]==[] and not habitual_keys()
                capture("17-habits-reload-off")
                pass_step("habits_reload_locked_then_off")
                assert len(receipt["steps"])==16 and len(receipt["frames"])==17
                receipt["nonemptyHabits"]="PASS"
            except Exception:
                receipt["habitsFailureState"]=observe()
                receipt["habitsFailureRecords"]=records()
                page.screenshot(path=str(PROOF/"diagnostic-habits-failure.png"),
                                animations="disabled",timeout=15000)
                raise
        if KEYBOARD:
            try:
                stage("keyboard_habits_activation")
                tab_to("meal-habits-action")
                capture("18-keyboard-off-focus")
                page.keyboard.press("Shift+Tab")
                page.wait_for_timeout(150)
                assert not is_focused("meal-habits-action"),observe()
                page.keyboard.press("Tab")
                wait("s.keys['meal-habits-action']?.[0]?.keyboardFocused===true")
                page.keyboard.press("Enter")
                wait("s.phase==='on'&&!!s.keys['meal-habitual-add-rice']&&s.selected.length===0")
                assert habitual_keys()==["meal-habitual-add-rice"]
                capture("19-keyboard-on")
                pass_step("keyboard_habits_activation")
                stage("keyboard_habit_selection")
                tab_to("meal-habitual-add-rice")
                capture("20-keyboard-rice-focus")
                page.keyboard.press("Enter")
                wait("s.phase==='on'&&JSON.stringify(s.selected)==='[\\\"rice\\\"]'&&!s.keys['meal-habitual-add-rice']")
                assert verify_history()==receipt["habitsHistory"]
                pass_step("keyboard_habit_selection")
                stage("keyboard_habits_stop")
                tab_to("meal-habits-action")
                page.keyboard.press("Space")
                wait("s.phase==='off'&&!!s.keys['meal-habits-action']?.[0]?.enabled&&!s.keys['meal-habits-heading']")
                assert observe()["selected"]==["rice"] and not habitual_keys()
                assert verify_history()==receipt["habitsHistory"]
                capture("21-keyboard-off")
                pass_step("keyboard_habits_stop")
                assert len(receipt["steps"])==19 and len(receipt["frames"])==21
                receipt["keyboardHabits"]="PASS"
            except Exception:
                receipt["keyboardFailureState"]=observe()
                page.screenshot(path=str(PROOF/"diagnostic-keyboard-failure.png"),
                                animations="disabled",timeout=15000)
                raise
        receipt["verdict"]="PASS"
        ctx.close()
        browser.close()
except Exception:
    receipt["failure"]=traceback.format_exc()
    print(receipt["failure"],flush=True)
    raise
finally:
    (PROOF/"receipt.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
    server.shutdown()
