"""Line → paragraph merge and reading-order heuristics."""

from __future__ import annotations

import re
from typing import List, Sequence

from .models import BBox, Paragraph, TextLine


_SOFT_HYPHEN = re.compile(r"(\w)-\s*$")
_END_SENTENCE = re.compile(r'[.!?…"”」』）)\]]$')


def _x_overlap_ratio(a: TextLine, b: TextLine) -> float:
    left = max(a.x0, b.x0)
    right = min(a.x1, b.x1)
    overlap = max(0.0, right - left)
    denom = min(a.width, b.width) or 1.0
    return overlap / denom


def _union_bbox(boxes: Sequence[BBox]) -> BBox:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def sort_reading_order(lines: List[TextLine], column_gap: float = 40.0) -> List[TextLine]:
    """
    Rough multi-column aware order: cluster by x-center into columns (left→right),
    then top→bottom within each column.
    """
    if not lines:
        return []
    # Single-column fast path when all lines heavily overlap in x.
    widths = [ln.width for ln in lines if ln.width > 0]
    page_span = max(ln.x1 for ln in lines) - min(ln.x0 for ln in lines)
    avg_w = sum(widths) / len(widths) if widths else page_span
    if page_span < avg_w * 1.6:
        return sorted(lines, key=lambda ln: (ln.y0, ln.x0))

    # Greedy column clustering by x-center.
    ordered = sorted(lines, key=lambda ln: ln.cx)
    columns: List[List[TextLine]] = []
    for ln in ordered:
        placed = False
        for col in columns:
            # Compare to column median cx
            cxs = sorted(c.cx for c in col)
            med = cxs[len(cxs) // 2]
            if abs(ln.cx - med) <= column_gap:
                col.append(ln)
                placed = True
                break
        if not placed:
            columns.append([ln])

    columns.sort(key=lambda col: sum(c.cx for c in col) / len(col))
    out: List[TextLine] = []
    for col in columns:
        out.extend(sorted(col, key=lambda ln: (ln.y0, ln.x0)))
    return out


def _join_line_text(prev: str, nxt: str) -> str:
    """Merge wrapped lines; heal soft hyphens."""
    prev_r = prev.rstrip()
    nxt_l = nxt.lstrip()
    m = _SOFT_HYPHEN.search(prev_r)
    if m:
        return prev_r[: m.start(1) + len(m.group(1))] + nxt_l
    if prev_r.endswith("-") and nxt_l and nxt_l[0].islower():
        return prev_r[:-1] + nxt_l
    if prev_r and not prev_r.endswith(" "):
        return prev_r + " " + nxt_l
    return prev_r + nxt_l


def merge_lines_to_paragraphs(
    lines: List[TextLine],
    *,
    y_tolerance: float = 4.0,
    para_y_gap: float = 10.0,
    same_column_x_overlap: float = 0.35,
) -> List[Paragraph]:
    """
    Merge visual lines into paragraphs for translation.
    - Same-line near-duplicates collapsed by y-center proximity already assumed sorted.
    - Soft hyphens removed across wraps.
    - New paragraph when vertical gap is large, x-overlap is weak, or previous line
      clearly ended a sentence and indent jumps.
    """
    ordered = sort_reading_order(lines)
    if not ordered:
        return []

    paragraphs: List[Paragraph] = []
    bucket: List[TextLine] = [ordered[0]]

    def flush() -> None:
        nonlocal bucket
        if not bucket:
            return
        text = bucket[0].text
        for ln in bucket[1:]:
            text = _join_line_text(text, ln.text)
        text = re.sub(r"[ \t]+", " ", text).strip()
        if not text:
            bucket = []
            return
        bbox = _union_bbox([ln.bbox for ln in bucket])
        font_size = sum(ln.font_size for ln in bucket) / len(bucket)
        source = bucket[0].source
        paragraphs.append(
            Paragraph(
                text=text,
                bbox=bbox,
                page_index=bucket[0].page_index,
                lines=list(bucket),
                font_size=font_size,
                source=source,
            )
        )
        bucket = []

    for ln in ordered[1:]:
        prev = bucket[-1]
        v_gap = ln.y0 - prev.y1
        # Near-duplicate / same visual line
        if abs(ln.cy - prev.cy) <= y_tolerance and _x_overlap_ratio(prev, ln) > 0.1:
            # Prefer longer text if overlapping OCR garbage
            if len(ln.text) > len(prev.text):
                bucket[-1] = ln
            continue

        overlap = _x_overlap_ratio(prev, ln)
        new_para = False
        if v_gap > para_y_gap:
            new_para = True
        elif overlap < same_column_x_overlap and abs(ln.x0 - prev.x0) > 20:
            new_para = True
        elif _END_SENTENCE.search(prev.text.rstrip()) and (ln.x0 - prev.x0) > 15 and v_gap > 2:
            new_para = True

        if new_para:
            flush()
            bucket = [ln]
        else:
            bucket.append(ln)

    flush()
    return paragraphs
