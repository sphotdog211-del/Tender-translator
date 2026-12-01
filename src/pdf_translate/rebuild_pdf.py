"""Cover original text boxes and refill with translated text (layout-preserving)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

import fitz

from .models import Paragraph

logger = logging.getLogger(__name__)

# Prefer a CJK-capable font. PyMuPDF ships china-s / china-t / china-ss / china-ts
# as built-in CID fonts for simple Chinese insertion on many builds; we also try
# common Windows font files.
_FONT_CANDIDATES = [
    # Windows
    r"C:\Windows\Fonts\msyh.ttc",       # Microsoft YaHei
    r"C:\Windows\Fonts\msjh.ttc",       # Microsoft JhengHei (Traditional)
    r"C:\Windows\Fonts\mingliu.ttc",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\NotoSansCJKtc-Regular.otf",
    # Linux / CI fallbacks
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]


def resolve_cjk_fontfile(preferred: Optional[str] = None) -> Optional[str]:
    if preferred:
        p = Path(preferred)
        if p.is_file():
            return str(p)
    for path in _FONT_CANDIDATES:
        if Path(path).is_file():
            return path
    return None


def _fit_fontsize(
    page: fitz.Page,
    rect: fitz.Rect,
    text: str,
    fontname: str,
    fontfile: Optional[str],
    start_size: float,
    min_size: float = 4.0,
) -> float:
    """Shrink fontsize until text fits in rect (approximate via text_length / textbox)."""
    size = max(min_size, start_size)
    while size >= min_size:
        try:
            # Probe with a dry insert_textbox using an overlay annot approach:
            # PyMuPDF returns negative leftover if overflow when overflow=False...
            # We use text_length for single-line, else iterative shrink.
            tw = fitz.TextWriter(page.rect)
            # Estimate: average CJK char ≈ size points wide; ASCII ≈ 0.5*size
            avg = 0.0
            for ch in text:
                avg += size if ord(ch) > 127 else size * 0.55
            avg = avg or size
            lines_needed = max(1.0, avg / max(1.0, rect.width))
            height_needed = lines_needed * size * 1.25
            if height_needed <= rect.height and avg / lines_needed <= rect.width * 1.05:
                return size
        except Exception:
            pass
        size -= 0.5
    return min_size


def cover_and_write_paragraph(
    page: fitz.Page,
    para: Paragraph,
    *,
    cover_color: Tuple[float, float, float] = (1, 1, 1),
    fontfile: Optional[str] = None,
    fontname: str = "china-t",
) -> None:
    """White-out original bbox then insert translated text scaled to fit."""
    text = (para.translated or "").strip()
    if not text:
        return

    x0, y0, x1, y1 = para.bbox
    # Small padding so edges of glyphs are covered.
    pad = 1.0
    rect = fitz.Rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad)
    rect = rect & page.rect  # clip to page

    shape = page.new_shape()
    shape.draw_rect(rect)
    shape.finish(color=cover_color, fill=cover_color, width=0)
    shape.commit()

    start = max(6.0, float(para.font_size or 11.0))
    fontsize = _fit_fontsize(
        page, rect, text, fontname=fontname, fontfile=fontfile, start_size=start
    )

    # insert_textbox returns unused height leftover (>=0 success, <0 overflow).
    kwargs = {
        "fontsize": fontsize,
        "color": (0, 0, 0),
        "align": fitz.TEXT_ALIGN_LEFT,
    }
    if fontfile:
        kwargs["fontfile"] = fontfile
        kwargs["fontname"] = "cjk"
    else:
        # Built-in CID fonts: china-t ≈ Traditional, china-s ≈ Simplified.
        kwargs["fontname"] = fontname

    leftover = page.insert_textbox(rect, text, **kwargs)
    # If overflow, shrink and retry a few times.
    tries = 0
    while leftover < 0 and fontsize > 4.0 and tries < 12:
        fontsize -= 0.5
        # Re-cover (previous insert may have partially drawn)
        shape = page.new_shape()
        shape.draw_rect(rect)
        shape.finish(color=cover_color, fill=cover_color, width=0)
        shape.commit()
        kwargs["fontsize"] = fontsize
        leftover = page.insert_textbox(rect, text, **kwargs)
        tries += 1

    if leftover < 0:
        logger.warning(
            "Text still overflows on page %s bbox %s (fontsize=%.1f)",
            para.page_index + 1,
            para.bbox,
            fontsize,
        )


def rebuild_pdf(
    src_path: Path | str,
    dst_path: Path | str,
    paragraphs: Sequence[Paragraph],
    *,
    cover_color: Tuple[float, float, float] = (1, 1, 1),
    fontfile: Optional[str] = None,
    prefer_traditional: bool = True,
) -> Path:
    """
    Copy source PDF (keeps images/vector art), cover text boxes, write translations.
    Images are preserved because we only paint rectangles + text over the content stream.
    """
    src = Path(src_path)
    dst = Path(dst_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    fontfile = fontfile or resolve_cjk_fontfile()
    fontname = "china-t" if prefer_traditional else "china-s"

    doc = fitz.open(str(src))
    by_page: dict[int, List[Paragraph]] = {}
    for p in paragraphs:
        by_page.setdefault(p.page_index, []).append(p)

    for page_index in range(doc.page_count):
        page = doc[page_index]
        for para in by_page.get(page_index, []):
            cover_and_write_paragraph(
                page,
                para,
                cover_color=cover_color,
                fontfile=fontfile,
                fontname=fontname,
            )

    doc.save(str(dst), deflate=True, garbage=3)
    doc.close()
    return dst
