"""Command-line entry: pdf-translate."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import DEFAULT_MODEL, DEFAULT_TARGET_LANG, TranslateConfig, apply_ocr_cpu_env
from .pipeline import run_pipeline


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pdf-translate",
        description="Translate PDF to Chinese PDF (PaddleOCR CPU + Grok API, layout refill).",
    )
    p.add_argument("input", nargs="?", help="Input PDF path")
    p.add_argument("-o", "--output", help="Output PDF path (default: <input>.zh.pdf)")
    p.add_argument(
        "--lang",
        default=DEFAULT_TARGET_LANG,
        help=f"Target language code (default: {DEFAULT_TARGET_LANG}; use zh-Hans for Simplified)",
    )
    p.add_argument("--model", default=None, help=f"Grok model (default: {DEFAULT_MODEL} or GROK_MODEL)")
    p.add_argument("--force-ocr", action="store_true", help="OCR every page even if text layer exists")
    p.add_argument("--dpi", type=int, default=200, help="OCR render DPI (default 200)")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--gui", action="store_true", help="Launch desktop GUI instead of CLI run")
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.gui or (not args.input and not args.output):
        # No positional → open GUI when invoked bare.
        if args.gui or args.input is None:
            from .gui import main as gui_main

            gui_main()
            return 0

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    apply_ocr_cpu_env()

    input_pdf = Path(args.input)
    if not args.output:
        output_pdf = input_pdf.with_suffix("").with_name(input_pdf.stem + ".zh.pdf")
    else:
        output_pdf = Path(args.output)

    cfg = TranslateConfig(
        input_pdf=input_pdf,
        output_pdf=output_pdf,
        target_lang=args.lang,
        force_ocr=args.force_ocr,
        ocr_dpi=args.dpi,
    )
    if args.model:
        cfg.model = args.model

    def on_progress(msg: str, frac: float) -> None:
        print(f"[{frac * 100:5.1f}%] {msg}", flush=True)

    try:
        out = run_pipeline(cfg, on_progress=on_progress)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
