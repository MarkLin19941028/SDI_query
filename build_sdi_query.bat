@echo off
chcp 65001 >nul
setlocal

cd /d "%~dp0"

echo ==================================================
echo   SDI Query - PyInstaller (--onedir) Build
echo ==================================================
echo.

if exist ".venv_build\Scripts\activate.bat" (
    echo [INFO] Activating .venv_build virtual environment...
    call ".venv_build\Scripts\activate.bat"
) else (
    echo [INFO] Using system/active Python environment...
)

where pyinstaller >nul 2>&1
if errorlevel 1 (
    echo [ERROR] pyinstaller not found in PATH. Please install it first: pip install pyinstaller
    pause
    exit /b 1
)

if exist "build" (
    echo [INFO] Cleaning old 'build' folder...
    rmdir /s /q "build"
)
if exist "dist\SDI_Query" (
    echo [INFO] Cleaning old 'dist\SDI_Query' folder...
    rmdir /s /q "dist\SDI_Query"
)

echo.
echo [INFO] Building SDI_Query (--onedir)...
pyinstaller --noconfirm --onedir --windowed --name "SDI_Query" ^
  --collect-data sv_ttk ^
  --hidden-import fastexcel ^
  --exclude-module unittest ^
  --exclude-module doctest ^
  --exclude-module pdb ^
  --exclude-module pydoc ^
  --exclude-module tkinter.test ^
  --exclude-module test ^
  main.py

if errorlevel 1 (
    echo.
    echo [ERROR] Build failed! Please check the messages above.
    pause
    exit /b 1
)

echo.
echo ==================================================
echo   Build succeeded!
echo   Output folder: "%~dp0dist\SDI_Query"
echo   Executable   : "%~dp0dist\SDI_Query\SDI_Query.exe"
echo ==================================================
pause
endlocal