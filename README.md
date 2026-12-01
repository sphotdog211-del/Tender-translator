# 翻譯 tender — 本機 PDF → 中文 PDF

英文／掃描 PDF → **PaddleOCR（本機 CPU）** → **Grok / xAI API** → 依原 bbox 回填的中文 PDF。

適用環境：Windows 11、既有 `D:\paddle-env`（已裝 PaddleOCR）。本機 RTX 5070 有 cuDNN 不符，**OCR 預設強制 CPU**。

---

## 功能

| 項目 | 說明 |
|------|------|
| 輸入 | PDF（文字層或掃描） |
| 輸出 | 中文 PDF（白底蓋原字框 → 縮放插入譯文；圖片保留） |
| OCR | PaddleOCR，預設 CPU |
| 翻譯 | `https://api.x.ai/v1` Chat Completions（OpenAI 相容） |
| UI | CLI + 中文桌面控制台（選檔／金鑰覆寫／繁简／模型／進度日誌／取消） |
| 預設語言 | 繁體中文（`zh-Hant`，可改 `zh-Hans`） |

---

## 安裝（建議用既有 `D:\paddle-env`）

**PowerShell／cmd 僅安裝時需要一次。** 安裝完成後日常請雙擊 `啟動翻譯.bat`（見下方「執行」）。

在 **PowerShell** 或 **cmd**：

```bat
D:\paddle-env\Scripts\activate
cd <本專案目錄>
python -m pip install -U pip
python -m pip install -r requirements.txt
python -m pip install -e .
```

若 `paddlepaddle` / `paddleocr` 已在該環境，不必重裝。若新環境才需要：

```bat
python -m pip install paddlepaddle paddleocr
```

### OCR CPU 環境變數（務必）

本機已驗證 GPU 路徑會因 cuDNN 不符失敗。程式會自動設定，亦可手動：

```bat
set CUDA_VISIBLE_DEVICES=-1
set FLAGS_use_mkldnn=0
```

PowerShell：

```powershell
$env:CUDA_VISIBLE_DEVICES = "-1"
$env:FLAGS_use_mkldnn = "0"
```

PaddleOCR 初始化參數（程式內建）：

- `device='cpu'`
- `enable_mkldnn=False`
- `use_doc_orientation_classify=False`
- `use_doc_unwarping=False`
- `use_textline_orientation=False`

### API Key（只從環境變數讀）

**不要**把 key 寫進程式或 commit。

```bat
set GROK_API_KEY=xai-...
rem 或
set XAI_API_KEY=xai-...
```

可選：

```bat
set GROK_MODEL=grok-4.7
set GROK_BASE_URL=https://api.x.ai/v1
set TARGET_LANG=zh-Hant
```

亦可複製 `.env.example` 為 `.env` 後填入（由 `python-dotenv` 載入）。

---

## 執行

### 日常使用：雙擊 `啟動翻譯.bat`

安裝完成後，在資源管理器中雙擊專案根目錄的 **`啟動翻譯.bat`**（或英文別名 `Start-Translate.bat`）即可開啟桌面介面。

啟動器會：進入本目錄 → 啟用 `D:\paddle-env` → 設定 CPU OCR 環境變數 → 執行 `python -m pdf_translate.gui`。若環境或 Python 失敗會暫停視窗方便查看錯誤。

PowerShell 僅安裝時需要一次；日常不必再開終端機。

### 桌面操作介面（手動指令）

專案根目錄、環境已 activate 時，也可手動啟動中文控制台（選輸入／輸出 PDF、可選填 `GROK_API_KEY` 覆寫、繁體／简体、模型名稱、進度日誌、開始／取消）：

```bat
pdf-translate-gui
```

等價：

```bat
python -m pdf_translate.gui
```

亦可：

```bat
pdf-translate --gui
```

介面重點：
- 金鑰欄位以 `*` 遮罩；**不會寫入進度日誌**；空白則沿用環境變數 `GROK_API_KEY`／`XAI_API_KEY`
- 「取消」在頁面／段落邊界生效（進行中的單次 API 呼叫會跑完再停）

### CLI

```bat
pdf-translate "D:\docs\tender.pdf" -o "D:\docs\tender.zh.pdf"
```

常用參數：

```bat
pdf-translate input.pdf -o out.pdf --lang zh-Hant --model grok-4.7 --force-ocr -v
```

| 參數 | 說明 |
|------|------|
| `--lang` | `zh-Hant`（預設）或 `zh-Hans` |
| `--model` | Grok 模型，預設 `grok-4.7`（可用 `GROK_MODEL`） |
| `--force-ocr` | 即使有文字層也整頁 OCR |
| `--dpi` | 掃描渲染 DPI（預設 200） |
| `-v` | 除錯日誌 |

未裝 entry point 時：

```bat
python -m pdf_translate "D:\docs\tender.pdf" -o "D:\docs\tender.zh.pdf"
```

---

## 管線概要

1. **PyMuPDF** 開啟 PDF  
2. 每頁：文字層字數足夠 → 抽字＋bbox；否則渲染 → **PaddleOCR（CPU）**  
3. 行合併為段落（soft hyphen、閱讀順序啟發式）  
4. 段落呼叫 **Grok** 譯成繁／簡中文  
5. 複製原 PDF → 在原 bbox 上白底覆蓋 → 插入縮放後譯文（圖層保留）

詳見專案架構文件：`docs/architecture.md`（Agent Store）。

---

## 目錄

```
pdf-translate/
  README.md
  requirements.txt
  .env.example
  pyproject.toml
  src/pdf_translate/
    __init__.py
    __main__.py
    config.py
    models.py
    pdf_io.py
    ocr.py
    segment.py
    translate_grok.py
    rebuild_pdf.py
    pipeline.py
    cli.py
    gui.py
```

---

## 限制（MVP）

- 尚未支援 Word  
- 不依賴雲端 Document AI  
- 複雜多欄／表格／極長譯文可能溢出原框（會縮小字級；仍溢出則記 log）  
- 字型：優先使用本機微軟正黑體／雅黑等；否則退回 PyMuPDF 內建 CID 字型  

---

## 授權與金鑰

翻譯呼叫消耗你的 xAI 額度。金鑰僅經 `GROK_API_KEY` / `XAI_API_KEY` 注入。
