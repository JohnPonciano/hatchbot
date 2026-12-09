# Instalador do Dot para Windows (Docker Desktop).
#
#   Dê dois cliques em instalar.cmd, ou no PowerShell:
#   powershell -ExecutionPolicy Bypass -File .\instalar.ps1
#
# Gera o .env com senhas aleatórias, pergunta se você quer contas de demonstração
# e se liga a um Ollama que já está rodando, e sobe tudo com Docker. Pode rodar de novo quando quiser.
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

if ($configure) {
    Set-EnvValue 'COOKIE_SECURE' '0'
    Set-EnvValue 'DOT_DOMAIN' ''
    Set-EnvValue 'DOT_PUBLIC_URL' ''
    Set-EnvValue 'DOT_LOCAL_SIGNUP' '1'
    if (YesNo 'Criar contas de demonstração (ana@demo.local e bruno@demo.local)?' 's') {
        Set-EnvValue 'DOT_DEMO_MODE' '1'
    } else {
        Set-EnvValue 'DOT_DEMO_MODE' '0'
    }

    Write-Host ''
    Info 'IA local: o ZaiZai se conecta a um Ollama que já está rodando, nesta máquina ou em outro'
    Info 'computador (na rede ou pela internet). Instale o Ollama em https://ollama.com/download.'
    if (YesNo 'Conectar a um Ollama e usar como padrão de todos os bots?' 'n') {
        Info 'Nesta máquina: deixe o padrão. Em outro computador: use o endereço dele, por exemplo'
        Info 'http://192.168.1.50:11434/v1. Lá, rode o Ollama com OLLAMA_HOST=0.0.0.0.'
        Set-EnvValue 'OLLAMA_URL' (Ask 'Endereço da API do Ollama' 'http://host.docker.internal:11434/v1')
        Set-EnvValue 'LOCAL_LLM_TIMEOUT' '300'
        Info 'Modelos sugeridos: qwen2.5:7b (melhor qualidade) ou qwen2.5:3b (máquinas mais fracas).'
        Info 'Baixe o modelo no computador do Ollama com: ollama pull <modelo>'
        Set-EnvValue 'LLM_PROVIDER' 'ollama'
        Set-EnvValue 'LLM_MODEL' (Ask 'Modelo' 'qwen2.5:7b')
    } else {
        Set-EnvValue 'OLLAMA_URL' 'http://host.docker.internal:11434/v1'
        if ((Get-EnvValue 'LLM_PROVIDER') -eq 'ollama') {
            Set-EnvValue 'LLM_PROVIDER' 'mock'
            Set-EnvValue 'LLM_MODEL' ''
        }
    }
    Set-EnvValue 'DOT_OLLAMA_MODEL' ''
}
Write-Host ''

# O container do Ollama saiu do ZaiZai: instalações antigas passam a usar o Ollama da máquina.
if ((Get-EnvValue 'OLLAMA_URL') -eq 'http://ollama:11434/v1') {
    Set-EnvValue 'OLLAMA_URL' 'http://host.docker.internal:11434/v1'
    Warn 'O Ollama não roda mais dentro do ZaiZai. Instale em https://ollama.com/download'
    Warn "e baixe o modelo com: ollama pull $(Get-EnvValue 'LLM_MODEL')"
}
$profiles = @((Get-EnvValue 'COMPOSE_PROFILES') -split ',' | Where-Object { $_ -and $_ -ne 'ollama' })
Set-EnvValue 'COMPOSE_PROFILES' ($profiles -join ',')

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

Write-Host ''

# --- Resumo -------------------------------------------------------------------
Bold 'Pronto!'
Info "Endereço: $publicUrl"
if ((Get-EnvValue 'DOT_DEMO_MODE') -eq '1') {
    Info "Entre com ana@demo.local ou bruno@demo.local, senha: $(Get-EnvValue 'DEMO_PASSWORD')"
}
if ((Get-EnvValue 'DOT_LOCAL_SIGNUP') -eq '1') {
    Info 'Abra Cadastrar no login para criar o primeiro workspace, se ainda não houver um.'
}
if ((Get-EnvValue 'LLM_PROVIDER') -eq 'ollama') {
    Info "IA local ligada para todos os bots: Ollama em $(Get-EnvValue 'OLLAMA_URL') com o modelo $(Get-EnvValue 'LLM_MODEL')."
}
Write-Host ''
Info 'Para iniciar de novo depois: dê dois cliques em iniciar-dot.cmd'
Info 'Para parar: docker compose down'

Start-Process $publicUrl
Read-Host 'Pressione Enter para fechar' | Out-Null
