@echo off
setlocal
cd /d "%~dp0" || goto :erro

set "DOT_DOCKER_DESKTOP=%ProgramFiles%\Docker\Docker"
set "DOT_DOCKER_EXE=%DOT_DOCKER_DESKTOP%\resources\bin\docker.exe"
set "DOT_COMPOSE_EXE=%DOT_DOCKER_DESKTOP%\resources\bin\docker-compose.exe"
if not exist "%DOT_COMPOSE_EXE%" (
    echo Docker Compose nao encontrado em "%DOT_COMPOSE_EXE%".
    goto :erro
)

"%DOT_DOCKER_EXE%" info --format "{{.ServerVersion}}" >nul 2>&1
if errorlevel 1 (
    echo Iniciando o Docker Desktop. Aguarde o engine...
    start "" "%DOT_DOCKER_DESKTOP%\Docker Desktop.exe"
)

powershell.exe -NoProfile -Command "$deadline = (Get-Date).AddMinutes(2); do { & $env:DOT_DOCKER_EXE info --format '{{.ServerVersion}}' 2>$null | Out-Null; if ($LASTEXITCODE -eq 0) { exit 0 }; Start-Sleep -Seconds 2 } while ((Get-Date) -lt $deadline); exit 1"
if errorlevel 1 (
    echo O Docker Desktop ainda nao respondeu. Verifique se o engine iniciou.
    goto :erro
)

"%DOT_COMPOSE_EXE%" up --build -d
if errorlevel 1 goto :erro

echo Aguardando o Dot ficar pronto...
powershell.exe -NoProfile -Command "$deadline = (Get-Date).AddSeconds(60); do { try { $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8077/api/health' -TimeoutSec 2; if ($health.status -eq 'ok') { exit 0 } } catch { $lastError = $_.Exception.Message }; Start-Sleep -Seconds 2 } while ((Get-Date) -lt $deadline); if ($lastError) { Write-Host $lastError }; exit 1"
if errorlevel 1 (
    "%DOT_COMPOSE_EXE%" ps -a
    "%DOT_COMPOSE_EXE%" logs --tail=30 bootstrap api worker web
    goto :erro
)

start "" "http://127.0.0.1:8077"
exit /b 0

:erro
echo.
echo O Dot nao iniciou. Copie a mensagem acima para identificar a falha.
pause
exit /b 1
