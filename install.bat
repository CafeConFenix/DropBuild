@echo off
setlocal
chcp 65001 >nul
title DropBuild installer
cd /d "%~dp0"
echo ==============================================
echo    Installing DropBuild
echo ==============================================
echo.
taskkill /f /im DropBuild.exe >nul 2>&1

set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if defined PY goto :havepy
python --version >nul 2>&1 && set "PY=python"
if defined PY goto :havepy

echo [1/4] Python not found. Installing it...
where winget >nul 2>&1
if errorlevel 1 goto :dlpy
winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
goto :refresh

:dlpy
echo Downloading Python from python.org...
powershell -NoProfile -Command "Invoke-WebRequest https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe -OutFile '%TEMP%\py_setup.exe'"
"%TEMP%\py_setup.exe" /quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1

:refresh
for /f "usebackq delims=" %%P in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine')+';'+[Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%P;%PATH%"
py -3 --version >nul 2>&1 && set "PY=py -3"
if defined PY goto :havepy
python --version >nul 2>&1 && set "PY=python"
if defined PY goto :havepy
echo.
echo Could not install Python automatically.
echo Install it from https://www.python.org/downloads/ and run this file again.
pause
exit /b 1

:havepy
echo [2/4] Installing build dependencies...
%PY% -m pip install --upgrade pip >nul 2>&1
%PY% -m pip install --upgrade pyinstaller -r requirements.txt
if errorlevel 1 goto :fail

echo [3/4] Building DropBuild.exe...
%PY% -m PyInstaller --noconfirm --clean --onefile --noconsole --name DropBuild --icon assets\icon.ico --collect-all tkinterdnd2 main.py
if errorlevel 1 goto :fail

echo [4/4] Installing and creating shortcuts...
set "DEST=%LOCALAPPDATA%\Programs\DropBuild"
mkdir "%DEST%" >nul 2>&1
copy /y "dist\DropBuild.exe" "%DEST%\" >nul
powershell -NoProfile -Command "$w=New-Object -COM WScript.Shell; foreach($d in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'),[Environment]::GetFolderPath('SendTo'))){ $s=$w.CreateShortcut($d+'\DropBuild.lnk'); $s.TargetPath='%DEST%\DropBuild.exe'; $s.IconLocation='%DEST%\DropBuild.exe'; $s.WorkingDirectory='%DEST%'; $s.Save() }"

rmdir /s /q build >nul 2>&1
rmdir /s /q dist >nul 2>&1
del /q DropBuild.spec >nul 2>&1

echo.
echo ==============================================
echo   DONE. DropBuild is on your Desktop and Start menu.
echo   Tip: right-click a .zip or folder - Send to - DropBuild
echo ==============================================
start "" "%DEST%\DropBuild.exe"
pause
exit /b 0

:fail
echo.
echo Installation failed. Check the messages above.
pause
exit /b 1
