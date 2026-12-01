"""PaddleOCR wrapper — CPU-only default for Win11 + RTX 5070 cuDNN mismatch."""

from __future__ import annotations

import io
import logging
from typing import List, Optional

from PIL import Image

from .config import apply_ocr_cpu_env
from .models import TextLine

logger = logging.getLogger(__name__)

_engine = None


def _import_paddleocr():
    apply_ocr_cpu_env()
    # Import only after env is set so paddle sees CUDA_VISIBLE_DEVICES=-1.
    from paddleocr import PaddleOCR  # type: ignore

    return PaddleOCR


def get_ocr_engine(lang: str = "en"):
    """Lazy singleton. Always CPU + MKLDNN off."""
    global _engine
    if _engine is not None:
        return _engine

    apply_ocr_cpu_env()
    PaddleOCR = _import_paddleocr()
    logger.info(
        "Initializing PaddleOCR on CPU "
        "(CUDA_VISIBLE_DEVICES=%s, FLAGS_use_mkldnn=%s)",
        __import__("os").environ.get("CUDA_VISIBLE_DEVICES"),
        __import__("os").environ.get("FLAGS_use_mkldnn"),
    )

    # PaddleOCR 3.x kwargs; fall back for 2.x if needed.
    try:
        _engine = PaddleOCR(
            lang=lang,
            device="cpu",
            enable_mkldnn=False,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
    except TypeError:
        # Older paddleocr API
        _engine = PaddleOCR(
            use_angle_cls=False,
            lang=lang,
            use_gpu=False,
            enable_mkldnn=False,
            show_log=False,
        )
    return _engine


def _quad_to_bbox(quad) -> tuple[float, float, float, float]:
    xs = [float(p[0]) for p in quad]
    ys = [float(p[1]) for p in quad]
    return min(xs), min(ys), max(xs), max(ys)


def _parse_ocr_result(result, page_index: int, scale: float) -> List[TextLine]:
    """Normalize PaddleOCR 2.x / 3.x result shapes into TextLine list (PDF coords)."""
    lines: List[TextLine] = []
    if result is None:
        return lines

    # PaddleOCR 3.x predict() may return list of dict-like page results.
    if isinstance(result, list) and result and isinstance(result[0], dict):
        page = result[0]
        texts = page.get("rec_texts") or page.get("texts") or []
        scores = page.get("rec_scores") or page.get("scores") or [1.0] * len(texts)
        polys = page.get("dt_polys") or page.get("rec_polys") or page.get("boxes") or []
        for text, score, poly in zip(texts, scores, polys):
            if not text or not str(text).strip():
                continue
            try:
                x0, y0, x1, y1 = _quad_to_bbox(poly)
            except Exception:
                continue
            # Image pixels → PDF points
            bbox = (x0 / scale, y0 / scale, x1 / scale, y1 / scale)
            h = max(1.0, bbox[3] - bbox[1])
            lines.append(
                TextLine(
                    text=str(text).strip(),
                    bbox=bbox,
                    page_index=page_index,
                    font_size=h * 0.85,
                    source="ocr",
                    confidence=float(score) if score is not None else 1.0,
                )
            )
        return lines

    # Classic 2.x: result = [ [ [box], (text, conf) ], ... ] per page
    page_items = result[0] if isinstance(result, list) and result else result
    if not page_items:
        return lines
    for item in page_items:
        try:
            box, payload = item[0], item[1]
            if isinstance(payload, (list, tuple)):
                text, conf = payload[0], float(payload[1]) if len(payload) > 1 else 1.0
            else:
                text, conf = str(payload), 1.0
            if not text or not str(text).strip():
                continue
            x0, y0, x1, y1 = _quad_to_bbox(box)
            bbox = (x0 / scale, y0 / scale, x1 / scale, y1 / scale)
            h = max(1.0, bbox[3] - bbox[1])
            lines.append(
                TextLine(
                    text=str(text).strip(),
                    bbox=bbox,
                    page_index=page_index,
                    font_size=h * 0.85,
                    source="ocr",
                    confidence=conf,
                )
            )
        except Exception as exc:
            logger.debug("Skip OCR item: %s", exc)
            continue
    return lines


def ocr_png_bytes(
    png_bytes: bytes,
    page_index: int,
    scale: float,
    lang: str = "en",
    engine=None,
) -> List[TextLine]:
    """Run OCR on a rendered page PNG; return lines in PDF coordinates."""
    engine = engine or get_ocr_engine(lang=lang)
    # Prefer predict() (3.x); fall back to ocr().
    result = None
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    # Many paddle builds accept ndarray or path; use ndarray for no temp file.
    import numpy as np

    arr = np.array(img)

    if hasattr(engine, "predict"):
        try:
            result = engine.predict(arr)
        except Exception as exc:
            logger.warning("PaddleOCR.predict failed (%s); trying ocr()", exc)
            result = None

    if result is None and hasattr(engine, "ocr"):
        try:
            result = engine.ocr(arr, cls=False)
        except TypeError:
            result = engine.ocr(arr)

    return _parse_ocr_result(result, page_index=page_index, scale=scale)


def reset_engine() -> None:
    """Test helper."""
    global _engine
    _engine = None
