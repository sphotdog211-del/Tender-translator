"""Runtime configuration — API keys only from environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load .env from CWD if present (never required).
load_dotenv()

DEFAULT_MODEL = "grok-4.7"
DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_TARGET_LANG = "zh-Hant"  # Traditional Chinese


def resolve_api_key() -> str:
    """Return GROK_API_KEY or XAI_API_KEY. Never hardcode."""
    key = (os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError(
            "Missing API key. Set environment variable GROK_API_KEY or XAI_API_KEY "
            "(see .env.example). Do not put the key in source code."
        )
    return key


@dataclass
class TranslateConfig:
    """End-to-end pipeline options."""

    input_pdf: Path
    output_pdf: Path
    target_lang: str = DEFAULT_TARGET_LANG
    model: str = field(default_factory=lambda: os.environ.get("GROK_MODEL", DEFAULT_MODEL))
    base_url: str = field(
        default_factory=lambda: os.environ.get("GROK_BASE_URL", DEFAULT_BASE_URL)
    )
    force_ocr: bool = False
    min_native_chars: int = 40
    ocr_dpi: int = 200
    batch_size: int = 8
    max_retries: int = 3
    temperature: float = 0.2
    font_name: str = "china-s"  # PyMuPDF CJK built-in fallback name used when inserting
    cover_color: tuple[float, float, float] = (1.0, 1.0, 1.0)
    # Soft hyphen / line merge thresholds (PDF points)
    line_y_tolerance: float = 4.0
    para_y_gap: float = 10.0
    same_column_x_overlap: float = 0.35

    def __post_init__(self) -> None:
        self.input_pdf = Path(self.input_pdf)
        self.output_pdf = Path(self.output_pdf)
        lang = (os.environ.get("TARGET_LANG") or self.target_lang or DEFAULT_TARGET_LANG).strip()
        self.target_lang = lang


def apply_ocr_cpu_env() -> None:
    """Force PaddleOCR onto CPU — required on the verified Win11 + RTX 5070 box."""
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1")
    os.environ.setdefault("FLAGS_use_mkldnn", "0")
    # Keep visible devices forced even if user had CUDA set elsewhere for other tools.
    if os.environ.get("OCR_FORCE_CPU", "1") not in ("0", "false", "False"):
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
        os.environ["FLAGS_use_mkldnn"] = "0"
