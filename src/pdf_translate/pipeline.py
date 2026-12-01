"""End-to-end: PDF → lines → paragraphs → Grok → rebuilt Chinese PDF."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, List, Optional

from .config import TranslateConfig, apply_ocr_cpu_env
from .models import Paragraph, TextLine
from .pdf_io import (
    extract_native_lines,
    open_pdf,
    render_page_png,
    should_use_ocr,
)
from .rebuild_pdf import rebuild_pdf
from .segment import merge_lines_to_paragraphs
from .translate_grok import TranslationCancelled, translate_paragraphs

logger = logging.getLogger(__name__)

ProgressCb = Optional[Callable[[str, float], None]]  # message, fraction 0..1
CancelCb = Optional[Callable[[], bool]]


class PipelineCancelled(Exception):
    """User requested cancel; raised between pipeline stages / pages / paragraphs."""


def _emit(cb: ProgressCb, msg: str, frac: float) -> None:
    logger.info("%s (%.0f%%)", msg, frac * 100)
    if cb:
        cb(msg, max(0.0, min(1.0, frac)))


def _check_cancel(should_cancel: CancelCb) -> None:
    if should_cancel and should_cancel():
        raise PipelineCancelled("已取消")


def collect_page_lines(
    cfg: TranslateConfig,
    on_progress: ProgressCb = None,
    should_cancel: CancelCb = None,
) -> List[TextLine]:
    apply_ocr_cpu_env()
    doc = open_pdf(cfg.input_pdf)
    all_lines: List[TextLine] = []
    n = doc.page_count or 1
    ocr_engine = None

    try:
        for i in range(doc.page_count):
            _check_cancel(should_cancel)
            page = doc[i]
            use_ocr = should_use_ocr(page, cfg.force_ocr, cfg.min_native_chars)
            if use_ocr:
                if ocr_engine is None:
                    from .ocr import get_ocr_engine, ocr_png_bytes

                    ocr_engine = get_ocr_engine(lang="en")
                else:
                    from .ocr import ocr_png_bytes

                png, scale = render_page_png(page, dpi=cfg.ocr_dpi)
                lines = ocr_png_bytes(png, page_index=i, scale=scale, engine=ocr_engine)
                _emit(
                    on_progress,
                    f"OCR 第 {i + 1}/{doc.page_count} 頁（{len(lines)} 行）",
                    (i + 1) / n * 0.45,
                )
            else:
                lines = extract_native_lines(page, page_index=i)
                _emit(
                    on_progress,
                    f"文字層 第 {i + 1}/{doc.page_count} 頁（{len(lines)} 行）",
                    (i + 1) / n * 0.45,
                )
            all_lines.extend(lines)
    finally:
        doc.close()
    return all_lines


def run_pipeline(
    cfg: TranslateConfig,
    on_progress: ProgressCb = None,
    should_cancel: CancelCb = None,
    api_key: Optional[str] = None,
) -> Path:
    """Run full translation pipeline; return output path."""
    if not cfg.input_pdf.is_file():
        raise FileNotFoundError(f"找不到輸入 PDF：{cfg.input_pdf}")

    _emit(on_progress, "開始處理", 0.0)
    apply_ocr_cpu_env()
    _check_cancel(should_cancel)

    lines = collect_page_lines(cfg, on_progress=on_progress, should_cancel=should_cancel)
    _check_cancel(should_cancel)
    _emit(on_progress, f"已收集 {len(lines)} 行 — 合併段落", 0.48)

    paragraphs: List[Paragraph] = []
    by_page: dict[int, List[TextLine]] = {}
    for ln in lines:
        by_page.setdefault(ln.page_index, []).append(ln)
    for page_index in sorted(by_page):
        _check_cancel(should_cancel)
        paragraphs.extend(
            merge_lines_to_paragraphs(
                by_page[page_index],
                y_tolerance=cfg.line_y_tolerance,
                para_y_gap=cfg.para_y_gap,
                same_column_x_overlap=cfg.same_column_x_overlap,
            )
        )

    _emit(on_progress, f"{len(paragraphs)} 個段落 — 呼叫 Grok 翻譯", 0.52)

    def _tr_progress(msg: str) -> None:
        frac = 0.52
        try:
            part = msg.split()[-1]
            k, n = part.split("/")
            frac = 0.52 + 0.38 * (int(k) / max(1, int(n)))
            msg = f"翻譯中 {k}/{n}"
        except Exception:
            pass
        _emit(on_progress, msg, frac)

    try:
        translate_paragraphs(
            paragraphs,
            target_lang=cfg.target_lang,
            model=cfg.model,
            base_url=cfg.base_url,
            batch_size=cfg.batch_size,
            temperature=cfg.temperature,
            max_retries=cfg.max_retries,
            on_progress=_tr_progress,
            should_cancel=should_cancel,
            api_key=api_key,
        )
    except TranslationCancelled as exc:
        raise PipelineCancelled(str(exc) or "已取消") from exc

    _check_cancel(should_cancel)
    prefer_trad = cfg.target_lang.lower() in {"zh-hant", "zh-tw", "zh"}
    _emit(on_progress, "重建 PDF（覆蓋原字框並填入譯文）", 0.92)
    out = rebuild_pdf(
        cfg.input_pdf,
        cfg.output_pdf,
        paragraphs,
        cover_color=cfg.cover_color,
        prefer_traditional=prefer_trad,
    )
    _emit(on_progress, f"完成 → {out}", 1.0)
    return Path(out)
