@echo off
rem One-time setup on Windows. There are two versions (README.md, "Two versions"):
rem   setup.bat small   any computer, about 300 MB
rem   setup.bat full    also Marker and the search models, for an NVIDIA graphics card, about 20 GB
rem   setup.bat         asks if there is a suitable graphics card, otherwise installs the small version
rem Safe to run again: it skips what is already done, and model downloads resume where they stopped. Running it with
rem "full" turns a small version into a full one and keeps your library and settings.
setlocal
cd /d "%~dp0"

set "KIND=%~1"
if "%KIND%"=="small" goto :chosen
if "%KIND%"=="full" goto :chosen
if not "%KIND%"=="" (echo Use: setup.bat, setup.bat small or setup.bat full & exit /b 1)
set "KIND=small"
rem A card with 8 GB reports a little less. findstr drops anything that is not a plain number.
for /f %%M in ('nvidia-smi --query-gpu^=memory.total --format^=csv^,noheader^,nounits 2^>nul ^| findstr /r "^[0-9]*$"') do if %%M GEQ 7500 set "KIND=ask"
if "%KIND%"=="small" (
  echo Installing the small version. The full one needs an NVIDIA graphics card with 8 GB of memory or more.
  goto :chosen
)
echo This computer has a graphics card that can run the full version: equations as LaTeX, search by meaning, and a
echo language model on your computer that explains the code. It takes about 20 GB of disk space, the small version 300 MB.
echo You can start small and run "setup.bat full" later.
set "ANSWER="
set /p "ANSWER=Install the full version? [Y/n] "
set "KIND=full"
if /i "%ANSWER%"=="n" set "KIND=small"
if /i "%ANSWER%"=="no" set "KIND=small"

:chosen
if not exist .venv (
  call :make_venv || goto :fail
)
set "PY=%~dp0.venv\Scripts\python.exe"
if "%KIND%"=="full" (
  "%PY%" -c "import sys; sys.exit(sys.version_info >= (3, 13))" || (
    echo The full version needs Python 3.11 or 3.12, and the .venv folder here was made with a newer one.
    echo Delete the .venv folder and run "setup.bat full" again. Your library and settings are not in it.
    goto :fail
  )
)

"%PY%" -m pip install --upgrade pip
echo.
if "%KIND%"=="full" goto :full
echo Installing libraries ...
"%PY%" -m pip install -r requirements.txt || goto :fail
goto :settings

:full
set "TORCH_INDEX=https://download.pytorch.org/whl/cpu"
where nvidia-smi >nul 2>nul && set "TORCH_INDEX=https://download.pytorch.org/whl/cu128"
if "%TORCH_INDEX%"=="https://download.pytorch.org/whl/cu128" (
  echo NVIDIA GPU found: installing PyTorch for CUDA 12.8 ...
) else (
  echo No NVIDIA GPU found: installing PyTorch for the CPU. The app will search by keywords and read PDFs with PyMuPDF,
  echo as the small version does, because the models are too slow on a CPU.
)
"%PY%" -m pip install torch --index-url %TORCH_INDEX% || goto :fail
echo.
echo Installing libraries ...
"%PY%" -m pip install -r requirements-full.txt || goto :fail

rem Another package can swap in the CPU-only PyTorch from PyPI. Put the CUDA build back if so.
if "%TORCH_INDEX%"=="https://download.pytorch.org/whl/cu128" (
  "%PY%" -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)" || (
    echo Restoring the CUDA build of PyTorch ...
    "%PY%" -m pip install --force-reinstall --no-deps torch --index-url %TORCH_INDEX% || goto :fail
  )
)

:settings
echo.
if not exist config.toml (
  "%PY%" -m rlib init || goto :fail
)

if "%KIND%"=="full" (
  echo.
  echo Getting the search models ready. The first time this downloads about 4.5 GB ...
  "%PY%" -c "from rlib import embed, search; search.method() == 'models' and embed.warm(); print('done')" || goto :fail
)

echo.
rem Labels rather than ( ) blocks, so a folder name with brackets in it cannot break the script.
set "VSIX="
for %%V in ("%~dp0vscode-extension\*.vsix") do set "VSIX=%%~fV"
if not defined VSIX goto :no_vsix
where code >nul 2>nul || goto :vsix_by_hand
call code --install-extension "%VSIX%" --force
goto :after_vsix
:vsix_by_hand
echo In VS Code: Extensions, the ... menu, Install from VSIX, and pick %VSIX%
goto :after_vsix
:no_vsix
echo VS Code extension: see "Getting started" in README.md to build and install it.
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
rem marker-pdf 1.x, in the full version, needs Pillow 10, which has no wheels for Python 3.13 or newer. So 3.12 or 3.11
rem come first, and a newer one only for the small version.
for %%V in (3.12 3.11) do py -%%V -c "" >nul 2>nul && (echo Creating .venv with Python %%V ... & py -%%V -m venv .venv & exit /b)
if "%KIND%"=="small" (
  for %%P in ("py -3" "python") do %%~P -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul && (
    echo Creating .venv with your Python ... & %%~P -m venv .venv & exit /b)
)
where uv >nul 2>nul || (echo Python is needed: 3.12 from https://www.python.org/downloads/windows/ works for both versions. Install it, or uv, and run setup again. & exit /b 1)
echo Installing a private Python 3.12 into .python (nothing outside this folder) ...
uv python install 3.12 --install-dir "%~dp0.python" --no-registry --no-bin || exit /b 1
set "BASEPY="
for /d %%D in ("%~dp0.python\cpython-3.12.*") do set "BASEPY=%%D\python.exe"
if not defined BASEPY (echo No Python 3.12 found in .python & exit /b 1)
echo Creating .venv ...
"%BASEPY%" -m venv .venv
exit /b
