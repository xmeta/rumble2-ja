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
if not defined RUMBLE_DIST_DIR set "RUMBLE_DIST_DIR=dist_lean"
if not defined RUMBLE_BUILD_DIR set "RUMBLE_BUILD_DIR=build_lean"
set "RUMBLE_BUNDLE=%RUMBLE_DIST_DIR%\RumbleJapanese"
call .venv\Scripts\python.exe -m PyInstaller --noconfirm --workpath "%RUMBLE_BUILD_DIR%" --distpath "%RUMBLE_DIST_DIR%" RumbleJapanese-lean.spec
if errorlevel 1 exit /b 1

copy /y ffmpeg.exe "%RUMBLE_BUNDLE%\ffmpeg.exe" >nul
if errorlevel 1 exit /b 1
if not exist "%RUMBLE_BUNDLE%\model" mkdir "%RUMBLE_BUNDLE%\model"
xcopy /y /s /e /q model "%RUMBLE_BUNDLE%\model" >nul
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -c "from importlib.metadata import distribution; from pathlib import Path; import shutil; d=distribution('silero-vad'); p=next(x for x in d.files if str(x).endswith('licenses/LICENSE')); shutil.copyfile(d.locate_file(p), Path(__import__('os').environ['RUMBLE_BUNDLE']) / 'SILERO_VAD_LICENSE.txt')"
if errorlevel 1 exit /b 1
echo BUILD_OK %RUMBLE_BUNDLE%\RumbleJapanese.exe
endlocal
