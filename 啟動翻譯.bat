@echo off
setlocal
cd /d "%~dp0"

set "VENV_ACTIVATE=D:\paddle-env\Scripts\activate.bat"
if not exist "%VENV_ACTIVATE%" (
  echo [ERROR] Missing: D:\paddle-env\Scripts\activate.bat
  echo Please create or fix the paddle-env environment first.
  echo.
  echo 找不到 D:\paddle-env\Scripts\activate.bat
  echo 請先建立或確認 paddle-env 環境。
  mshta "javascript:alert('找不到 D:\\paddle-env\\Scripts\\activate.bat\nPlease create paddle-env first.');close()"
  pause
  exit /b 1
)

call "%VENV_ACTIVATE%"
set CUDA_VISIBLE_DEVICES=-1
set FLAGS_use_mkldnn=0

python -m pdf_translate.gui
if errorlevel 1 (
  echo.
  echo Launch failed. See error messages above.
  echo 啟動失敗，請查看上方錯誤訊息。
  pause
  exit /b 1
)

endlocal
