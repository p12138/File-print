@echo off
setlocal
cd /d "%~dp0"

set "PY=%FILE_PRINT_PYTHON%"
if not defined PY if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY if exist "C:\Users\ppp12138\.workbuddy\binaries\python\versions\3.13.12\python.exe" set "PY=C:\Users\ppp12138\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not defined PY set "PY=python"

"%PY%" app.py %*
if errorlevel 1 pause