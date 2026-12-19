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
call .venv\Scripts\python.exe -m PyInstaller --noconfirm --onedir --windowed --noupx --name RumbleJapanese --paths "src" --add-data "static;static" --collect-submodules "transformers.models.qwen3_asr" --collect-data "transformers" --collect-data "kernels" --collect-data "silero_vad" --collect-all "webview" --collect-all "sherpa_onnx" --collect-all "onnxruntime" --collect-binaries "torch" --hidden-import "velopack" --hidden-import "pythonnet" --hidden-import "uvicorn.protocols.websockets.websockets_impl" src\windows_main.py
if errorlevel 1 exit /b 1
copy /y ffmpeg.exe dist\RumbleJapanese\ffmpeg.exe >nul
if not exist dist\RumbleJapanese\licenses mkdir dist\RumbleJapanese\licenses
copy /y licenses\Haas-ASR-APACHE-2.0.txt dist\RumbleJapanese\licenses\Haas-ASR-APACHE-2.0.txt >nul
if not exist dist\RumbleJapanese\model mkdir dist\RumbleJapanese\model
xcopy /y /s /e /q model dist\RumbleJapanese\model >nul
.venv\Scripts\python.exe -c "from importlib.metadata import distribution; from pathlib import Path; import shutil; d=distribution('silero-vad'); p=next(x for x in d.files if str(x).endswith('licenses/LICENSE')); shutil.copyfile(d.locate_file(p), Path('dist/RumbleJapanese/SILERO_VAD_LICENSE.txt'))"
if errorlevel 1 exit /b 1
if exist haas_model\encoder.quantized.onnx (
    if not exist dist\RumbleJapanese\haas_model mkdir dist\RumbleJapanese\haas_model
    for %%F in (encoder.quantized.onnx encoder.data decoder.onnx joiner.onnx tokens.txt LICENSE NOTICE README.md) do (
        copy /y "haas_model\%%F" "dist\RumbleJapanese\haas_model\%%F" >nul
        if errorlevel 1 exit /b 1
    )
)
echo.
echo BUILD_OK %REPO_ROOT%\dist\RumbleJapanese\RumbleJapanese.exe
endlocal
