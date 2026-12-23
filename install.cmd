@echo off
rem suno-producer: starts install.ps1 in this folder. Options are passed on: -Yes -NoDownload -SkipSelftest -Lang zh/en/ko -Python <path>
setlocal
rem A PowerShell 7 parent leaves its own module path behind, which breaks Windows PowerShell 5.1.
set "PSModulePath="
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "RC=%ERRORLEVEL%"
rem Keep the window open when it was started by a double click.
setlocal EnableDelayedExpansion
echo !CMDCMDLINE! | "%SystemRoot%\System32\find.exe" /i "install.cmd" >nul 2>nul
if not errorlevel 1 if "%~1"=="" pause
exit /b %RC%
