@echo off
setlocal
chcp 65001 >nul
cd /d D:\Codex\rumble2-ja-windows
if not exist _tmp mkdir _tmp
set "TEMP=D:\Codex\rumble2-ja-windows\_tmp"
set "TMP=D:\Codex\rumble2-ja-windows\_tmp"
set "PIP_CACHE_DIR=D:\Codex\rumble2-ja-windows\_tmp\pip"
set "PYTHONUTF8=1"

rem Build into a separate directory, so the last proven app stays available.
call .venv\Scripts\python.exe -m PyInstaller --noconfirm --workpath build_lean --distpath dist_lean RumbleJapanese-lean.spec
if errorlevel 1 exit /b 1

copy /y ffmpeg.exe dist_lean\RumbleJapanese\ffmpeg.exe >nul
if errorlevel 1 exit /b 1
if not exist dist_lean\RumbleJapanese\model mkdir dist_lean\RumbleJapanese\model
xcopy /y /s /e /q model dist_lean\RumbleJapanese\model >nul
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -c "from importlib.metadata import distribution; from pathlib import Path; import shutil; d=distribution('silero-vad'); p=next(x for x in d.files if str(x).endswith('licenses/LICENSE')); shutil.copyfile(d.locate_file(p), Path('dist_lean/RumbleJapanese/SILERO_VAD_LICENSE.txt'))"
if errorlevel 1 exit /b 1
echo BUILD_OK D:\Codex\rumble2-ja-windows\dist_lean\RumbleJapanese\RumbleJapanese.exe
endlocal
