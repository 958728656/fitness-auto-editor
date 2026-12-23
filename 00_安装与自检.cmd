@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
set "HF_HUB_OFFLINE=1"
call "%~dp0运行环境\setup.cmd"
set "rc=%errorlevel%"
if not defined SHOULDER_BATCH pause
exit /b %rc%
