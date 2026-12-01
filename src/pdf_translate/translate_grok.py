"""Grok / xAI chat-completions translation (OpenAI-compatible)."""

from __future__ import annotations

import logging
import time
from typing import Callable, List, Optional, Sequence

from openai import OpenAI

from .config import DEFAULT_BASE_URL, DEFAULT_MODEL, resolve_api_key
from .models import Paragraph

logger = logging.getLogger(__name__)

ProgressCb = Optional[Callable[[str], None]]
CancelCb = Optional[Callable[[], bool]]


class TranslationCancelled(Exception):
    """Raised when the caller requests cancel between paragraph API calls."""


LANG_LABELS = {
    "zh-Hant": "Traditional Chinese (繁體中文)",
    "zh-Hans": "Simplified Chinese (简体中文)",
    "zh-TW": "Traditional Chinese (繁體中文)",
    "zh-CN": "Simplified Chinese (简体中文)",
    "zh": "Traditional Chinese (繁體中文)",
}


def _lang_label(code: str) -> str:
    return LANG_LABELS.get(code, code)


def build_client(
    api_key: Optional[str] = None,
    base_url: str = DEFAULT_BASE_URL,
) -> OpenAI:
    key = api_key or resolve_api_key()
    return OpenAI(api_key=key, base_url=base_url.rstrip("/"))


def _system_prompt(target_lang: str) -> str:
    label = _lang_label(target_lang)
    return (
        "You are a professional translator for tender / procurement / technical documents. "
        f"Translate the user's English (or mixed) text into {label}. "
        "Preserve numbers, codes, clause references, units, and proper nouns when appropriate. "
        "Do not add explanations, markdown, or quotes — return only the translation. "
        "Keep a formal register suitable for bidding documents."
    )


def translate_texts(
    texts: Sequence[str],
    *,
    target_lang: str = "zh-Hant",
    model: str = DEFAULT_MODEL,
    base_url: str = DEFAULT_BASE_URL,
    temperature: float = 0.2,
    max_retries: int = 3,
    client: Optional[OpenAI] = None,
    on_progress: ProgressCb = None,
    should_cancel: CancelCb = None,
) -> List[str]:
    """Translate a list of independent strings; returns same-length list."""
    if not texts:
        return []
    client = client or build_client(base_url=base_url)
    out: List[str] = []
    total = len(texts)
    for i, src in enumerate(texts):
        if should_cancel and should_cancel():
            raise TranslationCancelled("Translation cancelled by user")
        if not src or not src.strip():
            out.append(src)
            continue
        translated = _translate_one(
            client,
            src,
            target_lang=target_lang,
            model=model,
            temperature=temperature,
            max_retries=max_retries,
        )
        out.append(translated)
        if on_progress:
            on_progress(f"Translated {i + 1}/{total}")
    return out


def _translate_one(
    client: OpenAI,
    text: str,
    *,
    target_lang: str,
    model: str,
    temperature: float,
    max_retries: int,
) -> str:
    last_err: Optional[Exception] = None
    for attempt in range(max_retries):
        try:
            resp = client.chat.completions.create(
                model=model,
                temperature=temperature,
                messages=[
                    {"role": "system", "content": _system_prompt(target_lang)},
                    {"role": "user", "content": text},
                ],
            )
            content = (resp.choices[0].message.content or "").strip()
            if content:
                return content
            raise RuntimeError("Empty translation response")
        except Exception as exc:
            last_err = exc
            wait = 1.5 * (2**attempt)
            logger.warning(
                "Grok translate attempt %s failed: %s; retry in %.1fs",
                attempt + 1,
                exc,
                wait,
            )
            time.sleep(wait)
    raise RuntimeError(f"Grok translation failed after {max_retries} retries: {last_err}")


def translate_paragraphs(
    paragraphs: List[Paragraph],
    *,
    target_lang: str = "zh-Hant",
    model: str = DEFAULT_MODEL,
    base_url: str = DEFAULT_BASE_URL,
    batch_size: int = 8,
    temperature: float = 0.2,
    max_retries: int = 3,
    on_progress: ProgressCb = None,
    should_cancel: CancelCb = None,
    api_key: Optional[str] = None,
) -> List[Paragraph]:
    """
    Translate paragraphs in small batches.
    For reliability we still call one paragraph per request (tenders are sensitive to
    mis-alignment); batch_size only controls progress granularity / future parallel hooks.
    """
    del batch_size  # reserved for future parallel batches
    client = build_client(api_key=api_key, base_url=base_url)
    texts = [p.text for p in paragraphs]
    translations = translate_texts(
        texts,
        target_lang=target_lang,
        model=model,
        base_url=base_url,
        temperature=temperature,
        max_retries=max_retries,
        client=client,
        on_progress=on_progress,
        should_cancel=should_cancel,
    )
    for para, zh in zip(paragraphs, translations):
        para.translated = zh
    return paragraphs
