"""Negative security tests (Agent 17, spec section 8 Security row).

Deliberately defensive: modules that have not landed yet produce an explicit
``pytest.skip`` with a reason (never a false pass), and undiscoverable future
APIs skip with the shapes that were tried. One known defect is encoded as a
``strict`` xfail (see test_host_rejects_malformed_port_suffix_known_defect):
when the lead fixes ``app/core/security.py``, that test will XPASS and fail,
forcing removal of the marker.

Coverage:
- Host header      : app.core.security.host_ok (evil rejected, loopback ok)
- SQL injection    : app.core.store.Store (malicious id stored as data)
- XSS              : app.modules.documents.studio.render_draft escaping
- Vault canary     : app.vault.crypto (canary absent, wrong key raises);
                     generic password-API discovery as a fallback
- External egress  : AST source scan of app/ (network imports + URL hosts)
- Fabrication guard: AST scan of app/rules/*.py for banned outcome words;
                     SKIPS while no rule files exist (guard inactive)
"""
from __future__ import annotations

import ast
import importlib
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "app"

CANARY = b"CANARY-PLAINTEXT-5f2b91d7-DO-NOT-STORE-IN-DB-LOG-OR-TEMP"
PASSWORD = "correct-horse-synthetic-test-password"
WRONG_PASSWORD = "wrong-synthetic-test-password"


# ---------------------------------------------------------------------------
# Host header (DNS-rebinding defence-in-depth, NOT authentication)
# ---------------------------------------------------------------------------

def _host_ok():
    mod = pytest.importorskip(
        "app.core.security",
        reason="app.core.security not integrated yet; Host-header guard untestable",
    )
    fn = getattr(mod, "host_ok", None)
    if fn is None:
        pytest.skip(f"app.core.security has no host_ok (public names: {dir(mod)})")
    return fn


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "127.0.0.1:8765", "localhost:8765", "LOCALHOST"])
def test_host_accepts_loopback(host):
    assert _host_ok()(host) is True


@pytest.mark.parametrize(
    "host",
    [
        None,
        "",
        "evil.com",
        "evil.com:8765",
        "127.0.0.1.evil.com",
        "localhost.evil.com",
        "evil127.0.0.1.com",
        "127.0.0.1@evil.com",
        "evil.com@127.0.0.1",
        "127.0.0.11",
        "notlocalhost",
        "[::1]",
        "::1",
        "127.1",
        "2130706433",   # decimal-integer spelling of 127.0.0.1
        "0x7f000001",   # hex spelling of 127.0.0.1
        "localhost.",   # trailing-dot FQDN is not the allowlisted name
    ],
)
def test_host_rejects_evil_and_malformed(host):
    assert _host_ok()(host) is False


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1:8765@evil.com",
        "localhost:8765@evil.com",
        "127.0.0.1:notaport",
        "127.0.0.1:",
    ],
)
def test_host_rejects_malformed_port_suffix_known_defect(host):
    # Fixed in Phase 3: host_ok() now strict-regex allowlists
    # ^(localhost|127.0.0.1|testserver)(:[0-9]{1,5})?$ and fails closed.
    # (Marker removed per the original xfail instruction.)
    assert _host_ok()(host) is False


# ---------------------------------------------------------------------------
# SQL injection: malicious values must be stored as data, tables must survive
# ---------------------------------------------------------------------------

