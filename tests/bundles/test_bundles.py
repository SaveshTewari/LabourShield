"""Bundle builder tests (Agent 14) — spec §4 Bundle builder, §8 integrity.

Synthetic data only. Expectations (ranges, canonical hash) are derived
independently in the tests from the spec formulas, not copied from the
implementation's internals beyond the documented public contract.
"""
import copy
import hashlib
import json

import pytest

from app.modules.bundles import bundles as bundles_pkg
from app.modules.bundles.bundles import (
    DISCLAIMER,
    build_bundle,
    export_bundle_text,
    redact_exhibit,
    redact_text,
    verify_manifest,
)

NOW = "2026-12-15T10:00:00+02:00"
CASE = {"id": "CASE-1"}


def synthetic_sha(label):
    return hashlib.sha256(f"synthetic-{label}".encode("utf-8")).hexdigest()


def make_exhibit(exhibit_id, pages, title=None, **extra):
    exhibit = {
        "id": exhibit_id,
        "title": title if title is not None else f"Exhibit {exhibit_id}",
        "sha256": synthetic_sha(exhibit_id),
        "pages": pages,
    }
    exhibit.update(extra)
    return exhibit


def standard_exhibits():
    # Input order is deliberately not alphabetical by title.
    return [
        make_exhibit("A", 3, title="Zulu notice"),
        make_exhibit("B", 1, title="Alpha statement"),
        make_exhibit("C", 4, title="Mike log"),
    ]


def actual_for(exhibits):
    return {
        e["id"]: {"pages": e["pages"], "sha256": e["sha256"]} for e in exhibits
    }


def flip_first_char(hex_text):
    return ("0" if hex_text[0] != "0" else "1") + hex_text[1:]


# ---------------------------------------------------------------------------
# build_bundle: pagination arithmetic and index/manifest agreement
# ---------------------------------------------------------------------------

def test_page_ranges_are_sequential_from_one_and_match_index():
    built = build_bundle(CASE, standard_exhibits(), now_iso=NOW)
    manifest = built["manifest"]

    assert manifest["case_id"] == "CASE-1"
    assert manifest["generated_at"] == NOW
    assert [e["id"] for e in manifest["exhibits"]] == ["A", "B", "C"]
    assert [e["page_range"] for e in manifest["exhibits"]] == [
        [1, 3],
        [4, 4],
        [5, 8],
    ]
    assert [e["pages"] for e in manifest["exhibits"]] == [3, 1, 4]

    # Index entries must match the computed ranges exactly.
    for entry in manifest["exhibits"]:
        start, end = entry["page_range"]
        assert f">{start}-{end}<" in built["index_html"]
        assert entry["id"] in built["index_html"]
        assert entry["title"] in built["index_html"]
        assert entry["sha256"] in built["index_html"]
    # Single-page exhibits render as "4-4", not a bare "4".
    assert ">4-4<" in built["index_html"]


def test_bundle_sha256_is_canonical_json_of_exhibits():
    manifest = build_bundle(CASE, standard_exhibits(), now_iso=NOW)["manifest"]
    canonical = json.dumps(
        manifest["exhibits"], sort_keys=True, separators=(",", ":"),
        ensure_ascii=False,
    )
    expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert manifest["bundle_sha256"] == expected


def test_build_is_deterministic_and_never_uses_a_clock():
    first = build_bundle(CASE, standard_exhibits(), now_iso=NOW)
    second = build_bundle(CASE, standard_exhibits(), now_iso=NOW)
    assert first == second

    # No now_iso: fall back to case["generated_at"], else "".
    case = {"case_id": "CASE-9", "generated_at": "2026-01-01T00:00:00+02:00"}
    built = build_bundle(case, standard_exhibits()[:1])
    assert built["manifest"]["generated_at"] == "2026-01-01T00:00:00+02:00"
    built = build_bundle({"id": "CASE-9"}, standard_exhibits()[:1])
    assert built["manifest"]["generated_at"] == ""


def test_order_field_sorts_before_input_order():
    exhibits = [
        make_exhibit("B", 1, order=2),
        make_exhibit("A", 2, order=1),
        make_exhibit("C", 1),
    ]
    manifest = build_bundle(CASE, exhibits, now_iso=NOW)["manifest"]
    assert [e["id"] for e in manifest["exhibits"]] == ["A", "B", "C"]
    assert [e["page_range"] for e in manifest["exhibits"]] == [[1, 2], [3, 3], [4, 4]]


def test_ingest_list_pages_form_derives_count():
    exhibit = {
        "id": "ING",
        "title": "Ingested",
        "sha256": synthetic_sha("ING"),
        "size_bytes": 123,
        "pages": [
            {"page_no": 1, "text": "first"},
            {"page_no": 2, "text": "second"},
        ],
    }
    manifest = build_bundle(CASE, [exhibit], now_iso=NOW)["manifest"]
    assert manifest["exhibits"][0]["pages"] == 2
    assert manifest["exhibits"][0]["page_range"] == [1, 2]


