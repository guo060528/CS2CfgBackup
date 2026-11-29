@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo 没有找到 Python。
  pause
  exit /b 1
)

python -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
  echo 正在安装 PyInstaller...
  python -m pip install pyinstaller
  if errorlevel 1 (
    echo PyInstaller 安装失败。
    pause
    exit /b 1
  )
)

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

python -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --onefile ^
  --console ^
  --name CS2CfgBackup ^
  --icon "app.ico" ^
  --add-data "templates;templates" ^
  --add-data "static;static" ^
  app.py

if errorlevel 1 (
  echo 构建失败。
  pause
  exit /b 1
)

copy /Y "dist\CS2CfgBackup.exe" "CS2CfgBackup.exe" >nul
if errorlevel 1 (
  echo 复制 exe 失败。
  pause
  exit /b 1
)

echo.
echo 构建完成：%~dp0CS2CfgBackup.exe
pause
