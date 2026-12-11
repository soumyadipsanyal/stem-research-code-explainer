@echo off
rem One-time setup on Windows: Python environment, PyTorch, libraries, your settings, search models.
rem Safe to run again: it skips what is already done, and model downloads resume where they stopped.
setlocal
cd /d "%~dp0"

if not exist .venv (
  call :make_venv || goto :fail
)
set "PY=%~dp0.venv\Scripts\python.exe"

"%PY%" -m pip install --upgrade pip
echo.
set "TORCH_INDEX=https://download.pytorch.org/whl/cpu"
where nvidia-smi >nul 2>nul && set "TORCH_INDEX=https://download.pytorch.org/whl/cu128"
if "%TORCH_INDEX%"=="https://download.pytorch.org/whl/cu128" (
  echo NVIDIA GPU found: installing PyTorch for CUDA 12.8 ...
) else (
  echo No NVIDIA GPU found: installing PyTorch for the CPU. Converting PDFs and writing answers will be slow.
)
"%PY%" -m pip install torch --index-url %TORCH_INDEX% || goto :fail
echo.
echo Installing libraries ...
"%PY%" -m pip install -r requirements.txt || goto :fail

rem Another package can swap in the CPU-only PyTorch from PyPI. Put the CUDA build back if so.
if "%TORCH_INDEX%"=="https://download.pytorch.org/whl/cu128" (
  "%PY%" -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)" || (
    echo Restoring the CUDA build of PyTorch ...
    "%PY%" -m pip install --force-reinstall --no-deps torch --index-url %TORCH_INDEX% || goto :fail
  )
)

echo.
if not exist config.toml (
  "%PY%" -m rlib init || goto :fail
)

echo.
echo Downloading the embedding model and reranker (first run only, about 4.5 GB) ...
"%PY%" -c "from rlib import embed; embed.warm(); print('models ready')" || goto :fail

echo.
rem Labels rather than ( ) blocks, so a folder name with brackets in it cannot break the script.
set "VSIX="
for %%V in ("%~dp0dist\*.vsix") do set "VSIX=%%~fV"
if not defined VSIX goto :no_vsix
where code >nul 2>nul || goto :vsix_by_hand
code --install-extension "%VSIX%" --force
goto :after_vsix
:vsix_by_hand
echo In VS Code: Extensions, the ... menu, Install from VSIX, and pick %VSIX%
goto :after_vsix
:no_vsix
echo VS Code extension: see step 4 of "Getting started" in README.md to build and install it.
:after_vsix

echo.
"%PY%" -m rlib doctor
echo.
echo Setup finished. Next: .venv\Scripts\python -m rlib demo   (or put your PDFs in library\inbox)
echo then .venv\Scripts\python -m rlib ingest, and open VS Code.
pause
exit /b 0

:fail
echo.
echo Setup stopped with an error. Read the messages above.
pause
exit /b 1

:make_venv
rem marker-pdf 1.x needs Pillow 10, which has no wheels for Python 3.13 or newer, so use 3.12 or 3.11.
py -3.12 -c "" >nul 2>nul && (echo Creating .venv with Python 3.12 ... & py -3.12 -m venv .venv & exit /b)
py -3.11 -c "" >nul 2>nul && (echo Creating .venv with Python 3.11 ... & py -3.11 -m venv .venv & exit /b)
where uv >nul 2>nul || (echo Python 3.11 or 3.12 is needed: marker-pdf 1.x does not install on 3.13 or newer. Install Python 3.12, or uv, and run setup again. & exit /b 1)
echo Installing a private Python 3.12 into .python (nothing outside this folder) ...
uv python install 3.12 --install-dir "%~dp0.python" --no-registry --no-bin || exit /b 1
set "BASEPY="
for /d %%D in ("%~dp0.python\cpython-3.12.*") do set "BASEPY=%%D\python.exe"
if not defined BASEPY (echo No Python 3.12 found in .python & exit /b 1)
echo Creating .venv ...
"%BASEPY%" -m venv .venv
exit /b