def test_empty_bundle_has_empty_manifest_with_hash_of_empty_list():
    built = build_bundle(CASE, [], now_iso=NOW)
    assert built["manifest"]["exhibits"] == []
    assert built["manifest"]["bundle_sha256"] == hashlib.sha256(b"[]").hexdigest()
    assert "No exhibits" in built["index_html"]


def test_index_escapes_html_in_titles():
    exhibits = [make_exhibit("A", 1, title="<script>alert(1)</script>")]
    html_text = build_bundle(CASE, exhibits, now_iso=NOW)["index_html"]
    assert "<script>alert" not in html_text
    assert "&lt;script&gt;" in html_text


@pytest.mark.parametrize("bad_pages", [0, -2, True, "3", 2.5, None])
def test_invalid_page_counts_rejected(bad_pages):
    with pytest.raises(ValueError):
        build_bundle(CASE, [make_exhibit("A", bad_pages)], now_iso=NOW)


def test_duplicate_missing_and_cross_case_exhibits_rejected():
    dupes = [make_exhibit("A", 1), make_exhibit("A", 2)]
    with pytest.raises(ValueError, match="duplicate"):
        build_bundle(CASE, dupes, now_iso=NOW)

    no_id = make_exhibit("A", 1)
    del no_id["id"]
    with pytest.raises(ValueError, match="id"):
        build_bundle(CASE, [no_id], now_iso=NOW)

    no_sha = make_exhibit("A", 1)
    del no_sha["sha256"]
    with pytest.raises(ValueError, match="sha256"):
        build_bundle(CASE, [no_sha], now_iso=NOW)

    with pytest.raises(ValueError, match="case_id"):
        build_bundle({}, [make_exhibit("A", 1)], now_iso=NOW)

    foreign = make_exhibit("A", 1, case_id="CASE-OTHER")
    with pytest.raises(ValueError, match="unrelated case"):
        build_bundle(CASE, [foreign], now_iso=NOW)


def test_excerpt_longer_than_exhibit_rejected():
    exhibit = make_exhibit("A", 1, text_excerpt_pages=["one", "two"])
    with pytest.raises(ValueError, match="excerpt"):
        build_bundle(CASE, [exhibit], now_iso=NOW)


# ---------------------------------------------------------------------------
# verify_manifest: tamper detection
# ---------------------------------------------------------------------------

def test_verify_ok_for_matching_actual(tmp_path=None):
    exhibits = standard_exhibits()
    manifest = build_bundle(CASE, exhibits, now_iso=NOW)["manifest"]
    result = verify_manifest(manifest, actual_for(exhibits))
    assert result == {"ok": True, "mismatches": []}

    # Alternate accepted actual shapes.
    tuple_form = {e["id"]: (e["pages"], e["sha256"]) for e in exhibits}
    assert verify_manifest(manifest, tuple_form)["ok"] is True
    list_form = [
        {"id": e["id"], "pages": e["pages"], "sha256": e["sha256"]}
        for e in exhibits
    ]
    assert verify_manifest(manifest, list_form)["ok"] is True
    wrapped = {"case_id": "CASE-1", "exhibits": actual_for(exhibits)}
    assert verify_manifest(manifest, wrapped)["ok"] is True


def test_verify_detects_tampered_exhibit_hash():
    exhibits = standard_exhibits()
    manifest = build_bundle(CASE, exhibits, now_iso=NOW)["manifest"]
    tampered = copy.deepcopy(manifest)
    tampered["exhibits"][0]["sha256"] = flip_first_char(
        tampered["exhibits"][0]["sha256"]
    )
    result = verify_manifest(tampered, actual_for(exhibits))
    assert result["ok"] is False
    assert any(
        "sha256 mismatch" in m and "A" in m for m in result["mismatches"]
    )


def test_verify_detects_page_count_lie():
    exhibits = standard_exhibits()
    manifest = build_bundle(CASE, exhibits, now_iso=NOW)["manifest"]
    tampered = copy.deepcopy(manifest)
    tampered["exhibits"][1]["pages"] = 99  # lie: actual B has 1 page
    result = verify_manifest(tampered, actual_for(exhibits))
    assert result["ok"] is False
    assert any("page count mismatch" in m and "B" in m for m in result["mismatches"])


def test_verify_detects_tampered_bundle_hash():
    exhibits = standard_exhibits()
    manifest = build_bundle(CASE, exhibits, now_iso=NOW)["manifest"]
    tampered = copy.deepcopy(manifest)
    tampered["bundle_sha256"] = flip_first_char(tampered["bundle_sha256"])
    result = verify_manifest(tampered, actual_for(exhibits))
    assert result["ok"] is False
    assert any("bundle_sha256 mismatch" in m for m in result["mismatches"])


