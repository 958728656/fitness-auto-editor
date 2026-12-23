@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
set "HF_HUB_OFFLINE=1"
set "VENV=%~dp0运行环境\.venv"
if exist "%VENV%\Scripts\python.exe" if exist "%VENV%\.ready" goto run
call "%~dp0运行环境\setup.cmd"
if errorlevel 1 goto done
:run
"%VENV%\Scripts\python.exe" -B -X utf8 -u "%~dp0自动成片\build.py" %*
:done
set "rc=%errorlevel%"
if not "%rc%"=="0" if not defined SHOULDER_BATCH pause
exit /b %rc%
