@echo off
REM ============================================================
REM   Sanitizer — one-time installer (Windows)
REM ============================================================
setlocal

cd /d "%~dp0"

echo.
echo === Sanitizer installer ===
echo.

REM 1) Locate Python
where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python was not found on PATH.
  echo         Install Python 3.10+ from https://www.python.org/downloads/
  echo         and check "Add Python to PATH" during setup.
  pause
  exit /b 1
)

REM 2) Create virtual environment
if not exist ".venv" (
  echo Creating virtual environment...
  python -m venv .venv
)

call .venv\Scripts\activate.bat

REM 3) Install dependencies
echo Upgrading pip...
python -m pip install --upgrade pip

echo Installing dependencies (this can take a few minutes)...
pip install -r requirements.txt

REM 4) Download the spaCy English model used by Presidio
echo Downloading spaCy English model (en_core_web_lg)...
python -m spacy download en_core_web_lg
if errorlevel 1 (
  echo [warn] Large model failed; trying the small model instead...
  python -m spacy download en_core_web_sm
)

REM 5) Seed config
if not exist "config.yaml" (
  copy /y config.example.yaml config.yaml >nul
  echo Created config.yaml from template.
)

echo.
echo === Install complete ===
echo.
echo   IMPORTANT for image redaction and scanned PDFs:
echo   Install Tesseract OCR from
echo     https://github.com/UB-Mannheim/tesseract/wiki
echo   and make sure tesseract.exe is on your PATH.
echo.
echo   Start the app any time by double-clicking  run.bat
echo.
pause