def test_verify_detects_missing_extra_and_case_mismatch():
    exhibits = standard_exhibits()
    manifest = build_bundle(CASE, exhibits, now_iso=NOW)["manifest"]
    actual = actual_for(exhibits)

    missing = dict(actual)
    del missing["B"]
    result = verify_manifest(manifest, missing)
    assert result["ok"] is False
    assert any("missing exhibit B" in m for m in result["mismatches"])

    extra = dict(actual)
    extra["Z"] = {"pages": 1, "sha256": synthetic_sha("Z")}
    result = verify_manifest(manifest, extra)
    assert result["ok"] is False
    assert any("extra exhibit Z" in m for m in result["mismatches"])

    wrong_case = {"case_id": "CASE-OTHER", "exhibits": actual}
    result = verify_manifest(manifest, wrong_case)
    assert result["ok"] is False
    assert any("case mismatch" in m for m in result["mismatches"])

    per_exhibit_case = copy.deepcopy(actual)
    per_exhibit_case["A"]["case_id"] = "CASE-OTHER"
    result = verify_manifest(manifest, per_exhibit_case)
    assert result["ok"] is False
    assert any("case mismatch" in m and "A" in m for m in result["mismatches"])


def test_verify_detects_nonsequential_page_range():
    exhibits = standard_exhibits()
    manifest = build_bundle(CASE, exhibits, now_iso=NOW)["manifest"]
    tampered = copy.deepcopy(manifest)
    tampered["exhibits"][1]["page_range"] = [40, 40]
    result = verify_manifest(tampered, actual_for(exhibits))
    assert result["ok"] is False
    assert any("page_range" in m and "B" in m for m in result["mismatches"])


# ---------------------------------------------------------------------------
# Redaction: text removed, hidden-text/re-extraction safety for text copies
# ---------------------------------------------------------------------------

def test_redact_text_case_insensitive_with_count_and_no_term_bytes():
    text = "John Smith met JOHN SMITH and john smith."
    redacted, count = redact_text(text, ["John Smith"])
    assert redacted == "[REDACTED] met [REDACTED] and [REDACTED]."
    assert count == 3
    assert "john smith" not in redacted.lower()
    for variant in (b"John Smith", b"JOHN SMITH", b"john smith"):
        assert variant not in redacted.encode("utf-8")
        assert variant.lower() not in redacted.encode("utf-8").lower()


def test_redact_text_term_split_by_extracted_whitespace():
    text = "John\n  Smith arrived\nfor the meeting."
    redacted, count = redact_text(text, ["John Smith"])
    assert redacted == "[REDACTED] arrived\nfor the meeting."
    assert count == 1
    assert "smith" not in redacted.lower()
    assert b"John" not in redacted.encode("utf-8")


def test_redact_text_regex_metacharacters_are_literal_and_longest_first():
    text = "price a+b (test) vs aab test"
    redacted, count = redact_text(text, ["a+b (test)"])
    assert redacted == "price [REDACTED] vs aab test"
    assert count == 1

    redacted, count = redact_text("John Smith", ["Smith", "John Smith"])
    assert redacted == "[REDACTED]"
    assert count == 1


def test_redact_text_empty_inputs():
    assert redact_text("unchanged", []) == ("unchanged", 0)
    assert redact_text("unchanged", ["", "   "]) == ("unchanged", 0)
    assert redact_text("", ["John"]) == ("", 0)


def test_redact_exhibit_text_excerpt_pages_original_unchanged():
    exhibit = make_exhibit(
        "A", 2,
        content_type="text/plain",
        text_excerpt_pages=["John Smith page one", "second page by John Smith"],
    )
    before = copy.deepcopy(exhibit)
    result = redact_exhibit(exhibit, ["John Smith"])
    assert exhibit == before  # original exhibit untouched
    assert result["supported"] is True
    assert result["requires_manual_redaction"] is False
    assert result["redaction_count"] == 2
    assert result["redacted_pages"] == [
        "[REDACTED] page one",
        "second page by [REDACTED]",
    ]
    # Hidden-text check: the term does not survive anywhere in the copy.
    assert "john smith" not in result["redacted_text"].lower()
    assert b"John Smith" not in result["redacted_text"].encode("utf-8")


