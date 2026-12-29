"""Document ingest (Agent 10): content-sniffed text extraction from bytes."""

# NOTE: do NOT re-export the ``extract`` *function* here — it would shadow
# the ``app.modules.ingest.extract`` submodule attribute. Import the
# function from the submodule: ``from app.modules.ingest.extract import extract``.
from .extract import (
    MAX_DOCX_ENTRIES,
    MAX_DOCX_UNCOMPRESSED_BYTES,
    MAX_EXTRACTED_CHARS,
    MAX_INPUT_BYTES,
    MAX_PAGES,
    SCAN_PAGE_CHAR_THRESHOLD,
    ocr_pdf_page,
)

__all__ = [
    "ocr_pdf_page",
    "MAX_INPUT_BYTES",
    "MAX_PAGES",
    "MAX_EXTRACTED_CHARS",
    "MAX_DOCX_UNCOMPRESSED_BYTES",
    "MAX_DOCX_ENTRIES",
    "SCAN_PAGE_CHAR_THRESHOLD",
]