def test_sql_injection_org_id_stored_as_data_table_survives(tmp_path):
    mod = pytest.importorskip(
        "app.core.store",
        reason="app.core.store not integrated yet; SQL-injection test untestable",
    )
    store = mod.Store(str(tmp_path / "security-neg.db"))
    payloads = [
        "x'; DROP TABLE organisations;--",
        "' OR '1'='1",
        "org\"; DELETE FROM cases; --",
    ]
    try:
        for i, pid in enumerate(payloads):
            store.execute(
                "INSERT INTO organisations(id,name_enc,created_at) VALUES(?,?,?)",
                (pid, b"enc", "2026-12-15"),
            )
            store.execute(
                "INSERT INTO cases(id,org_id,kind,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?)",
                (f"case-{i}", pid, "synthetic", "draft", "2026-12-15", "2026-12-15"),
            )
        # Tables survive, row counts are exactly what was inserted.
        assert len(store.query("SELECT id FROM organisations")) == len(payloads)
        assert len(store.query("SELECT id FROM cases")) == len(payloads)
        # Payload is retrievable as data (parameterised lookup), not executed.
        for pid in payloads:
            rows = store.query(
                "SELECT id FROM organisations WHERE id=?", (pid,)
            )
            assert len(rows) == 1 and rows[0]["id"] == pid
        # A tautology probe matches nothing extra.
        assert store.query(
            "SELECT id FROM organisations WHERE id=?", ("' OR '1'='1' --",)
        ) == []
    finally:
        store.close()
    # Reopen: payloads persist as data (restart persistence, metadata layer).
    store2 = mod.Store(str(tmp_path / "security-neg.db"))
    try:
        assert len(store2.query("SELECT id FROM organisations")) == len(payloads)
    finally:
        store2.close()
    # NOTE (scope): Store.execute(sql, params) trusts `sql` from calling code
    # by design; this test proves values-as-data safety, not SQL-string safety.


# ---------------------------------------------------------------------------
# XSS: document-studio rendering must escape user-supplied fields
# ---------------------------------------------------------------------------

def test_studio_render_draft_escapes_script_in_fields():
    studio = pytest.importorskip(
        "app.modules.documents.studio",
        reason=(
            "app/modules/documents not integrated yet; "
            "studio.render_draft XSS test untestable"
        ),
    )
    render = getattr(studio, "render_draft", None)
    if render is None:
        pytest.skip(
            "app.modules.documents.studio present but exposes no render_draft; "
            f"public names: {[n for n in dir(studio) if not n.startswith('_')]}"
        )
    fields = {
        "employee_name": '<script>alert("xss")</script>',
        "meeting_date": "2026-12-01",
        "manager_name": "Synthetic Manager",
        "counselling_topic": "Synthetic topic",
        "summary_of_discussion": '<img src=x onerror=alert("xss2")>',
        "agreed_next_steps": "Synthetic next steps",
    }
    tried = []
    rendered = None
    last_exc = None
    # Primary known signature (Agent 13): render_draft(template_id, fields).
    # Fallbacks cover plausible future signatures. Only TypeError (shape
    # mismatch) triggers a fallback; other errors fail honestly.
    attempts = [
        (("counselling_memo", fields), {}),
        ((), {"template_id": "counselling_memo", "fields": fields}),
        ((fields,), {}),
    ]
    for args, kwargs in attempts:
        tried.append(f"args={['<fields>' if a is fields else a for a in args]} kwargs={list(kwargs)}")
        try:
            rendered = render(*args, **kwargs)
            break
        except TypeError as exc:
            last_exc = exc
            continue
    if rendered is None:
        pytest.skip(
            "studio.render_draft present but calling convention undiscovered; "
            f"tried {tried}; last TypeError: {last_exc!r}"
        )
    html = rendered.get("html", "") if isinstance(rendered, dict) else str(rendered)
    assert isinstance(html, str) and html, "render_draft returned no HTML text"
    assert "<script>" not in html
    assert '<script>alert("xss")</script>' not in html
    assert "&lt;script&gt;" in html  # escaped, per spec section 7
    assert "<img src=x" not in html
    assert "&lt;img" in html


# ---------------------------------------------------------------------------
# Vault canary: ciphertext must not contain plaintext; wrong password fails
# ---------------------------------------------------------------------------

