@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if exist "CS2CfgBackup.exe" (
  start "" "CS2CfgBackup.exe"
  exit /b 0
)

where python >nul 2>nul
if errorlevel 1 (
  echo 没有找到 Python。请安装 Python 3.10+，或直接运行 CS2CfgBackup.exe。
  pause
  exit /b 1
)

python -c "import flask" >nul 2>nul
if errorlevel 1 (
  echo 正在安装依赖...
  python -m pip install -r requirements.txt
  if errorlevel 1 (
    echo 依赖安装失败。
    pause
    exit /b 1
  )
)

python app.py
if errorlevel 1 pause
