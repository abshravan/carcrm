@echo off
REM Runs run.ps1 without the execution policy getting in the way. See setup.cmd
REM for why this wrapper exists.
REM
REM   scripts\run.cmd                     both, in this window
REM   scripts\run.cmd -What Api           just the API
REM   scripts\run.cmd -Reload             restart when a source file changes

setlocal
where pwsh >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    pwsh -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
)
exit /b %ERRORLEVEL%
