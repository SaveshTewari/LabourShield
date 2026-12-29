from pypdf import PdfReader
import io

from app.core.pdfexport import text_to_pdf


def test_pdf_roundtrip_text_and_parens():
    data = text_to_pdf("Hello (world) \\ test\nSecond line", "t")
    assert data.startswith(b"%PDF-")
    reader = PdfReader(io.BytesIO(data))
    text = reader.pages[0].extract_text()
    assert "Hello" in text and "Second line" in text


def test_pdf_multipage():
    data = text_to_pdf("\n".join(f"line {i}" for i in range(200)))
    reader = PdfReader(io.BytesIO(data))
    assert len(reader.pages) >= 4
