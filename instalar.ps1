# Instalador do Dot para Windows (Docker Desktop).
#
#   Dê dois cliques em instalar.cmd, ou no PowerShell:
#   powershell -ExecutionPolicy Bypass -File .\instalar.ps1
#
# Gera o .env com senhas aleatórias, pergunta se você quer contas de demonstração
# e IA 100% local (Ollama), e sobe tudo com Docker. Pode rodar de novo quando quiser.
# 'Continue': no Windows PowerShell 5.1, stderr de programas externos (docker) vira erro com 'Stop'.
$ErrorActionPreference = 'Continue'
Set-Location -LiteralPath $PSScriptRoot

function Bold($text) { Write-Host $text -ForegroundColor White }
function Info($text) { Write-Host "  $text" }
function Warn($text) { Write-Host "! $text" -ForegroundColor Yellow }
function Fail($text) {
    Write-Host "x $text" -ForegroundColor Red
    Read-Host "Pressione Enter para sair" | Out-Null
    exit 1
}

function Ask($question, $default = '') {
    $suffix = if ($default) { " [$default]" } else { '' }
    $answer = Read-Host "  $question$suffix"
    if ([string]::IsNullOrWhiteSpace($answer)) { return $default }
    return $answer.Trim()
}

function YesNo($question, $default) {
    $hint = if ($default -eq 's') { 'S/n' } else { 's/N' }
    $answer = Read-Host "  $question ($hint)"
    if ([string]::IsNullOrWhiteSpace($answer)) { $answer = $default }
    return $answer -match '^[sSyY]'
}

function RandomSecret([int]$length = 32) {
    $chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789'.ToCharArray()
    $bytes = New-Object byte[] $length
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}

$envPath = Join-Path $PSScriptRoot '.env'
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Get-EnvLines {
    if (Test-Path $envPath) { return @([IO.File]::ReadAllLines($envPath)) }
    return @()
}

function Set-EnvValue($key, $value) {
    $lines = [System.Collections.Generic.List[string]]::new()
    foreach ($line in (Get-EnvLines)) { $lines.Add($line) }
    $found = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -like "$key=*") { $lines[$i] = "$key=$value"; $found = $true }
    }
    if (-not $found) { $lines.Add("$key=$value") }
    [IO.File]::WriteAllLines($envPath, $lines, $utf8)
}

function Get-EnvValue($key) {
    $line = Get-EnvLines | Where-Object { $_ -like "$key=*" } | Select-Object -Last 1
    if ($line) { return $line.Substring($key.Length + 1) }
    return ''
}

Bold 'Instalador do Dot'
Write-Host ''

# --- Docker -------------------------------------------------------------------
Bold '1. Docker'
$desktop = Join-Path $env:ProgramFiles 'Docker\Docker'
$docker = (Get-Command docker -ErrorAction SilentlyContinue).Source
if (-not $docker -and (Test-Path "$desktop\resources\bin\docker.exe")) { $docker = "$desktop\resources\bin\docker.exe" }

if (-not $docker) {
    Warn 'Docker Desktop não encontrado.'
    if ((Get-Command winget -ErrorAction SilentlyContinue) -and (YesNo 'Instalar o Docker Desktop agora pelo winget?' 's')) {
        winget install -e --id Docker.DockerDesktop --accept-package-agreements --accept-source-agreements
        Warn 'Docker Desktop instalado. Reinicie o computador se o Windows pedir, abra o Docker Desktop uma vez e rode este instalador de novo.'
        Read-Host 'Pressione Enter para sair' | Out-Null
        exit 0
    }
    Fail 'Instale o Docker Desktop e rode este instalador de novo: https://www.docker.com/products/docker-desktop/'
}

& $docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    if (Test-Path "$desktop\Docker Desktop.exe") {
        Info 'Iniciando o Docker Desktop. Aguarde o engine...'
        Start-Process "$desktop\Docker Desktop.exe"
    }
    $deadline = (Get-Date).AddMinutes(3)
    do {
        Start-Sleep -Seconds 3
        & $docker info --format '{{.ServerVersion}}' 2>$null | Out-Null
    } while ($LASTEXITCODE -ne 0 -and (Get-Date) -lt $deadline)
    if ($LASTEXITCODE -ne 0) { Fail 'O Docker Desktop não respondeu. Abra o app, espere o engine iniciar e tente de novo.' }
}

& $docker compose version 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) { Fail 'O Docker Compose v2 não está disponível. Atualize o Docker Desktop.' }
function Compose { & $docker compose @args }
Info 'Docker OK.'
Write-Host ''

# --- Configuração -------------------------------------------------------------
Bold '2. Configuração'
$configure = $true
if (Test-Path $envPath) {
    if (YesNo 'Já existe um .env. Manter a configuração atual?' 's') {
        $configure = $false
    } else {
        Copy-Item $envPath ".env.backup.$(Get-Date -Format yyyyMMddHHmmss)"
        Info 'Cópia de segurança salva. As senhas do banco e do navegador serão mantidas.'
    }
} else {
    Copy-Item (Join-Path $PSScriptRoot '.env.example') $envPath
    Set-EnvValue 'POSTGRES_PASSWORD' (RandomSecret 32)
    Set-EnvValue 'BROWSER_TOKEN' (RandomSecret 40)
    Set-EnvValue 'DEMO_PASSWORD' (RandomSecret 12)
}

