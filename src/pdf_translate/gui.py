"""中文桌面操作面板：選檔、參數、進度日誌、開始／取消。"""

from __future__ import annotations

import logging
import os
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Optional

from .config import DEFAULT_MODEL, DEFAULT_TARGET_LANG, TranslateConfig, apply_ocr_cpu_env
from .pipeline import PipelineCancelled, run_pipeline

# Display labels → lang codes (never log API keys)
_LANG_CHOICES = (
    ("繁體中文", "zh-Hant"),
    ("简体中文", "zh-Hans"),
)
_LANG_BY_LABEL = {label: code for label, code in _LANG_CHOICES}
_LABEL_BY_LANG = {code: label for label, code in _LANG_CHOICES}


class GuiLogHandler(logging.Handler):
    """Forward logger records into the panel log (redacts anything looking like a key)."""

    def __init__(self, append_fn) -> None:
        super().__init__(level=logging.INFO)
        self._append = append_fn

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            low = msg.lower()
            if "api_key" in low or "xai-" in low or "bearer " in low:
                msg = "[已省略可能含金鑰的日誌]"
            self._append(msg)
        except Exception:
            self.handleError(record)


class App(ttk.Frame):
    def __init__(self, master: tk.Tk) -> None:
        super().__init__(master, padding=14)
        self.master.title("翻譯 tender — PDF 翻譯控制台")
        self.master.minsize(720, 560)
        self.pack(fill=tk.BOTH, expand=True)

        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        # Optional UI override; empty → use GROK_API_KEY / XAI_API_KEY from env
        self.api_key_var = tk.StringVar()
        default_label = _LABEL_BY_LANG.get(DEFAULT_TARGET_LANG, "繁體中文")
        self.lang_label_var = tk.StringVar(value=default_label)
        self.model_var = tk.StringVar(value=os.environ.get("GROK_MODEL", DEFAULT_MODEL))
        self.force_ocr_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="就緒 — 請選擇輸入 PDF")
        self.progress = tk.DoubleVar(value=0.0)

        self._worker: Optional[threading.Thread] = None
        self._cancel = threading.Event()
        self._running = False

        self._build()
        self._wire_logging()
        self._log("控制台已啟動。OCR 預設 CPU（CUDA_VISIBLE_DEVICES=-1）。")
        env_hint = "已偵測環境 API Key" if (
            os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY")
        ) else "尚未設定環境變數 GROK_API_KEY／XAI_API_KEY（可在下方臨時填入）"
        self._log(env_hint)

    def _build(self) -> None:
        # —— 檔案 ——
        files = ttk.LabelFrame(self, text="檔案", padding=10)
        files.grid(row=0, column=0, sticky=tk.EW)
        files.columnconfigure(1, weight=1)

        ttk.Label(files, text="輸入 PDF").grid(row=0, column=0, sticky=tk.W)
        ttk.Entry(files, textvariable=self.input_var).grid(
            row=0, column=1, sticky=tk.EW, padx=6
        )
        ttk.Button(files, text="瀏覽…", command=self._pick_input, width=10).grid(
            row=0, column=2
        )

        ttk.Label(files, text="輸出 PDF").grid(row=1, column=0, sticky=tk.W, pady=(8, 0))
        ttk.Entry(files, textvariable=self.output_var).grid(
            row=1, column=1, sticky=tk.EW, padx=6, pady=(8, 0)
        )
        ttk.Button(files, text="瀏覽…", command=self._pick_output, width=10).grid(
            row=1, column=2, pady=(8, 0)
        )

        # —— 翻譯設定 ——
        opts = ttk.LabelFrame(self, text="翻譯設定", padding=10)
        opts.grid(row=1, column=0, sticky=tk.EW, pady=(12, 0))
        opts.columnconfigure(1, weight=1)

        ttk.Label(opts, text="GROK_API_KEY").grid(row=0, column=0, sticky=tk.W)
        self.api_entry = ttk.Entry(opts, textvariable=self.api_key_var, show="*")
        self.api_entry.grid(row=0, column=1, sticky=tk.EW, padx=6)
        ttk.Label(opts, text="可選覆寫；空白則用環境變數").grid(
            row=0, column=2, sticky=tk.W
        )

        ttk.Label(opts, text="中文變體").grid(row=1, column=0, sticky=tk.W, pady=(8, 0))
        lang = ttk.Combobox(
            opts,
            textvariable=self.lang_label_var,
            values=[label for label, _ in _LANG_CHOICES],
            state="readonly",
            width=16,
        )
        lang.grid(row=1, column=1, sticky=tk.W, padx=6, pady=(8, 0))

        ttk.Label(opts, text="模型名稱").grid(row=2, column=0, sticky=tk.W, pady=(8, 0))
        ttk.Entry(opts, textvariable=self.model_var, width=24).grid(
            row=2, column=1, sticky=tk.W, padx=6, pady=(8, 0)
        )
        ttk.Checkbutton(opts, text="強制整份 OCR", variable=self.force_ocr_var).grid(
            row=2, column=2, sticky=tk.W, pady=(8, 0)
        )

        # —— 操作 ——
        actions = ttk.Frame(self)
        actions.grid(row=2, column=0, sticky=tk.EW, pady=(12, 0))
        self.start_btn = ttk.Button(actions, text="開始翻譯", command=self._start)
        self.start_btn.pack(side=tk.LEFT)
        self.cancel_btn = ttk.Button(
            actions, text="取消", command=self._cancel_run, state=tk.DISABLED
        )
        self.cancel_btn.pack(side=tk.LEFT, padx=(8, 0))
        ttk.Button(actions, text="清空日誌", command=self._clear_log).pack(side=tk.RIGHT)

        ttk.Progressbar(self, variable=self.progress, maximum=100).grid(
            row=3, column=0, sticky=tk.EW, pady=(10, 0)
        )
        ttk.Label(self, textvariable=self.status_var).grid(
            row=4, column=0, sticky=tk.W, pady=(6, 0)
        )

        # —— 進度日誌 ——
        log_frame = ttk.LabelFrame(self, text="進度日誌", padding=8)
        log_frame.grid(row=5, column=0, sticky=tk.NSEW, pady=(12, 0))
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_text = scrolledtext.ScrolledText(
            log_frame, height=14, wrap=tk.WORD, state=tk.DISABLED
        )
        self.log_text.grid(row=0, column=0, sticky=tk.NSEW)

        hint = (
            "說明：金鑰不會寫入日誌。取消會在頁面／段落之間生效"
            "（進行中的單次 API 呼叫會跑完再停）。OCR 使用本機 PaddleOCR CPU。"
        )
        ttk.Label(self, text=hint, foreground="#444", wraplength=680).grid(
            row=6, column=0, sticky=tk.W, pady=(10, 0)
        )

        self.columnconfigure(0, weight=1)
        self.rowconfigure(5, weight=1)

    def _wire_logging(self) -> None:
        handler = GuiLogHandler(lambda msg: self.master.after(0, lambda m=msg: self._log(m)))
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logging.getLogger("pdf_translate").addHandler(handler)
        logging.getLogger("pdf_translate").setLevel(logging.INFO)

    def _log(self, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.insert(tk.END, f"[{ts}] {message}\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _clear_log(self) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def _pick_input(self) -> None:
        path = filedialog.askopenfilename(
            title="選擇輸入 PDF",
            filetypes=[("PDF 檔案", "*.pdf"), ("所有檔案", "*.*")],
        )
        if not path:
            return
        self.input_var.set(path)
        self._log(f"已選輸入：{path}")
        if not self.output_var.get().strip():
            p = Path(path)
            out = str(p.with_name(p.stem + ".zh.pdf"))
            self.output_var.set(out)
            self._log(f"預設輸出：{out}")

    def _pick_output(self) -> None:
        path = filedialog.asksaveasfilename(
            title="選擇輸出 PDF",
            defaultextension=".pdf",
            filetypes=[("PDF 檔案", "*.pdf")],
        )
        if path:
            self.output_var.set(path)
            self._log(f"已選輸出：{path}")

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.start_btn.configure(state=tk.DISABLED if running else tk.NORMAL)
        self.cancel_btn.configure(state=tk.NORMAL if running else tk.DISABLED)
        # Lock key field while running so user doesn't edit mid-flight
        self.api_entry.configure(state=tk.DISABLED if running else tk.NORMAL)

    def _start(self) -> None:
        if self._worker and self._worker.is_alive():
            messagebox.showinfo("進行中", "翻譯仍在執行。若要停止請按「取消」。")
            return

        inp = self.input_var.get().strip()
        out = self.output_var.get().strip()
        if not inp or not Path(inp).is_file():
            messagebox.showerror("錯誤", "請選擇有效的輸入 PDF。")
            return
        if not out:
            messagebox.showerror("錯誤", "請指定輸出路徑。")
            return

        api_override = self.api_key_var.get().strip()
        has_env = bool(
            (os.environ.get("GROK_API_KEY") or os.environ.get("XAI_API_KEY") or "").strip()
        )
        if not api_override and not has_env:
            messagebox.showerror(
                "缺少 API Key",
                "請在「GROK_API_KEY」欄填入，或先設定環境變數 GROK_API_KEY／XAI_API_KEY。",
            )
            return

        lang_code = _LANG_BY_LABEL.get(
            self.lang_label_var.get().strip(), DEFAULT_TARGET_LANG
        )
        model = self.model_var.get().strip() or DEFAULT_MODEL

        apply_ocr_cpu_env()
        cfg = TranslateConfig(
            input_pdf=Path(inp),
            output_pdf=Path(out),
            target_lang=lang_code,
            force_ocr=bool(self.force_ocr_var.get()),
        )
        cfg.model = model

        self._cancel.clear()
        self._set_running(True)
        self.progress.set(0)
        self.status_var.set("啟動中…")
        self._log(
            f"開始：{Path(inp).name} → {Path(out).name}｜{self.lang_label_var.get()}｜模型={model}"
            f"｜API={'介面覆寫' if api_override else '環境變數'}"
        )

        def work() -> None:
            try:

                def on_progress(msg: str, frac: float) -> None:
                    self.master.after(0, lambda m=msg, f=frac: self._update_progress(m, f))

                result = run_pipeline(
                    cfg,
                    on_progress=on_progress,
                    should_cancel=self._cancel.is_set,
                    api_key=api_override or None,
                )
                self.master.after(0, lambda: self._done(True, str(result)))
            except PipelineCancelled:
                self.master.after(0, lambda: self._done(False, "已取消", cancelled=True))
            except Exception as exc:
                # Never include secrets; str(exc) from openai might echo headers rarely — scrub.
                detail = str(exc)
                if api_override and api_override in detail:
                    detail = detail.replace(api_override, "***")
                self.master.after(0, lambda d=detail: self._done(False, d))

        self._worker = threading.Thread(target=work, daemon=True)
        self._worker.start()

    def _cancel_run(self) -> None:
        if not self._running:
            return
        self._cancel.set()
        self.status_var.set("正在取消（等待目前步驟結束）…")
        self._log("已請求取消 — 將在頁面／段落邊界停止")

    def _update_progress(self, msg: str, frac: float) -> None:
        self.progress.set(frac * 100)
        self.status_var.set(msg)
        self._log(msg)

    def _done(self, ok: bool, detail: str, cancelled: bool = False) -> None:
        self._set_running(False)
        if cancelled:
            self.status_var.set("已取消")
            self._log("任務已取消")
            return
        if ok:
            self.progress.set(100)
            self.status_var.set(f"完成：{detail}")
            self._log(f"完成：{detail}")
            messagebox.showinfo("完成", f"已寫出：\n{detail}")
        else:
            self.status_var.set(f"失敗：{detail}")
            self._log(f"失敗：{detail}")
            messagebox.showerror("失敗", detail)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    apply_ocr_cpu_env()
    root = tk.Tk()
    try:
        ttk.Style().theme_use("vista")
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
