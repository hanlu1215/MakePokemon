@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title Pokemon TCG Print Studio - stop

REM You can also stop the server by pressing Ctrl+C in the start.bat window.
set "PORT=8000"
if exist ".env" (
    for /f "usebackq tokens=1,* delims==" %%A in (".env") do (
        if /i "%%A"=="POKEPRINT_PORT" set "PORT=%%B"
    )
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='SilentlyContinue'; $killed=$false; $pidFile='data\app.pid'; if (Test-Path $pidFile) { $procId=[int](Get-Content $pidFile | Select-Object -First 1); if ($procId -gt 0) { $p=Get-Process -Id $procId; if ($p) { Stop-Process -Id $procId -Force; Write-Host ('[OK] Stopped Pokemon TCG Print Studio (PID ' + $procId + ').'); $killed=$true } } }; if (-not $killed) { $c=Get-NetTCPConnection -LocalPort %PORT% -State Listen | Select-Object -First 1; if ($c) { $procId=$c.OwningProcess; Stop-Process -Id $procId -Force; Write-Host ('[OK] Stopped process listening on port %PORT% (PID ' + $procId + ').'); $killed=$true } }; if (-not $killed) { Write-Host '[INFO] No running Pokemon TCG Print Studio server was found.' }; Remove-Item $pidFile -ErrorAction SilentlyContinue"
echo.
echo If the server is still running, close the start.bat console window or press Ctrl+C there.
echo.
pause
