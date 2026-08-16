@echo off
REM Runs setup.ps1 without the execution policy getting in the way.
REM
REM A default Windows install refuses to run a .ps1 at all ("running scripts is
REM disabled on this system"), which stops people before they have started. This
REM wrapper passes -ExecutionPolicy Bypass for this one process only — it
REM changes nothing on the machine.
REM
REM Prefers PowerShell 7 when it is installed, falls back to the Windows
REM PowerShell that is always there.

setlocal
where pwsh >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
)
set EXITCODE=%ERRORLEVEL%

REM Double-clicked from Explorer the window would close on the last line and
REM take the accounts and password with it, so hold it open in that case.
echo %CMDCMDLINE% | find /i "/c" >nul
if %ERRORLEVEL% EQU 0 pause

exit /b %EXITCODE%
