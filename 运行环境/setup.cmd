@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
set "RT=%~dp0"
set "PY=%RT%.venv\Scripts\python.exe"
set "UV=%RT%.tools\uv.exe"
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONNOUSERSITE=1"
set "PYTHONUTF8=1"
set "HF_HUB_OFFLINE=1"
set "UV_HTTP_TIMEOUT=150"
if /I not "%PROCESSOR_ARCHITECTURE%"=="AMD64" if /I not "%PROCESSOR_ARCHITEW6432%"=="AMD64" (
    powershell.exe -NoProfile -NonInteractive -Command "if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {exit 1}"
    if errorlevel 1 (
        echo Windows 版需要 x64 处理器。
        exit /b 1
    )
)
echo 正在准备 Windows x64 独立环境，首次安装需要联网。
if not exist "%RT%.tools" mkdir "%RT%.tools"
if exist "%UV%" goto install
set "WHEEL=%RT%.tools\uv-win.whl"
curl.exe --fail --location --retry 3 --connect-timeout 30 "https://files.pythonhosted.org/packages/8f/38/99627cb995a03389b227ce4b12b08e770565d0aa7850cd0420973194a638/uv-0.11.16-py3-none-win_amd64.whl" -o "%WHEEL%"
if errorlevel 1 exit /b 1
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; if ((Get-FileHash -LiteralPath $env:WHEEL -Algorithm SHA256).Hash -ne 'e901aafa5007beffafe57bfa44e5e248d99fb5d97036a3718fd65cf9723c5cd3') { throw 'uv checksum mismatch' }; Add-Type -AssemblyName System.IO.Compression.FileSystem; $a=[System.IO.Compression.ZipFile]::OpenRead($env:WHEEL); try { $e=$a.Entries | Where-Object { $_.FullName -like '*/scripts/uv.exe' }; if(-not $e) {throw 'uv.exe unavailable'}; [System.IO.Compression.ZipFileExtensions]::ExtractToFile($e,$env:UV,$false) } finally { $a.Dispose() }"
if errorlevel 1 exit /b 1
:install
if not exist "%PY%" "%UV%" venv --managed-python --python 3.11 "%RT%.venv"
if errorlevel 1 exit /b 1
"%UV%" pip install --python "%PY%" --only-binary :all: --no-deps --require-hashes -r "%RT%依赖\x86_64-pc-windows-msvc.txt"
if errorlevel 1 exit /b 1
rem uv installs the pinned MSVC runtime in Scripts. Python 3.11 needs an explicit DLL search path.
> "%RT%.venv\Lib\site-packages\workout_runtime.pth" echo import os, sys; sys._workout_dll_dir = os.add_dll_directory(os.path.join(sys.prefix, 'Scripts'))
if errorlevel 1 exit /b 1
"%PY%" -B -X utf8 -u "%RT%check.py"
exit /b %errorlevel%
