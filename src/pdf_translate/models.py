"""Shared geometry / text units for the translate pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

BBox = Tuple[float, float, float, float]  # x0, y0, x1, y1 (PDF top-left origin via PyMuPDF)


@dataclass
class TextLine:
    """One visual line (native span group or OCR line)."""

    text: str
    bbox: BBox
    page_index: int
    font_size: float = 11.0
    source: str = "native"  # native | ocr
    confidence: float = 1.0

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def width(self) -> float:
        return max(0.0, self.x1 - self.x0)

    @property
    def height(self) -> float:
        return max(0.0, self.y1 - self.y0)

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0


@dataclass
class Paragraph:
    """Merged reading unit sent to the translation API."""

    text: str
    bbox: BBox
    page_index: int
    lines: List[TextLine] = field(default_factory=list)
    font_size: float = 11.0
    translated: Optional[str] = None
    source: str = "native"

    @property
    def width(self) -> float:
        return max(0.0, self.bbox[2] - self.bbox[0])

    @property
    def height(self) -> float:
        return max(0.0, self.bbox[3] - self.bbox[1])
