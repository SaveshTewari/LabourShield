"""Genuine browser interaction test (Selenium + system Chromium/ChromeDriver).
Skips explicitly if the driver is unavailable — never fakes a pass."""
import os
import shutil
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(
    not (shutil.which("chromedriver") and shutil.which("chromium") and shutil.which("chromium-browser") or shutil.which("chromedriver")),
    reason="ChromeDriver/Chromium not available")


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    env = dict(os.environ)
    d = str(tmp_path_factory.mktemp("browserdb"))
    env["LS_DB"] = os.path.join(d, "real.db")
    env["LS_DEMO_DB"] = os.path.join(d, "demo.db")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8799"],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        import urllib.request
        for _ in range(60):
            try:
                urllib.request.urlopen("http://127.0.0.1:8799/healthz", timeout=2)
                break
            except Exception:
                time.sleep(0.5)
        yield "http://127.0.0.1:8799"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


@pytest.fixture(scope="module")
def driver():
    from selenium import webdriver
    try:
        from selenium.webdriver.chrome.options import Options
    except ImportError:
        from selenium.webdriver.chromium.options import Options
    opts = Options()
    opts.binary_location = shutil.which("chromium") or shutil.which("chromium-browser") or "/usr/bin/chromium"
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--window-size=1366,768")
    drv = webdriver.Chrome(options=opts)
    yield drv
    drv.quit()


def _wait_text(driver, needle, timeout=10):
    from selenium.webdriver.support.ui import WebDriverWait
    WebDriverWait(driver, timeout).until(lambda d: needle.lower() in d.page_source.lower())


def test_browser_guided_underpaid_click_through(server, driver):
    from selenium.webdriver.common.by import By
    driver.get(server + "/guided/journey/underpaid?perspective=employee")
    assert "underpaid" in driver.title.lower() or "underpaid" in driver.page_source.lower()
    driver.find_element(By.ID, "q_pay_amount").send_keys("5800")
    driver.find_element(By.ID, "q_pay_basis").send_keys("monthly")
    driver.find_element(By.XPATH, "//button[contains(.,'Next')]").click()
    _wait_text(driver, "Which description best fits the work?")
    driver.find_element(By.ID, "q_worker_category").send_keys("standard")
    driver.find_element(By.XPATH, "//button[contains(.,'Next')]").click()
    _wait_text(driver, "Ordinary hours per week")
    driver.find_element(By.ID, "q_ordinary_hours_per_week").send_keys("45")
    driver.find_element(By.ID, "q_days_per_week").send_keys("5")
    driver.execute_script("document.getElementById('q_assessment_date').value='2026-03-01'")
    driver.find_element(By.XPATH, "//button[contains(.,'Next')]").click()
    _wait_text(driver, "review your answers")
    driver.find_element(By.XPATH, "//button[contains(.,'Run assessment')]").click()
    _wait_text(driver, "Still missing")
    src = driver.page_source.lower()
    assert "still missing" in src and "evidence checklist" in src
    # no horizontal overflow at desktop width
    assert driver.execute_script("return document.documentElement.scrollWidth <= window.innerWidth + 1") is True


def test_browser_mobile_no_overflow(server, driver):
    driver.set_window_size(390, 844)
    driver.get(server + "/app?demo=1")
    assert "Professional dashboard" in driver.page_source
    assert driver.execute_script("return document.documentElement.scrollWidth <= window.innerWidth + 1") is True
    driver.get(server + "/guided")
    assert driver.execute_script("return document.documentElement.scrollWidth <= window.innerWidth + 1") is True
    driver.set_window_size(1366, 768)


def test_browser_mobile_finding_text_fits_viewport(server, driver):
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import Select

    driver.execute_cdp_cmd("Emulation.setDeviceMetricsOverride", {
        "width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": False,
    })
    try:
        driver.get(server + "/app/ccma")
        Select(driver.find_element(By.ID, "forum_question")).select_by_value("ccma")
        Select(driver.find_element(By.ID, "referral_type")).select_by_value("dismissal")
        driver.execute_script("document.getElementById('event_date').value='2026-11-25'")
        driver.find_element(By.XPATH, "//button[normalize-space(.)='Review notice']").click()
        _wait_text(driver, "No deadline")
        assert "2026-12-28" not in driver.page_source
        driver.get(server + "/app/ccma")
        Select(driver.find_element(By.ID, "forum_question")).select_by_value("ccma")
        Select(driver.find_element(By.ID, "referral_type")).select_by_value("dismissal")
        Select(driver.find_element(By.ID, "disputed_trigger")).select_by_value("no")
        driver.execute_script("document.getElementById('event_date').value='2026-11-25'")
        driver.execute_script("document.getElementById('service_date').value='2026-11-26'")
        driver.find_element(By.XPATH, "//button[normalize-space(.)='Review notice']").click()
        _wait_text(driver, "2026-12-28")
        driver.find_element(By.CSS_SELECTOR, "main table details summary").click()
        clipped = driver.execute_script("""
            return [...document.querySelectorAll('main table, main td, main code, main p')]
                .filter(el => el.checkVisibility())
                .filter(el => {
                    const range = document.createRange();
                    range.selectNodeContents(el);
                    return [el.getBoundingClientRect(), ...range.getClientRects()]
                        .some(rect => rect.right > window.innerWidth + 1);
                })
                .map(el => el.tagName);
        """)
        assert driver.execute_script("return window.innerWidth") == 390
        assert clipped == []
    finally:
        driver.execute_cdp_cmd("Emulation.clearDeviceMetricsOverride", {})