def test_redact_exhibit_ingest_page_dicts_shape_preserved():
    exhibit = {
        "id": "ING",
        "sha256": synthetic_sha("ING"),
        "pages": [
            {"page_no": 1, "text": "SecretName here"},
            {"page_no": 2, "text": "nothing sensitive"},
        ],
    }
    result = redact_exhibit(exhibit, ["secretname"])
    assert result["supported"] is True
    assert result["redacted_pages"] == [
        {"page_no": 1, "text": "[REDACTED] here"},
        {"page_no": 2, "text": "nothing sensitive"},
    ]
    assert "secretname" not in result["redacted_text"].lower()


def test_redact_exhibit_pdf_binary_is_unsupported_and_fails_closed():
    exhibit = {
        "id": "P",
        "title": "Scanned notice",
        "sha256": synthetic_sha("P"),
        "pages": 2,
        "content_type": "application/pdf",
        "data": b"%PDF-1.4 binary John Smith hidden layer",
        "text_excerpt_pages": ["John Smith extract"],
    }
    before = copy.deepcopy(exhibit)
    result = redact_exhibit(exhibit, ["John Smith"])
    assert exhibit == before
    assert result["supported"] is False
    assert result["requires_manual_redaction"] is True
    assert result["redacted_text"] is None
    assert result["redacted_pages"] is None
    assert "John Smith" not in json.dumps(result)

    no_text = {"id": "X", "sha256": synthetic_sha("X"), "pages": 2}
    result = redact_exhibit(no_text, ["John"])
    assert result["supported"] is False
    assert result["requires_manual_redaction"] is True


# ---------------------------------------------------------------------------
# export_bundle_text: cover, index, extracts, cross-case rejection
# ---------------------------------------------------------------------------

def test_disclaimer_present_in_index_and_export():
    built = build_bundle(CASE, standard_exhibits(), now_iso=NOW)
    assert DISCLAIMER in built["index_html"]
    assert "DRAFT" in built["index_html"]

    text = export_bundle_text(built)
    assert DISCLAIMER in text
    assert "DRAFT" in text
    # Manifest-only export still works; excerpts are honestly absent.
    assert "No text excerpt available" in text
    assert "pages 1-3" in text and "pages 4-4" in text and "pages 5-8" in text


def test_export_text_cover_index_and_global_page_markers():
    full = [
        make_exhibit(
            "A", 3, title="Notice", case_id="CASE-1",
            text_excerpt_pages=["a-one", "a-two", "a-three"],
        ),
        make_exhibit(
            "B", 1, title="Statement", case_id="CASE-1",
            text_excerpt_pages=[{"page_no": 1, "text": "b-one"}],
        ),
    ]
    manifest = build_bundle(CASE, full, now_iso=NOW)["manifest"]
    bundle = {"case": CASE, "manifest": manifest, "exhibits": full}
    text = export_bundle_text(bundle)

    assert DISCLAIMER in text
    assert "Case: CASE-1" in text
    assert text.index("INDEX") < text.index("EXHIBITS")
    assert "1. A — Notice — pages 1-3 (3 pages)" in text
    assert "2. B — Statement — pages 4-4 (1 pages)" in text

    # Global markers: A occupies bundle pages 1-3, B's excerpt page -> 4.
    for marker in ("--- page 1 ---", "--- page 2 ---", "--- page 3 ---", "--- page 4 ---"):
        assert marker in text
    positions = [text.index(f"--- page {n} ---") for n in (1, 2, 3, 4)]
    assert positions == sorted(positions)
    assert "=== Exhibit B: Statement (pages 4-4) ===" in text
    assert "b-one" in text


def test_export_rejects_cross_case_exhibit():
    full = [
        make_exhibit("A", 1, case_id="CASE-1"),
        make_exhibit("B", 1, case_id="CASE-OTHER"),
    ]
    manifest = build_bundle(CASE, full[:1] + [make_exhibit("B", 1)], now_iso=NOW)["manifest"]
    bundle = {"case": CASE, "manifest": manifest, "exhibits": full}
    with pytest.raises(ValueError, match="unrelated case"):
        export_bundle_text(bundle)


def test_export_rejects_exhibit_not_in_manifest_and_bad_ranges():
    exhibits = standard_exhibits()
    manifest = build_bundle(CASE, exhibits, now_iso=NOW)["manifest"]

    bundle = {
        "case": CASE,
        "manifest": manifest,
        "exhibits": exhibits + [make_exhibit("Z", 1)],
    }
    with pytest.raises(ValueError, match="not in the bundle manifest"):
        export_bundle_text(bundle)

    tampered = copy.deepcopy(manifest)
    tampered["exhibits"][0]["page_range"] = [1, 9]
    with pytest.raises(ValueError, match="page_range"):
        export_bundle_text({"manifest": tampered, "exhibits": exhibits})


def test_package_reexports_public_api():
    for name in (
        "build_bundle", "verify_manifest", "redact_text",
        "redact_exhibit", "export_bundle_text",
    ):
        assert getattr(bundles_pkg, name) is globals()[name]