def _crypto_canary_attempt(notes: list[str]) -> bool:
    """Agent 11 primitives path: derive_key/encrypt_record/decrypt_record."""
    try:
        crypto = importlib.import_module("app.vault.crypto")
    except Exception as exc:  # absent or broken dependency
        notes.append(f"app.vault.crypto import failed: {type(exc).__name__}: {exc}")
        return False
    missing = [n for n in ("derive_key", "encrypt_record", "decrypt_record")
               if not callable(getattr(crypto, n, None))]
    if missing:
        notes.append(f"app.vault.crypto missing callables: {missing}")
        return False
    # Throwaway test key: low scrypt n ONLY so this negative test stays fast
    # on the 4 GB target device; production defaults are the module's.
    salt = crypto.new_salt() if callable(getattr(crypto, "new_salt", None)) else os.urandom(16)
    key = crypto.derive_key(PASSWORD, salt, n=1024)
    context = "security-test:canary:v1"
    out = crypto.encrypt_record(key, CANARY, context)
    if isinstance(out, tuple) and len(out) == 2:
        nonce, ciphertext = out
        blob = bytes(nonce) + bytes(ciphertext)
    else:
        nonce, ciphertext, blob = None, out, bytes(out)
    assert CANARY not in blob
    assert CANARY not in bytes(ciphertext)
    assert CANARY.decode() not in blob.decode("latin-1")
    # Round-trip with the right key/context (nonce may be None for blob APIs).
    if nonce is not None:
        assert crypto.decrypt_record(key, nonce, ciphertext, context) == CANARY
        wrong_key = crypto.derive_key(WRONG_PASSWORD, salt, n=1024)
        with pytest.raises(Exception):
            crypto.decrypt_record(wrong_key, nonce, ciphertext, context)
        with pytest.raises(Exception):
            crypto.decrypt_record(key, nonce, ciphertext, "security-test:WRONG:v1")
        # Fresh random nonce per record: same plaintext -> different blob.
        nonce2, ciphertext2 = crypto.encrypt_record(key, CANARY, context)
        assert bytes(nonce2) != bytes(nonce)
        assert bytes(ciphertext2) != bytes(ciphertext)
    return True


def _generic_vault_attempt(notes: list[str]) -> bool:
    """Fallback discovery for a future password-level vault API.

    Tries common (data, password) / (password, data) function pairs on
    app.vault.vault and app.vault. Only shape mismatches (TypeError /
    AttributeError) fall through to skip; assertion failures propagate.
    """
    tried = []
    for modname in ("app.vault.vault", "app.vault"):
        try:
            mod = importlib.import_module(modname)
        except Exception as exc:
            notes.append(f"{modname}: import failed ({type(exc).__name__})")
            continue
        enc = next((getattr(mod, n) for n in
                    ("encrypt", "encrypt_record", "encrypt_data", "seal")
                    if callable(getattr(mod, n, None))), None)
        dec = next((getattr(mod, n) for n in
                    ("decrypt", "decrypt_record", "decrypt_data", "open")
                    if callable(getattr(mod, n, None))), None)
        if enc is None or dec is None:
            names = [n for n in dir(mod) if not n.startswith("_")]
            notes.append(f"{modname}: no encrypt/decrypt pair (public: {names})")
            continue
        for label, make_args in (
            ("(data,password)", lambda pw: ((CANARY, pw), {})),
            ("(password,data)", lambda pw: ((pw, CANARY), {})),
            ("(data,password-bytes)", lambda pw: ((CANARY, pw.encode()), {})),
        ):
            tried.append(f"{modname} {label}")
            try:
                args, kwargs = make_args(PASSWORD)
                blob = enc(*args, **kwargs)
            except TypeError:
                continue
            if isinstance(blob, (bytes, bytearray)):
                assert CANARY not in bytes(blob)
                # Wrong password must raise, never return plaintext/None.
                try:
                    dargs, dkwargs = make_args(WRONG_PASSWORD)
                    wrong_out = dec(bytes(blob), *dargs[1:], **dkwargs) \
                        if label.startswith("(data") else dec(bytes(blob), dkwargs.get("password", WRONG_PASSWORD))
                except TypeError:
                    continue
                except Exception:
                    return True  # raised as required
                assert wrong_out != CANARY and wrong_out is not None, (
                    "wrong password returned data instead of raising"
                )
                return True
            notes.append(f"{modname} {label}: returned non-bytes {type(blob).__name__}")
    notes.append(f"generic shapes tried: {tried or 'none (no encrypt/decrypt pair found)'}")
    return False


