@echo off
rem Starts EduCRM on Windows. The first run sets it up, which takes about a minute.
rem start-fresh.bat does the same with new demo data.
setlocal
cd /d "%~dp0"
title EduCRM
if not exist "educrm\__main__.py" goto zipped

rem 1. Find Python 3.10 or newer: on the path, or where its installer puts it.
set "PY="
for %%P in ("py -3" "python" "python3") do if not defined PY call :try %%P
for /d %%D in ("%LocalAppData%\Python\pythoncore-3*" "%LocalAppData%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do if not defined PY if exist "%%~D\python.exe" call :tryfile "%%~D\python.exe"
if not defined PY goto nopython

rem 2. Make the private folder for three packages. Make it again if it was copied from another computer.
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul || rmdir /s /q ".venv"
)
if not exist ".venv\Scripts\python.exe" (
  echo Setting up EduCRM. This happens once and takes about a minute.
  %PY% -m venv .venv
)
if not exist ".venv\Scripts\python.exe" goto failed
".venv\Scripts\python.exe" -c "import starlette, uvicorn, cryptography" >nul 2>nul
if errorlevel 1 ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
".venv\Scripts\python.exe" -c "import starlette, uvicorn, cryptography" >nul 2>nul
if errorlevel 1 goto failed

rem 3. Run it. This window stays open while EduCRM runs.
".venv\Scripts\python.exe" -m educrm serve --open %*
echo.
pause
exit /b 0

:try
%~1 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set "PY=%~1"
exit /b 0

:tryfile
"%~1" -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if not errorlevel 1 set PY="%~1"
exit /b 0

:zipped
echo.
echo  The other EduCRM files are not beside this one, so it is probably still inside the zip.
echo.
echo  1. Close this window.
echo  2. Right-click EduCRM.zip and choose "Extract All".
echo  3. Open the new EduCRM folder and double-click start.bat there.
echo.
pause
exit /b 1

:nopython
echo.
echo  EduCRM needs Python 3.10 or newer, and this computer does not have it.
echo.
echo  1. Install it from https://www.python.org/downloads/
echo  2. In the installer, tick "Add python.exe to PATH".
echo  3. Double-click start.bat again.
echo.
pause
exit /b 1

:failed
echo.
echo  Set-up did not finish. Check the internet connection, then run start.bat again.
echo  If it fails twice, delete the .venv folder here and try once more.
echo.
pause
exit /b 1
