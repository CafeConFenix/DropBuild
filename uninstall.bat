@echo off
chcp 65001 >nul
taskkill /f /im DropBuild.exe >nul 2>&1
echo Uninstalling DropBuild...
rmdir /s /q "%LOCALAPPDATA%\Programs\DropBuild" >nul 2>&1
powershell -NoProfile -Command "foreach($d in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'),[Environment]::GetFolderPath('SendTo'))){ Remove-Item ($d+'\DropBuild.lnk') -ErrorAction SilentlyContinue }"
echo.
echo Downloaded toolchains, build cache and your APK signing key live in:
echo   %LOCALAPPDATA%\DropBuild
set /p T=Delete that folder too? WARNING: it contains apk-signing.jks. [y/N]: 
if /i "%T%"=="y" rmdir /s /q "%LOCALAPPDATA%\DropBuild" >nul 2>&1
echo Done.
pause
