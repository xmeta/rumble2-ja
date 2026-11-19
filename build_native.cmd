@echo off
setlocal
chcp 65001 >nul
cd /d D:\Codex\rumble2-ja-windows
if not exist _tmp mkdir _tmp
set "TEMP=D:\Codex\rumble2-ja-windows\_tmp"
set "TMP=D:\Codex\rumble2-ja-windows\_tmp"
set "PIP_CACHE_DIR=D:\Codex\rumble2-ja-windows\_tmp\pip"
set "PYTHONUTF8=1"
call .venv\Scripts\python.exe -m PyInstaller --noconfirm --onedir --windowed --noupx --name RumbleJapanese --add-data "static;static" --collect-submodules "transformers.models.qwen3_asr" --collect-data "transformers" --collect-data "silero_vad" --collect-all "webview" --collect-binaries "torch" --hidden-import "pythonnet" --hidden-import "uvicorn.protocols.websockets.websockets_impl" windows_main.py
if errorlevel 1 exit /b 1
copy /y ffmpeg.exe dist\RumbleJapanese\ffmpeg.exe >nul
if not exist dist\RumbleJapanese\model mkdir dist\RumbleJapanese\model
xcopy /y /s /e /q model dist\RumbleJapanese\model >nul
.venv\Scripts\python.exe -c "from importlib.metadata import distribution; from pathlib import Path; import shutil; d=distribution('silero-vad'); p=next(x for x in d.files if str(x).endswith('licenses/LICENSE')); shutil.copyfile(d.locate_file(p), Path('dist/RumbleJapanese/SILERO_VAD_LICENSE.txt'))"
if errorlevel 1 exit /b 1
echo.
echo BUILD_OK D:\Codex\rumble2-ja-windows\dist\RumbleJapanese\RumbleJapanese.exe
endlocal
