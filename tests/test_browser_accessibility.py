"""Genuine browser accessibility regression tests (Chromium and Firefox).

Verifies A01–A04 using actual sequential keyboard navigation and computed
browser styles at desktop (1366x768, 1920x1080) and compact (760x768, 390x844)
viewports. Skips explicitly only if drivers are unavailable.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

pytestmark = pytest.mark.skipif(
    not shutil.which("chromedriver"),
    reason="ChromeDriver not available",
)


def _pick_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _parse_rgb(s: str) -> tuple[int, int, int] | None:
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", (s or "").strip())
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def _contrast(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    def lum(rgb: tuple[int, int, int]) -> float:
        def ch(v: int) -> float:
            c = v / 255.0
            return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        return 0.2126 * ch(rgb[0]) + 0.7152 * ch(rgb[1]) + 0.0722 * ch(rgb[2])

    l1, l2 = sorted((lum(c1), lum(c2)), reverse=True)
    return round((l1 + 0.05) / (l2 + 0.05), 2)


def _effective_focus_contrast(info: dict) -> float:
    pbg = _parse_rgb(info["parentBg"])
    if not pbg:
        return 0.0
    ratios = []
    oc = _parse_rgb(info["outlineColor"])
    if oc and info["outlineStyle"] != "none":
        ratios.append(_contrast(oc, pbg))
    for m in re.finditer(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", info.get("boxShadow") or ""):
        ratios.append(_contrast((int(m.group(1)), int(m.group(2)), int(m.group(3))), pbg))
    return max(ratios) if ratios else 0.0


_JS_ACTIVE = """
const e = document.activeElement;
const cs = getComputedStyle(e);
const r = e.getBoundingClientRect();
let cur = e.parentElement, pbg = 'rgb(255, 255, 255)';
while (cur && cur.nodeType === 1) {
  const bg = getComputedStyle(cur).backgroundColor;
  if (bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent') { pbg = bg; break; }
  cur = cur.parentElement;
}
return {
  tag: e.tagName,
  id: e.id || '',
  cls: typeof e.className === 'string' ? e.className : '',
  text: (e.innerText || e.getAttribute('aria-label') || '').trim(),
  left: r.left, top: r.top, width: r.width, height: r.height,
  inViewport: r.width > 0 && r.height > 0 && r.right > 0 && r.left < window.innerWidth && r.bottom > 0 && r.top < window.innerHeight,
  outlineColor: cs.outlineColor,
  outlineStyle: cs.outlineStyle,
  outlineWidth: cs.outlineWidth,
  boxShadow: cs.boxShadow,
  parentBg: pbg,
};
"""


@pytest.fixture(scope="module")
def a11y_server(tmp_path_factory):
    port = _pick_port()
    env = dict(os.environ)
    d = str(tmp_path_factory.mktemp("a11ydb"))
    env["LS_DB"] = os.path.join(d, "real.db")
    env["LS_DEMO_DB"] = os.path.join(d, "demo.db")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "error"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen(base + "/healthz", timeout=2)
                break
            except Exception:
                time.sleep(0.25)
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


@pytest.fixture(scope="module")
def chrome_driver():
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options

    opts = Options()
    opts.binary_location = shutil.which("chromium") or "/usr/bin/chromium"
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--window-size=1366,768")
    drv = webdriver.Chrome(options=opts)
    yield drv
    drv.quit()


def _set_chrome_vp(drv, width: int, height: int) -> None:
    drv.execute_cdp_cmd(
        "Emulation.setDeviceMetricsOverride",
        {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
    )


def test_browser_a01_a02_desktop_focus_and_no_offscreen_stop_chromium(a11y_server, chrome_driver):
    from selenium.webdriver.common.keys import Keys

    for width, height in ((1366, 768), (1920, 1080)):
        _set_chrome_vp(chrome_driver, width, height)
        chrome_driver.get(a11y_server + "/app?demo=1")
        for step in range(1, 10):
            chrome_driver.switch_to.active_element.send_keys(Keys.TAB)
            info = chrome_driver.execute_script(_JS_ACTIVE)
            assert info["inViewport"], f"Off-screen focus stop at {width}x{height} tab {step}: {info}"
            assert info["id"] != "mnav", f"Hidden checkbox received focus: {info}"
            assert _effective_focus_contrast(info) >= 3.0, f"Low focus contrast at tab {step}: {info}"


def test_browser_a02_compact_navigation_keyboard_operable_chromium(a11y_server, chrome_driver):
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.keys import Keys

    for width, height in ((760, 768), (390, 844)):
        _set_chrome_vp(chrome_driver, width, height)
        chrome_driver.get(a11y_server + "/app?demo=1")
        toggle = None
        for _ in range(10):
            chrome_driver.switch_to.active_element.send_keys(Keys.TAB)
            info = chrome_driver.execute_script(_JS_ACTIVE)
            assert info["inViewport"], f"Off-screen focus at {width}x{height}: {info}"
            if info["tag"] == "SUMMARY" and "mnav-btn" in info["cls"]:
                toggle = info
                break
        assert toggle is not None, f"Compact nav toggle not reached at {width}x{height}"
        assert "workspace menu" in toggle["text"].lower()
        assert chrome_driver.execute_script("return document.querySelector('details.mnav').open") is False

        # Open via Space
        chrome_driver.switch_to.active_element.send_keys(Keys.SPACE)
        assert chrome_driver.execute_script("return document.querySelector('details.mnav').open") is True

        # Next Tab enters compact nav links
        chrome_driver.switch_to.active_element.send_keys(Keys.TAB)
        first_link = chrome_driver.execute_script(_JS_ACTIVE)
        assert first_link["tag"] == "A" and first_link["inViewport"]
        assert _effective_focus_contrast(first_link) >= 3.0

        # Shift+Tab returns to toggle and Space closes it cleanly (no keyboard trap)
        ActionChains(chrome_driver).key_down(Keys.SHIFT).send_keys(Keys.TAB).key_up(Keys.SHIFT).perform()
        chrome_driver.switch_to.active_element.send_keys(Keys.SPACE)
        assert chrome_driver.execute_script("return document.querySelector('details.mnav').open") is False


def test_browser_a03_a04_inputs_and_hover_buttons_chromium(a11y_server, chrome_driver):
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By

    _set_chrome_vp(chrome_driver, 1366, 768)

    # A03: Check inputs across professional and guided forms
    for path in ("/app/pay?demo=1", "/app/contracts?demo=1", "/guided/pay"):
        chrome_driver.get(a11y_server + path)
        controls = chrome_driver.execute_script("""
            return [...document.querySelectorAll('input:not([type="hidden"]):not([type="checkbox"]):not([type="radio"]):not([type="file"]), select, textarea')]
              .map(el => {
                let cur = el.parentElement, pbg = 'rgb(255, 255, 255)';
                while (cur && cur.nodeType === 1) {
                  const bg = getComputedStyle(cur).backgroundColor;
                  if (bg && bg !== 'rgba(0, 0, 0, 0)' && bg !== 'transparent') { pbg = bg; break; }
                  cur = cur.parentElement;
                }
                return {tag: el.tagName, border: getComputedStyle(el).borderTopColor, parentBg: pbg};
              });
        """)
        assert controls, f"No form controls found on {path}"
        for ctrl in controls:
            bc = _parse_rgb(ctrl["border"])
            pbg = _parse_rgb(ctrl["parentBg"])
            assert bc and pbg and _contrast(bc, pbg) >= 3.0, f"Low border contrast on {path}: {ctrl}"

    # A04: Check button hover contrast and absence of brightness filter
    for path, sel in (
        ("/app/cases?demo=1", "button.btn.teal"),
        ("/app/pay?demo=1", "button.btn"),
        ("/", "a.btn.teal"),
        ("/", "a.btn.ghost"),
        ("/guided/pay", "button[type='submit']"),
    ):
        chrome_driver.get(a11y_server + path)
        el = chrome_driver.find_element(By.CSS_SELECTOR, sel)
        chrome_driver.execute_script("arguments[0].scrollIntoView({block:'center'})", el)
        normal = chrome_driver.execute_script(
            "const cs = getComputedStyle(arguments[0]); return {fg: cs.color, bg: cs.backgroundColor, filter: cs.filter};",
            el,
        )
        ActionChains(chrome_driver).move_to_element(el).perform()
        time.sleep(0.1)
        hover = chrome_driver.execute_script(
            "const cs = getComputedStyle(arguments[0]); return {fg: cs.color, bg: cs.backgroundColor, filter: cs.filter};",
            el,
        )
        assert hover["filter"] == "none", f"Unsafe filter on hover ({path} {sel}): {hover}"
        assert hover["bg"] != normal["bg"], f"Hover visual feedback missing ({path} {sel})"
        fg = _parse_rgb(hover["fg"])
        bg = _parse_rgb(hover["bg"])
        assert fg and bg and _contrast(fg, bg) >= 4.5, f"Low hover contrast ({path} {sel}): {hover}"


def test_browser_a01_a02_a04_firefox(a11y_server):
    if not shutil.which("firefox"):
        pytest.skip("Firefox not available")
    from selenium import webdriver
    from selenium.webdriver.common.action_chains import ActionChains
    from selenium.webdriver.common.by import By
    from selenium.webdriver.common.keys import Keys
    from selenium.webdriver.firefox.options import Options as FFOpts

    opts = FFOpts()
    opts.add_argument("-headless")
    try:
        drv = webdriver.Firefox(options=opts)
    except Exception as exc:
        pytest.skip(f"Firefox driver unavailable: {type(exc).__name__}")
    try:
        drv.set_window_size(1366, 768)
        drv.get(a11y_server + "/app?demo=1")
        for step in range(1, 9):
            drv.switch_to.active_element.send_keys(Keys.TAB)
            info = drv.execute_script(_JS_ACTIVE)
            assert info["inViewport"], f"Firefox off-screen stop at tab {step}: {info}"
            assert info["id"] != "mnav"
            assert _effective_focus_contrast(info) >= 3.0, f"Firefox low focus contrast at tab {step}: {info}"

        # Compact viewport toggle check in Firefox
        drv.set_window_size(700, 768)
        drv.get(a11y_server + "/app?demo=1")
        toggle = None
        for _ in range(10):
            drv.switch_to.active_element.send_keys(Keys.TAB)
            info = drv.execute_script(_JS_ACTIVE)
            assert info["inViewport"]
            if info["tag"] == "SUMMARY" and "mnav-btn" in info["cls"]:
                toggle = info
                break
        assert toggle is not None
        drv.switch_to.active_element.send_keys(Keys.SPACE)
        assert drv.execute_script("return document.querySelector('details.mnav').open") is True
        drv.switch_to.active_element.send_keys(Keys.SPACE)
        assert drv.execute_script("return document.querySelector('details.mnav').open") is False

        # A04 hover check in Firefox
        drv.set_window_size(1366, 768)
        drv.get(a11y_server + "/app/cases?demo=1")
        el = drv.find_element(By.CSS_SELECTOR, "button.btn.teal")
        ActionChains(drv).move_to_element(el).perform()
        time.sleep(0.1)
        hover = drv.execute_script(
            "const cs = getComputedStyle(arguments[0]); return {fg: cs.color, bg: cs.backgroundColor, filter: cs.filter};",
            el,
        )
        assert hover["filter"] == "none"
        assert _contrast(_parse_rgb(hover["fg"]), _parse_rgb(hover["bg"])) >= 4.5
    finally:
        drv.quit()