def test_vault_canary_not_in_ciphertext_and_wrong_password_raises():
    notes: list[str] = []
    if _crypto_canary_attempt(notes):
        return
    if _generic_vault_attempt(notes):
        return
    pytest.skip(
        "no discoverable vault encrypt/decrypt API yet; vault canary test "
        f"untestable. Discovery notes: {notes}"
    )


def test_vault_layer_canary_not_persisted_and_wrong_password_raises(tmp_path):
    """Persisted-vault layer (Agent 11 Vault class): a canary encrypted and
    stored through Store must appear nowhere in the database file bytes;
    a locked vault must deny encryption; a wrong password must raise and
    leave the vault locked (spec section 8: no plaintext canaries in
    app-controlled persisted vault locations)."""
    vault_mod = pytest.importorskip(
        "app.vault.vault",
        reason="app/vault/vault.py (lock layer) not integrated yet; "
               "persisted canary test untestable (crypto-layer test above "
               "still applies if app.vault.crypto exists)",
    )
    store_mod = pytest.importorskip(
        "app.core.store", reason="app.core.store not integrated yet"
    )
    Vault = getattr(vault_mod, "Vault", None)
    if Vault is None:
        pytest.skip(
            f"app.vault.vault present but no Vault class; "
            f"public names: {[n for n in dir(vault_mod) if not n.startswith('_')]}"
        )
    db_path = tmp_path / "vault-layer.db"
    store = store_mod.Store(str(db_path))
    # Low scrypt n: throwaway synthetic test vault only (fast on 4 GB box);
    # production callers pass no kdf_params and get the module defaults.
    vault = Vault(store=store, kdf_params={"n": 1024})
    try:
        vault.unlock(PASSWORD)
        assert vault.is_unlocked
        if callable(getattr(vault, "encrypt_canary", None)):
            nonce, ciphertext = vault.encrypt_canary(CANARY)
        else:
            nonce, ciphertext = vault.encrypt(CANARY, "security-test:canary:v1")
        assert CANARY not in bytes(ciphertext)
        store.execute(
            "INSERT INTO cases(id,org_id,kind,status,payload_enc,payload_nonce,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
            ("canary-case", "canary-org", "synthetic", "draft",
             bytes(ciphertext), bytes(nonce), "2026-12-15", "2026-12-15"),
        )
        vault.lock()
        assert not vault.is_unlocked
        with pytest.raises(Exception):
            vault.encrypt(CANARY, "security-test:canary:v1")
        with pytest.raises(Exception):
            vault.unlock(WRONG_PASSWORD)
        assert not vault.is_unlocked  # fail closed: still locked
        vault.unlock(PASSWORD)
        assert vault.decrypt(nonce, ciphertext,
                             "vault-canary-test-only-v1"
                             if callable(getattr(vault, "encrypt_canary", None))
                             else "security-test:canary:v1") == CANARY
    finally:
        vault.close()
        store.close()
    raw = db_path.read_bytes()
    assert CANARY not in raw
    assert CANARY.decode() not in raw.decode("latin-1")


# ---------------------------------------------------------------------------
# No external egress: AST scan of app/ source
# ---------------------------------------------------------------------------

_BANNED_MODULES = {
    "requests", "httpx", "aiohttp", "urllib3", "socket",
    "websocket", "websockets", "http.client", "urllib.request",
    "urllib.error", "ftplib", "smtplib", "telnetlib",
}
_URL_RE = re.compile(r"https?://([A-Za-z0-9.\-]+)(?::[0-9]+)?", re.I)
_OFFICIAL_EXACT = {"gov.za", "ccma.org.za", "localhost", "127.0.0.1"}


def _host_allowed(host: str) -> bool:
    h = host.lower()
    return (
        h in _OFFICIAL_EXACT
        or h.endswith(".gov.za")
        or h.endswith(".ccma.org.za")
    )


def _banned_import(module: str | None, alias: str | None) -> bool:
    full = ".".join(p for p in (module, alias) if p) if alias else (module or "")
    if full == "urllib":  # bare `import urllib` can reach urllib.request
        return True
    return any(full == b or full.startswith(b + ".") for b in _BANNED_MODULES)


