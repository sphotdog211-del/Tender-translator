"""PDF read helpers via PyMuPDF (fitz)."""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import fitz  # PyMuPDF

from .models import TextLine


def open_pdf(path: Path | str) -> fitz.Document:
    return fitz.open(str(path))


def page_native_char_count(page: fitz.Page) -> int:
    """Rough signal for whether a usable text layer exists."""
    try:
        text = page.get_text("text") or ""
    except Exception:
        return 0
    return sum(1 for ch in text if not ch.isspace())


def extract_native_lines(page: fitz.Page, page_index: int) -> List[TextLine]:
    """Extract visual lines from the native text layer with bboxes."""
    lines: List[TextLine] = []
    data = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)
    for block in data.get("blocks", []):
        if block.get("type", 0) != 0:
            continue  # skip image blocks
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            if not spans:
                continue
            parts: List[str] = []
            sizes: List[float] = []
            x0 = y0 = float("inf")
            x1 = y1 = float("-inf")
            for span in spans:
                t = span.get("text") or ""
                if not t.strip():
                    # still expand bbox for whitespace-only? skip
                    continue
                parts.append(t)
                sizes.append(float(span.get("size") or 11.0))
                bx0, by0, bx1, by1 = span["bbox"]
                x0 = min(x0, bx0)
                y0 = min(y0, by0)
                x1 = max(x1, bx1)
                y1 = max(y1, by1)
            text = "".join(parts).strip()
            if not text or x0 == float("inf"):
                continue
            font_size = sum(sizes) / len(sizes) if sizes else 11.0
            lines.append(
                TextLine(
                    text=text,
                    bbox=(float(x0), float(y0), float(x1), float(y1)),
                    page_index=page_index,
                    font_size=font_size,
                    source="native",
                )
            )
    return lines


def render_page_png(page: fitz.Page, dpi: int = 200) -> Tuple[bytes, float]:
    """Rasterize page to PNG bytes. Returns (png_bytes, scale = dpi/72)."""
    scale = dpi / 72.0
    mat = fitz.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    return pix.tobytes("png"), scale


def should_use_ocr(page: fitz.Page, force_ocr: bool, min_native_chars: int) -> bool:
    if force_ocr:
        return True
    return page_native_char_count(page) < min_native_chars
