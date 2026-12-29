"""Phase 5 genuine browser interaction (Selenium + Chromium; Firefox smoke
where driver available). Skips explicitly when a driver is unavailable."""
import os
import shutil
import subprocess
import sys
import time

import pytest

DECISION = bool(shutil.which("chromedriver"))
pytestmark = pytest.mark.skipif(not DECISION, reason="ChromeDriver not available")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    env = dict(os.environ)
    d = str(tmp_path_factory.mktemp("p5db"))
    env["LS_DB"] = os.path.join(d, "real.db")
    env["LS_DEMO_DB"] = os.path.join(d, "demo.db")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8801"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        import urllib.request
        for _ in range(60):
            try:
                urllib.request.urlopen("http://127.0.0.1:8801/healthz", timeout=2)
                break
            except Exception:
                time.sleep(0.5)
        yield "http://127.0.0.1:8801", d
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


@pytest.fixture(scope="module")
def driver(tmp_path_factory):
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    opts = Options()
    opts.binary_location = shutil.which("chromium") or "/usr/bin/chromium"
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--window-size=1366,768")
    dl = str(tmp_path_factory.mktemp("downloads"))
    opts.add_experimental_option("prefs", {"download.default_directory": dl,
                                           "download.prompt_for_download": False})
    drv = webdriver.Chrome(options=opts)
    try:
        drv.execute_cdp_cmd("Browser.setDownloadBehavior",
                            {"behavior": "allow", "downloadPath": dl, "eventsEnabled": True})
    except Exception:
        pass
    drv.implicitly_wait(8)
    yield drv, dl
    drv.quit()


def _wait(driver, needle, timeout=12):
    from selenium.webdriver.support.ui import WebDriverWait
    WebDriverWait(driver, timeout).until(lambda d: needle.lower() in d.page_source.lower())


def _click_text(driver, text):
    from selenium.webdriver.common.by import By
    el = driver.find_element(By.XPATH, f"//button[contains(.,'{text}')]")
    # Centre-scroll so the sticky topbar/tabs never cover the target (also
    # backed by CSS scroll-margin in the app).
    driver.execute_script("arguments[0].scrollIntoView({block:'center'})", el)
    el.click()


def test_browser_all_guided_journeys(server, driver):
    from selenium.webdriver.common.by import By
    base, _ = server
    drv, _dl = driver
    for jid in ("excessive_hours", "dismissed", "warning", "harassment",
                "contract_help", "grievance_raise", "ccma_prep"):
        drv.get(f"{base}/guided/journey/{jid}?perspective=employee")
        _wait(drv, "Progress")
        for _round in range(6):
            if "review your answers" in drv.page_source.lower():
                break
            # fill visible fields generically
            for el in drv.find_elements(By.XPATH, "//input[starts-with(@id,'q_') or starts-with(@id,'task') or starts-with(@id,'pay') or starts-with(@id,'f_')]"):
                try:
                    t = el.get_attribute("type") or "text"
                    if t == "date":
                        drv.execute_script(f"document.getElementById('{el.get_attribute('id')}').value='2026-03-01'")
                    elif t == "number":
                        el.send_keys("45")
                    elif t in ("text", "search", ""):
                        el.send_keys("synthetic test note")
                    elif t == "file":
                        pass
                except Exception:
                    pass
            for el in drv.find_elements(By.TAG_NAME, "select"):
                try:
                    drv.execute_script("arguments[0].selectedIndex=1", el)
                except Exception:
                    pass
            for el in drv.find_elements(By.TAG_NAME, "textarea"):
                try:
                    el.send_keys("synthetic test note")
                except Exception:
                    pass
            _click_text(drv, "Next")
            time.sleep(0.4)
        _wait(drv, "review your answers")
        _click_text(drv, "Run assessment")
        time.sleep(0.6)
        src = drv.page_source.lower()
        assert "still missing" in src or "safety" in src or "review" in src, jid


