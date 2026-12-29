"""One-based pages and scanned page streams checked against Notice 3470."""
import hashlib
import json
from pathlib import Path

from pypdf import PdfReader

from app.rules.dismissal import assess_procedure
from app.ui import wflow, workspace


def test_gazette_pages():
    root = Path("data/sources")
    entries = json.loads((root / "registry.json").read_text())["entries"]
    entry = next(e for e in entries if "53294" in e["title"])
    path = root / entry["file"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["sha256"] == (
        "7e7db0ba60e1290d01d48bc6af56b5b7db1582607a011549f688905e8a104993")
    assert entry["verification"]["practitioner_validated"] is False
    pdf = PdfReader(path)
    # Image stream fingerprints pin the visually checked pages without relying on OCR.
    pages = [
        (4, 6, "5(1)", "27d227dd76b5fc6170033a4af7c4f7d39cb76ef29c8b6b41b19fc3f4e842be31"),
        (5, 7, "7(1)-(2)", "f3fa813f796e34268516ddba36004de40f21aaac0b06255e1ac85a8a0c8a97fa"),
        (6, 8, "9 sanction, 10", "b69d677e68d572706735f7050306c229695c0c7c2dc1e3b269490c13e2ca533c"),
        (7, 9, "11(2)", "9a02fcc0f67841ff6152e3650419e8139d82e3b6ed897c70a57339dd1bdacaad"),
    ]
    for number, printed, items, digest in pages:
        page = pdf.pages[number - 1]
        assert str(printed) in page.extract_text().split()
        assert hashlib.sha256(page["/Resources"]["/XObject"]["/Im0"].get_data()).hexdigest() == digest
        row = next(r for r in entry["page_map"] if r["pdf"] == number)
        assert row["printed"] == printed and row["items"].startswith(items)


def test_checklist_and_guidance_locators():
    findings = {f["rule_id"].split(":")[1]: f for f in assess_procedure({"exceptional_circumstances": True})}
    for key, guided, item in [
        ("notified_of_allegations", "notified", "11(4)(a)"),
        ("opportunity_to_respond", "opportunity", "11(2)"),
        ("representation_offered", "representation", "11(4)(c)"),
        ("language_opportunity_recorded", "language", "11(4)(d)"),
        ("investigation_held", "investigation", "11(3)"),
    ]:
        for text in [findings[key]["explanation_plain"], wflow.QUESTIONS[guided]["why"],
                     workspace._DISMISSAL_CATS[key]]:
            assert item in text and "7(" not in text
    assert "11(4)(b)" in findings["opportunity_to_respond"]["explanation_plain"]
    assert "11(6)" in findings["exceptional_circumstances"]["explanation_plain"]
    assert "printed p.9 (PDF p.7)" in findings["procedure_overall"]["source_refs"][0]["locator"]
