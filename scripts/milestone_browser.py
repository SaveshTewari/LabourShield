"""Serial local Selenium checks. Run from the snapshot root with a new output directory."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from selenium import webdriver
from selenium.webdriver.support.ui import WebDriverWait


def driver(engine, folder):
    if engine == "chrome":
        opts = webdriver.ChromeOptions()
        opts.binary_location = shutil.which("chromium")
        for option in ("--headless=new", "--disable-gpu", "--disable-background-networking",
                       "--proxy-server=http://127.0.0.1:1", "--proxy-bypass-list=localhost;127.0.0.1"):
            opts.add_argument(option)
        opts.add_experimental_option("prefs", {"download.default_directory": str(folder)})
        d = webdriver.Chrome(options=opts)
        d.execute_cdp_cmd("Emulation.setDeviceMetricsOverride",
                          dict(width=1366, height=768, deviceScaleFactor=1, mobile=False))
    else:
        opts = webdriver.FirefoxOptions()
        opts.add_argument("-headless")
        for k, v in {"network.proxy.type": 1, "network.proxy.http": "127.0.0.1",
                     "network.proxy.http_port": 1, "network.proxy.no_proxies_on": "localhost,127.0.0.1",
                     "browser.download.folderList": 2, "browser.download.dir": str(folder),
                     "browser.download.alwaysOpenPanel": False,
                     "browser.helperApps.neverAsk.saveToDisk":
                     "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}.items():
            opts.set_preference(k, v)
        d = webdriver.Firefox(options=opts)
        for _ in range(2):
            x, y = d.execute_script("return [outerWidth-innerWidth,outerHeight-innerHeight]")
            d.set_window_size(1366+x, 768+y)
    return d


def exercise(engine, out, db):
    out.mkdir()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    base = "http://127.0.0.1:" + port
    failures = []

    def start():
        env = dict(os.environ, LS_DB=str(db / "vault.db"), LS_DEMO_DB=str(db / "demo.db"))
        proc = subprocess.Popen([sys.executable, "-B", "-m", "uvicorn", "app.main:app",
                                 "--host", "127.0.0.1", "--port", port, "--log-level", "error"], env=env)
        for _ in range(200):
            try:
                with urlopen(base + "/healthz", timeout=2):
                    return proc
            except OSError:
                time.sleep(.1)
        proc.terminate()
        raise RuntimeError("Startup failed")

    def check(name, passed):
        print(engine, "PASS" if passed else "FAIL", name, flush=True)
        if not passed:
            failures.append(name)

    with driver(engine, out) as d:
        js = d.execute_script
        print(engine, d.capabilities["browserVersion"], js("return [innerWidth,innerHeight]"))
        wait = WebDriverWait(d, 20)
        proc = start()

        def visit(path):
            d.get(base + path)

        def snap(name, selector="h1"):
            js("document.querySelector(arguments[0])?.scrollIntoView({block:'center'})", selector)
            d.save_screenshot(str(out / (name + ".png")))
            text = js("return document.body.innerText")
            (out / (name + ".txt")).write_text(text)
            return text

        def submit(sel="form", **values):
            old = d.find_element("tag name", "body").id
            js("""
                const form = document.querySelector(arguments[0]);
                for (const [k,v] of Object.entries(arguments[1])) {
                    const field = form.elements.namedItem(k);
                    if (!field) throw Error(k);
                    if (field.type === 'checkbox') field.checked = v === 'yes';
                    else field.value = v;
                }
                form.requestSubmit(form.querySelector('button[value="next"],button[value="assess"]') || undefined)
            """, sel, values)
            wait.until(lambda b: b.find_element("tag name", "body").id != old)

        correct = 'form[action*="/correct"]'
        assess = 'form[action*="/assess"]'
        try:
            cases = {}
            forum = dict(forum="ccma", referral_type="dismissal")
            disputed = dict(dismissal_date="2026-11-16", trigger_disputed="yes")
            service = dict(service_date="2026-11-17")
            for key, jid, steps, markers in [
                ("F01-harassment", "harassment", [dict(immediate_safety="no"),
                 dict(grievance_category="harassment", description="Roster note 42"),
                 dict(complainant_ref="EMP-416", conflict="Line manager")],
                 ["GRV-HARASSMENT-ESCALATION", "GRV-CONFLICT-OF-INTEREST"]),
                ("F01-discrimination", "grievance_raise",
                 [dict(grievance_category="discrimination", description="Roster note 43"),
                  dict(outcome_wanted="Review"), dict(complainant_ref="EMP-417", conflict="Line manager")],
                 ["GRV-DISCRIMINATION-ESCALATION", "GRV-CONFLICT-OF-INTEREST"]),
                ("F02", "dismissed", [dict(dismissal_date="2026-11-16"),
                 dict(notified="yes", opportunity="no", representation="yes"),
                 dict(language="yes", investigation="yes", independent_dm="yes"),
                 dict(referral_type="dismissal", trigger_disputed="yes", **service)],
                 ["6 recorded, 1 unknown", "Recorded as NOT done"]),
                ("F03", "ccma_prep", [forum, disputed, service], ["The trigger/event date is disputed. Until"]),
                ("F04", "ccma_prep", [forum, dict(disputed, trigger_disputed=""), service],
                 ["disputed-trigger status is not recorded"]),
            ]:
                visit("/guided/journey/" + jid)
                for step in steps:
                    submit(**step)
                submit()
                result = snap(key + "-guided")
                submit()
                cases[key] = (d.current_url, markers)
                saved = snap(key + "-saved", "#tab-findings")
                check(key + " guided and saved", all(m in result and m in saved for m in markers)
                      and "2026-12-17" not in result + saved)
                if key == "F03":
                    snap("F07-service", "#tab-evidence")
                    check("F07 service unconfirmed", "Proof of service unconfirmed" in saved
                          and "☑ Locate service proof" not in saved)
            proc.terminate()
            proc.wait(10)
            proc = start()
            for key, (url, markers) in cases.items():
                d.get(url)
                reopened = snap(key + "-restart", "#tab-findings")
                submit(assess)
                rerun = snap(key + "-rerun", "#tab-findings")
                check(key + " restart and reassess", all(m in reopened and m in rerun for m in markers)
                      and "2 assessment run(s)" in rerun and "2026-12-17" not in rerun)
            for key, fields, expected in [
                ("F04-forum", dict(forum_question="unknown", event_date="2026-11-16"), "No deadline"),
                ("F04-no", dict(forum_question="ccma", event_date="2026-11-16",
                                disputed_trigger="no", **service), "2026-12-17"),
                ("F11", dict(forum_question="ccma", event_date="9999-12-30"), "supported date range"),
            ]:
                visit("/app/ccma?demo=1")
                submit(referral_type="dismissal", **fields)
                text = snap(key)
                check(key, expected in text and ("2026-12-17" in text) == (key == "F04-no"))
            for key, week, day, count in [("invalid", "4", "8", "2"), ("zero", "0", "0", "5"),
                                          ("inverse", "40", "6", "5"), ("valid", "40", "8", "5")]:
                visit("/app/pay?demo=1")
                submit(ordinary_hours_per_week=week, ordinary_hours_per_day=day, days_per_week=count,
                       pay_amount="120.91", pay_basis="weekly", worker_category="standard",
                       assessment_date="2026-06-15")
                text = snap("F05-" + key)
                check("F05 " + key, ("Ordinary hours are within" in text) == (key == "valid"))
                if key == "invalid":
                    check("V01", "R30.2275 is below" in text and "round" in text.lower())
            visit("/app/cases/new?demo=1&kind=pay")
            snap("V04", "#f_assessment_date")
            check("V04", not d.find_elements("name", "disputed_trigger"))
            visit("/app/cases?demo=1")
            links = {k: d.find_element("partial link text", "Demo " + k).get_attribute("href") for k in "ABCD"}
            d.get(links["C"])
            text = snap("F07", "#tab-evidence")
            check("F07 unknown", "Forum confirmed" not in text and "Forum" in text and "unknown" in text)
            d.get(links["D"])
            snap("V05", "#template")
            check("V05 options", set(js("return [...document.querySelector('#template').options].map(o=>o.value)"))
                  == {"grievance_acknowledgement", "grievance_escalation_note"})
            js("document.querySelector('#template').value='grievance_escalation_note';"
               "document.querySelector('#template').form.requestSubmit()")
            file = wait.until(lambda _: next(out.glob("*.docx"), None))
            wait.until(lambda _: file.stat().st_size > 0 and not list(out.glob("*.part")))
            with ZipFile(file) as z:
                check("V05 draft", "word/document.xml" in z.namelist())
            visit("/app/cases/new?demo=1&kind=contract")
            submit(title="Synthetic terms", contract_text="Hours: 40")
            contract = d.current_url
            for name, url, patch in [
                ("incident", links["A"], dict(employee_response="Synthetic reply")),
                ("pay", links["B"], dict(pay_amount="29.99", assessment_date="2026-06-15")),
                ("contract", contract, dict(contract_text="Hours: 35")),
                ("misconduct", cases["F02"][0], dict(opportunity_to_respond="yes")),
                ("grievance", links["D"], dict(category="discrimination", conflict_of_interest="Roster lead")),
                ("ccma", cases["F03"][0], dict(disputed_trigger="no")),
            ]:
                d.get(url)
                snap("F12-" + name, correct)
                fields = js("return [...document.querySelector(arguments[0]).elements].map(e=>e.name)", correct)
                if not set(patch) <= set(fields):
                    check("F12 " + name, False)
                    continue
                submit(correct, **patch)
                text = snap("F12-" + name + "-saved", correct)
                values = js("return Object.fromEntries(new FormData(document.querySelector(arguments[0])))", correct)
                submit(assess)
                updated = snap("F12-" + name + "-rerun", "#tab-findings")
                check("F12 " + name, "Saved." in text and patch.items() <= values.items()
                      and "assessment run(s)" in updated)
                if name in ("pay", "misconduct", "grievance", "ccma"):
                    marker = {"pay": "R29.99 is below", "misconduct": "6 recorded, 1 unknown",
                              "grievance": "GRV-DISCRIMINATION-ESCALATION", "ccma": "2026-12-17"}[name]
                    check("F12 reassess " + name, marker in updated.split("Audit history")[0])
            visit("/app/settings")
            pw = "synthetic-4499"
            submit('form[action$="/create"]', new_password=pw, confirm_password=pw)
            visit("/app")
            check("F08 empty", "No cases exist" in snap("F08-empty"))
            visit("/app/cases/new?kind=ccma")
            submit(title="Synthetic 4499", forum_question="unknown", referral_type="dismissal",
                   event_date="2026-11-16", **service)
            submit(assess)
            visit("/app")
            check("F08 populated", "Synthetic 4499" in snap("F08-populated"))
            visit("/app/settings")
            submit('form[action$="/lock"]')
            visit("/app")
            locked = snap("F08-locked")
            check("F08 locked", "locked" in locked and all(s not in locked for s in
                  ("Active cases", "No cases exist", "Synthetic 4499")))
            visit("/app/settings")
            submit('form[action$="/unlock"]', password=pw)
            visit("/app")
            check("F08 unlocked", "Synthetic 4499" in snap("F08-unlocked") and
                  js("return document.querySelector('.kpi .n').innerText") == "1")
        finally:
            proc.terminate()
            proc.wait(10)
    return failures


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    root.mkdir()
    errors = []
    for browser in ("chrome", "firefox"):
        with tempfile.TemporaryDirectory() as td:
            errors += exercise(browser, root / browser, Path(td))
    sys.exit(bool(errors))