def test_browser_professional_lifecycle(server, driver, tmp_path):
    from selenium.webdriver.common.by import By
    base, _dbdir = server
    drv, dl = driver
    # Vault creation via UI
    drv.get(base + "/app/settings")
    _wait(drv, "Create vault")
    drv.find_element(By.ID, "new_password").send_keys("browser-test-pw")
    drv.find_element(By.ID, "confirm_password").send_keys("browser-test-pw")
    _click_text(drv, "Create vault")
    _wait(drv, "Professional dashboard")
    # Case creation (incident)
    drv.get(base + "/app/cases/new?kind=incident")
    drv.find_element(By.ID, "title").send_keys("Browser lateness case")
    drv.find_element(By.ID, "f_allegation").send_keys("Repeated late arrivals")
    _click_text(drv, "Create case")
    _wait(drv, "Browser lateness case")
    case_url = drv.current_url
    _click_text(drv, "Run assessment")
    _wait(drv, "Audit history")
    # Correct + reassess
    drv.refresh()
    ta = drv.find_element(By.ID, "employee_response")
    ta.clear()
    ta.send_keys("Bus disruption on those dates")
    _click_text(drv, "Save correction")
    _wait(drv, "Saved.")
    _click_text(drv, "Run assessment")
    _wait(drv, "2 assessment run")
    # Task add/complete/reopen
    drv.find_element(By.ID, "task_title").send_keys("Obtain roster export")
    _click_text(drv, "Add task")
    _wait(drv, "Obtain roster export")
    _click_text(drv, "Mark complete")
    _wait(drv, "completed")
    _click_text(drv, "Reopen")
    _wait(drv, "Obtain roster export")
    # Evidence upload
    ev_file = tmp_path / "note.txt"
    ev_file.write_text("Supervisor note: arrival 09:40 on 12 Mar 2026.")
    drv.find_element(By.ID, "file").send_keys(str(ev_file))
    _click_text(drv, "Upload")
    _wait(drv, "sha256")
    # Documents preview + DOCX download
    drv.get(base + "/app/documents")
    _click_text(drv, "Preview draft")
    _wait(drv, "Download .docx")
    before = set(os.listdir(dl))
    _click_text(drv, "Download .docx")
    new = set()
    for _i in range(80):
        new = set(os.listdir(dl)) - before
        if new:
            break
        if _i == 30:  # one retry click under load
            _click_text(drv, "Download .docx")
        time.sleep(0.5)
    assert any(f.endswith(".docx") for f in new), f"docx download missing; dl={os.listdir(dl)} url={drv.current_url} title={drv.title}"
    # Bundle export via reports
    drv.get(base + "/app/reports?case_id=" + case_url.rstrip("/").rsplit("/", 1)[-1])
    _wait(drv, "Bundle index preview")
    _click_text(drv, "Export selected bundle")
    for _ in range(40):
        files = [f for f in os.listdir(dl) if f.startswith("bundle")]
        if files:
            break
        time.sleep(0.5)
    assert files and b"bundle_sha256" in open(os.path.join(dl, files[0]), "rb").read()
    # Dashboard + lock + wrong password
    drv.get(base + "/app")
    _wait(drv, "supplied in scope")
    drv.get(base + "/app/settings")
    _click_text(drv, "Lock vault")
    _wait(drv, "locked")
    drv.get(base + "/app/cases")
    _wait(drv, "vault is locked")
    drv.get(base + "/app/settings")
    drv.find_element(By.ID, "password").send_keys("wrong-password")
    _click_text(drv, "Unlock vault")
    _wait(drv, "Could not unlock")
    # Demo isolation: demo cases exist there, not in real vault (locked page shows lock gate; check demo page)
    drv.get(base + "/app/cases?demo=1")
    _wait(drv, "Demo A")
    assert "Browser lateness case" not in drv.page_source


def test_browser_backup_tamper_rejected(server, driver, tmp_path):
    from selenium.webdriver.common.by import By
    base, _ = server
    drv, dl = driver
    # unlock with the password created in the lifecycle test (same server)
    drv.get(base + "/app/settings")
    time.sleep(0.5)
    pw = drv.find_elements(By.ID, "password")
    if pw:
        pw[0].send_keys("browser-test-pw")
        _click_text(drv, "Unlock vault")
        _wait(drv, "Professional dashboard")
    drv.get(base + "/app/settings")
    drv.find_element(By.ID, "backup_password").send_keys("backup-pw-123")
    before = set(os.listdir(dl))
    _click_text(drv, "Download encrypted backup")
    for _ in range(40):
        new = [f for f in set(os.listdir(dl)) - before if f.endswith(".enc")]
        if new:
            break
        time.sleep(0.5)
    assert new, "backup download missing"
    good = open(os.path.join(dl, new[0]), "rb").read()
    bad = bytearray(good)
    bad[-10] ^= 0xFF
    badfile = tmp_path / "tampered.enc"
    badfile.write_bytes(bytes(bad))
    drv.find_element(By.ID, "backup_file").send_keys(str(badfile))
    drv.find_element(By.ID, "restore_password").send_keys("backup-pw-123")
    _click_text(drv, "Validate restore file")
    _wait(drv, "Restore validation failed")


def test_browser_firefox_smoke(server):
    base, _ = server
    if not shutil.which("firefox"):
        pytest.skip("Firefox not available")
    try:
        from selenium import webdriver
        from selenium.webdriver.firefox.options import Options as FFOpts
        opts = FFOpts()
        opts.add_argument("--headless")
        drv = webdriver.Firefox(options=opts)
    except Exception as e:
        pytest.skip(f"Firefox driver unavailable: {type(e).__name__}")
    try:
        drv.get(base + "/guided")
        assert "What do you need to do" in drv.page_source
        drv.get(base + "/app?demo=1")
        assert "Professional dashboard" in drv.page_source
    finally:
        drv.quit()