$publicUrl = 'http://127.0.0.1:8077'
$adminCompany = ''
$adminEmail = ''

if ($configure) {
    Set-EnvValue 'COOKIE_SECURE' '0'
    Set-EnvValue 'DOT_DOMAIN' ''
    Set-EnvValue 'DOT_PUBLIC_URL' ''
    if (YesNo 'Criar contas de demonstração (ana@demo.local e bruno@demo.local)?' 's') {
        Set-EnvValue 'DOT_DEMO_MODE' '1'
    } else {
        Set-EnvValue 'DOT_DEMO_MODE' '0'
        $adminCompany = Ask 'Nome da sua empresa'
        $adminEmail = Ask 'Seu e-mail (administrador)'
    }

    Write-Host ''
    Info 'IA 100% local: o Ollama roda em um container e nenhuma mensagem sai da máquina.'
    Info 'Precisa de uns 8 GB de RAM livres para um modelo de 7B. Sem GPU, as respostas ficam mais lentas.'
    Info 'Se você já usa o Ollama instalado no Windows, responda "n" e escolha Ollama em Integrações.'
    if (YesNo 'Instalar a IA local (Ollama em container)?' 'n') {
        Set-EnvValue 'COMPOSE_PROFILES' 'ollama'
        Set-EnvValue 'OLLAMA_URL' 'http://ollama:11434/v1'
        Set-EnvValue 'LOCAL_LLM_TIMEOUT' '300'
        Info 'Modelos sugeridos: qwen2.5:7b (melhor qualidade) ou qwen2.5:3b (máquinas mais fracas).'
        Set-EnvValue 'DOT_OLLAMA_MODEL' (Ask 'Modelo' 'qwen2.5:7b')
        # Ja deixa a IA local como padrao de todos os bots.
        Set-EnvValue 'LLM_PROVIDER' 'ollama'
        Set-EnvValue 'LLM_MODEL' (Get-EnvValue 'DOT_OLLAMA_MODEL')
    } else {
        Set-EnvValue 'COMPOSE_PROFILES' ''
        Set-EnvValue 'OLLAMA_URL' 'http://host.docker.internal:11434/v1'
        Set-EnvValue 'DOT_OLLAMA_MODEL' ''
        if ((Get-EnvValue 'LLM_PROVIDER') -eq 'ollama') {
            Set-EnvValue 'LLM_PROVIDER' 'mock'
            Set-EnvValue 'LLM_MODEL' ''
        }
    }
}
Write-Host ''

# --- Subir --------------------------------------------------------------------
Bold '3. Subindo o Dot (a primeira vez demora alguns minutos)'
Compose up --build -d
if ($LASTEXITCODE -ne 0) { Fail 'O Docker Compose falhou. Veja a mensagem acima.' }

Info 'Aguardando a API responder...'
$ready = $false
$deadline = (Get-Date).AddMinutes(3)
do {
    try {
        $health = Invoke-RestMethod -Uri 'http://127.0.0.1:8077/api/health' -TimeoutSec 2
        if ($health.status -eq 'ok') { $ready = $true }
    } catch { Start-Sleep -Seconds 2 }
} while (-not $ready -and (Get-Date) -lt $deadline)
if (-not $ready) {
    Compose ps -a
    Compose logs --tail=40 bootstrap api worker web
    Fail 'O Dot não respondeu a tempo. Veja os logs acima.'
}
Info 'API pronta.'

$model = Get-EnvValue 'DOT_OLLAMA_MODEL'
if ((",$(Get-EnvValue 'COMPOSE_PROFILES')," -like '*,ollama,*') -and $model) {
    Info "Baixando o modelo $model (pode levar vários minutos)..."
    Compose exec -T ollama ollama pull $model
    if ($LASTEXITCODE -ne 0) { Warn "Não consegui baixar o modelo. Tente: docker compose exec ollama ollama pull $model" }
}

$invite = ''
if ($adminCompany -and $adminEmail) {
    $output = Compose exec -T api python -m app.provision $adminCompany $adminEmail --url $publicUrl 2>&1
    if ($LASTEXITCODE -eq 0) { $invite = "$($output | Select-Object -Last 1)".Trim() }
    else { Warn "Não consegui criar o workspace: $output" }
}
Write-Host ''

# --- Resumo -------------------------------------------------------------------
Bold 'Pronto!'
Info "Endereço: $publicUrl"
if ($invite) {
    Info 'Abra este link para criar a conta do administrador (vale 72 horas):'
    Info "  $invite"
} elseif ((Get-EnvValue 'DOT_DEMO_MODE') -eq '1') {
    Info "Entre com ana@demo.local ou bruno@demo.local, senha: $(Get-EnvValue 'DEMO_PASSWORD')"
}
if ($model) { Info "IA local ligada para todos os bots: Ollama com o modelo $model." }
Write-Host ''
Info 'Para iniciar de novo depois: dê dois cliques em iniciar-dot.cmd'
Info 'Para parar: docker compose down'

Start-Process ($(if ($invite) { $invite } else { $publicUrl }))
Read-Host 'Pressione Enter para fechar' | Out-Null
