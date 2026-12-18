@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo [Holder Sfera] Creating virtual environment...
  py -3 -m venv .venv >nul 2>nul
  if not exist "%PY%" python -m venv .venv
  if not exist "%PY%" (
    echo [Holder Sfera] Python 3.12+ is required. Install it and run start.bat again.
    pause
    exit /b 1
  )
  "%PY%" -m pip install --upgrade pip
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [Holder Sfera] Failed to install dependencies.
    pause
    exit /b 1
  )
)
if not exist ".env" (
  copy /Y ".env.example" ".env" >nul
  echo [Holder Sfera] Created .env from .env.example.
  echo Fill HOLDER_PASSWORD, TG_API_ID and TG_API_HASH in .env, then run start.bat again.
  pause
  exit /b 0
)
"%PY%" main.py %*
exit /b %errorlevel%