def _app_py_files() -> list[Path]:
    if not APP_DIR.is_dir():
        return []
    return sorted(APP_DIR.rglob("*.py"))


def test_no_executable_network_calls_in_app_source():
    """Offline rule (spec section 7): no network client imports in app/, and
    any URL literal must be an official display/source-reference host
    (gov.za / ccma.org.za) or loopback. AST-based: comments are ignored;
    string constants and imports are checked. This is a source-scan
    tripwire, not runtime proof of zero egress (see THREAT_MODEL)."""
    files = _app_py_files()
    if not files:
        pytest.skip("no app/**/*.py files present; egress scan inactive")
    offenders: list[str] = []
    urls_found: list[str] = []
    for path in files:
        rel = path.relative_to(ROOT)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if _banned_import(a.name, None):
                        offenders.append(f"{rel}:{node.lineno}: banned import {a.name!r}")
            elif isinstance(node, ast.ImportFrom):
                for a in node.names:
                    if _banned_import(node.module, a.name):
                        offenders.append(
                            f"{rel}:{node.lineno}: banned import from {node.module!r} import {a.name!r}"
                        )
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id == "__import__" and node.args \
                    and isinstance(node.args[0], ast.Constant) \
                    and isinstance(node.args[0].value, str) \
                    and _banned_import(node.args[0].value, None):
                offenders.append(f"{rel}:{node.lineno}: __import__({node.args[0].value!r})")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                for host in _URL_RE.findall(node.value):
                    urls_found.append(f"{rel}:{node.lineno}: {host}")
                    if not _host_allowed(host):
                        offenders.append(
                            f"{rel}:{node.lineno}: non-official URL host {host!r} in app/ string"
                        )
    assert offenders == [], (
        "Possible external-egress / non-official URL in app/ source "
        f"({len(files)} files scanned; URL literals found: {urls_found or 'none'}):\n"
        + "\n".join(offenders)
    )


# ---------------------------------------------------------------------------
# Fabrication guard: banned outcome words must not appear in rule code paths
# ---------------------------------------------------------------------------

_BANNED_PHRASES = ("guilty", "you must dismiss", "win probability")


def _docstring_node_ids(tree: ast.AST) -> set[int]:
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) \
                    and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                ids.add(id(body[0].value))
    return ids


def test_rules_source_has_no_banned_outcome_words():
    """Scans app/rules/**/*.py string constants + identifiers (comments and
    docstrings excluded, so a prohibition comment cannot false-positive;
    conversely a banned phrase hidden only in a comment is not an outcome
    code path). SKIPS while no rule files exist so the guard is never
    silently 'passing' vacuously."""
    rules_dir = APP_DIR / "rules"
    files = sorted(rules_dir.rglob("*.py")) if rules_dir.is_dir() else []
    if not files:
        pytest.skip(
            "app/rules/*.py not present yet (0 files at scan time); "
            "fabrication guard INACTIVE -- this skip is NOT a pass and the "
            "scan becomes a real assertion when rule files land"
        )
    offenders: list[str] = []
    for path in files:
        rel = path.relative_to(ROOT)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        doc_ids = _docstring_node_ids(tree)
        for node in ast.walk(tree):
            texts: list[str] = []
            if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and id(node) not in doc_ids:
                texts.append(node.value)
            elif isinstance(node, ast.Name):
                texts.append(node.id)
            elif isinstance(node, ast.arg):
                texts.append(node.arg)
            elif isinstance(node, ast.Attribute):
                texts.append(node.attr)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                texts.append(node.name)
            for text in texts:
                low = text.lower()
                for phrase in _BANNED_PHRASES:
                    if phrase in low:
                        offenders.append(
                            f"{rel}:{getattr(node, 'lineno', '?')}: banned phrase "
                            f"{phrase!r} in {text[:80]!r}"
                        )
    assert offenders == [], (
        f"Automated guilt/dismissal/outcome-prediction wording in rule code "
        f"({len(files)} files scanned):\n" + "\n".join(offenders)
    )
