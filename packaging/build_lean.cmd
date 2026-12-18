@echo off
setlocal
chcp 65001 >nul
for %%I in ("%~dp0..") do set "REPO_ROOT=%%~fI"
cd /d "%REPO_ROOT%"
if not exist _tmp mkdir _tmp
set "TEMP=%REPO_ROOT%\_tmp"
set "TMP=%REPO_ROOT%\_tmp"
set "PIP_CACHE_DIR=%REPO_ROOT%\_tmp\pip"
set "PYTHONUTF8=1"

rem Build into a separate directory, so the last proven app stays available.
if not defined RUMBLE_DIST_DIR set "RUMBLE_DIST_DIR=dist_lean"
if not defined RUMBLE_BUILD_DIR set "RUMBLE_BUILD_DIR=build_lean"
set "RUMBLE_BUNDLE=%RUMBLE_DIST_DIR%\RumbleJapanese"
call .venv\Scripts\python.exe -m PyInstaller --noconfirm --workpath "%RUMBLE_BUILD_DIR%" --distpath "%RUMBLE_DIST_DIR%" packaging\RumbleJapanese-lean.spec
if errorlevel 1 exit /b 1

copy /y ffmpeg.exe "%RUMBLE_BUNDLE%\ffmpeg.exe" >nul
if errorlevel 1 exit /b 1
if exist model\config.json (
    if not exist "%RUMBLE_BUNDLE%\model" mkdir "%RUMBLE_BUNDLE%\model"
    xcopy /y /s /e /q model "%RUMBLE_BUNDLE%\model" >nul
    if errorlevel 1 exit /b 1
)
.venv\Scripts\python.exe -c "from importlib.metadata import distribution; from pathlib import Path; import shutil; d=distribution('silero-vad'); p=next(x for x in d.files if str(x).endswith('licenses/LICENSE')); shutil.copyfile(d.locate_file(p), Path(__import__('os').environ['RUMBLE_BUNDLE']) / 'SILERO_VAD_LICENSE.txt')"
if errorlevel 1 exit /b 1
rem Clear browser model is optional and is bundled from the generated static/ folder.
rem Never ship an incomplete mode that lacks the SDK or model weights.
if /I "%RUMBLE_BUNDLE_CLEAR%"=="1" (
    if not exist static\clear-assets\clear-studio.tflite exit /b 1
    if not exist static\clear-assets\ClearWeb.wasm exit /b 1
    if not exist static\clear-assets\clear-web.js exit /b 1
)
rem Optional Inworld Voice Isolator, pinned locally for fully offline operation.
if /I "%RUMBLE_BUNDLE_ISOLATOR%"=="1" (
    if not exist voice_models\denoiser.safetensors exit /b 1
    if not exist voice_models\denoiser_realtime.safetensors exit /b 1
    if not exist "%RUMBLE_BUNDLE%\voice_models" mkdir "%RUMBLE_BUNDLE%\voice_models"
    copy /y voice_models\denoiser.safetensors "%RUMBLE_BUNDLE%\voice_models\denoiser.safetensors" >nul
    if errorlevel 1 exit /b 1
    copy /y voice_models\denoiser_realtime.safetensors "%RUMBLE_BUNDLE%\voice_models\denoiser_realtime.safetensors" >nul
    if errorlevel 1 exit /b 1
    .venv\Scripts\python.exe -c "import shutil; from importlib.metadata import distribution; from pathlib import Path; d=distribution('inworld-voice-isolation'); root=Path(__import__('os').environ['RUMBLE_BUNDLE']); shutil.copyfile(d.locate_file('inworld_voice_isolation-1.0.0.dist-info/licenses/LICENSE'),root/'INWORLD_VOICE_ISOLATOR_LICENSE.txt'); shutil.copyfile(d.locate_file('inworld_voice_isolation-1.0.0.dist-info/licenses/NOTICE'),root/'INWORLD_VOICE_ISOLATOR_NOTICE.txt')"
    if errorlevel 1 exit /b 1
)
rem Bundle Haas when the model has been downloaded.
rem Haas-ja-v1.5 is intentionally downloaded by the UI after installation.
rem Do not copy the developer's 733MB cache into default releases.
if exist haas_model\encoder.quantized.onnx (
    if not exist haas_model\encoder.data exit /b 1
    if not exist haas_model\decoder.onnx exit /b 1
    if not exist haas_model\joiner.onnx exit /b 1
    if not exist haas_model\tokens.txt exit /b 1
    if not exist haas_model\LICENSE exit /b 1
    if not exist haas_model\NOTICE exit /b 1
    if not exist "%RUMBLE_BUNDLE%\haas_model" mkdir "%RUMBLE_BUNDLE%\haas_model"
    for %%F in (encoder.quantized.onnx encoder.data decoder.onnx joiner.onnx tokens.txt LICENSE NOTICE README.md) do (
        copy /y "haas_model\%%F" "%RUMBLE_BUNDLE%\haas_model\%%F" >nul
        if errorlevel 1 exit /b 1
    )
)
echo BUILD_OK %RUMBLE_BUNDLE%\RumbleJapanese.exe
endlocal
