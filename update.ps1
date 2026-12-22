# Atualiza uma instalação existente do Hatchbot no Windows (Docker Compose v2).
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File .\update.ps1
# -Pasta aponta para uma instalação existente. -Projeto repete o nome do Compose.
# -SemGit usa os arquivos já copiados. -BackupExterno recebe um dump do provedor.
[CmdletBinding()]
param(
    [string]$Pasta = $PSScriptRoot,
    [string]$Projeto,
    [switch]$SemGit,
    [string]$BackupExterno
)

# No Windows PowerShell 5.1, os programas externos escrevem progresso no stderr.
# Conferimos o código de saída deles e usamos -ErrorAction Stop nas operações de arquivo.
$ErrorActionPreference = 'Continue'
$backupDir = $null
$updateLock = $null
$locationChanged = $false
$exitCode = 0

function Invoke-Checked([string]$Program, [string[]]$Arguments, [string]$Failure) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw $Failure }
}

function Compose([string[]]$Arguments, [string]$Failure) {
    Invoke-Checked $docker (@('compose') + $composeOptions + $Arguments) $Failure
}

function Read-ComposeConfig {
    $output = Compose @('config', '--format', 'json') 'Confira o compose.yaml e o .env da instalação.'
    if (-not $output) { throw 'O Docker Compose não retornou a configuração.' }
    return ($output -join "`n" | ConvertFrom-Json -ErrorAction Stop)
}

try {
    Push-Location -LiteralPath $Pasta -ErrorAction Stop
    $locationChanged = $true
    if (-not (Test-Path -LiteralPath 'compose.yaml' -PathType Leaf)) {
        throw 'Informe a pasta da instalação existente com -Pasta.'
    }

    $dockerCommand = Get-Command docker -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    $docker = if ($dockerCommand) { $dockerCommand.Source } elseif ($env:ProgramFiles) {
        Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe'
    }
    if (-not $docker -or -not (Test-Path -LiteralPath $docker -PathType Leaf)) {
        throw 'Abra o Docker Desktop e confira se o comando docker está disponível.'
    }
    $composeOptions = @()
    if ($Projeto) { $composeOptions = @('--project-name', $Projeto) }
    Invoke-Checked $docker @('info', '--format', '{{.ServerVersion}}') 'Abra o Docker Desktop e aguarde a inicialização.' | Out-Null
    $config = Read-ComposeConfig
    $projectName = $config.name
    if (-not $projectName) { throw 'Não foi possível identificar o projeto Docker Compose.' }

    # Fixe o nome resolvido antes de atualizar os arquivos Git.
    $composeOptions = @('--project-name', $projectName)
    $web = Compose @('ps', '-a', '-q', 'web') 'Não foi possível localizar o contêiner web.'
    if (-not $web) {
        throw "Instalação existente não encontrada no projeto '$projectName'. Use a pasta e o nome de projeto originais."
    }
    $localDb = -not $config.services.api.environment.DATABASE_URL -and $config.services.db.deploy.replicas -ne 0
    $volumes = @('postgres', 'integration-secrets', 'browser-profiles')
    foreach ($volume in $volumes) {
        if ($volume -eq 'postgres' -and -not $localDb) { continue }
        $name = $config.volumes.$volume.name
        if (-not $name) { throw "Volume $volume ausente na configuração do projeto." }
        Invoke-Checked $docker @('volume', 'inspect', '--format', '{{.Name}}', $name) "Volume existente não encontrado: $name." | Out-Null
    }

    if (-not $env:LOCALAPPDATA) { throw 'LOCALAPPDATA indisponível para guardar o backup privado.' }
    $backupRoot = Join-Path $env:LOCALAPPDATA "Hatchbot\Backups\$projectName"
    New-Item -ItemType Directory -Path $backupRoot -Force -ErrorAction Stop | Out-Null
    try {
        $updateLock = [System.IO.File]::Open(
            (Join-Path $backupRoot 'atualizacao.lock'), 'OpenOrCreate', 'ReadWrite', 'None'
        )
    } catch {
        throw "Não foi possível bloquear a atualização de '$projectName'. Confira se outro atualizador está aberto."
    }

    $externalFile = $null
    if (-not $localDb) {
        if (-not $BackupExterno) {
            throw 'O banco está fora do Docker local. Faça o backup no provedor e passe o arquivo com -BackupExterno.'
        }
        $externalFile = Get-Item -LiteralPath $BackupExterno -ErrorAction Stop
        if ($externalFile.PSIsContainer -or $externalFile.Length -eq 0) { throw 'Informe um arquivo de backup externo válido.' }
    }

    $upstream = $null
    if (-not $SemGit -and (Test-Path -LiteralPath '.git')) {
        $gitCommand = Get-Command git -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $gitCommand) { throw 'O Git não está disponível. Instale-o ou use -SemGit após copiar os arquivos novos.' }
        $git = $gitCommand.Source
        # O iniciador antigo do Windows pode aparecer como modificado apenas por CRLF.
        $dirty = Invoke-Checked $git @('diff', '--name-only', '--no-ext-diff', '--ignore-cr-at-eol', '--', '.') 'Não foi possível verificar os arquivos do Git.'
        $staged = Invoke-Checked $git @('diff', '--cached', '--name-only', '--no-ext-diff', '--', '.') 'Não foi possível verificar o índice do Git.'
        if ($dirty -or $staged) { throw 'Há alterações locais no Git. Guarde-as antes de atualizar ou use -SemGit para reconstruir a versão atual.' }
        Invoke-Checked $git @('rev-parse', '--verify', '@{upstream}') 'Configure a branch remota antes de atualizar.' | Out-Null
        Invoke-Checked $git @('fetch') 'Não foi possível buscar a versão remota.'
        $upstream = Invoke-Checked $git @('rev-parse', '--verify', '@{upstream}') 'Não foi possível localizar a revisão remota.'
        Invoke-Checked $git @('merge-base', '--is-ancestor', 'HEAD', $upstream) 'A branch remota não pode ser aplicada em avanço rápido.'
        $trackedEnv = Invoke-Checked $git @('ls-tree', '--name-only', $upstream, '--', '.env') 'Não foi possível verificar o .env na versão remota.'
        if ($trackedEnv) { throw 'A versão remota inclui um .env. Preserve a configuração da instalação antes de continuar.' }
    }

    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $id = [guid]::NewGuid().ToString('N').Substring(0, 8)
    $backupDir = Join-Path $backupRoot "$stamp-$id"
    New-Item -ItemType Directory -Path $backupDir -ErrorAction Stop | Out-Null
    Write-Host "Salvando backup em $backupDir"
    if (Test-Path -LiteralPath '.env' -PathType Leaf) {
        Copy-Item -LiteralPath '.env' -Destination $backupDir -ErrorAction Stop
    }
    Compose @('cp', 'api:/var/lib/dot-secrets/integrations.key', (Join-Path $backupDir 'integrations.key')) 'O backup da chave das integrações falhou.'

    if ($localDb) {
        $temporaryDump = "/tmp/dot-update-$id.dump"
        try {
            Compose @('exec', '-T', 'db', 'pg_dump', '-U', 'dot', '-d', 'dot', '-Fc', '-f', $temporaryDump) 'O backup do banco falhou. Confira se o serviço db está rodando.'
            Compose @('exec', '-T', 'db', 'pg_restore', '--list', $temporaryDump) 'O arquivo de backup não pôde ser verificado.' | Out-Null
            $dump = Join-Path $backupDir 'postgres.dump'
            Compose @('cp', "db:$temporaryDump", $dump) 'Não foi possível copiar o banco para o PC.'
            if ((Get-Item -LiteralPath $dump -ErrorAction Stop).Length -eq 0) { throw 'A cópia do banco ficou vazia.' }
        } finally {
            & $docker compose @composeOptions exec -T db rm -f $temporaryDump 2>$null | Out-Null
        }
    } else {
        Copy-Item -LiteralPath $externalFile.FullName -Destination (Join-Path $backupDir ('banco-externo-' + $externalFile.Name)) -ErrorAction Stop
    }

    $browserContainer = Compose @('ps', '--all', '--quiet', 'browser') 'Não foi possível verificar o navegador.'
    if ($browserContainer) {
        $runningBrowser = Compose @('ps', '--status', 'running', '--quiet', 'browser') 'Não foi possível verificar o estado do navegador.'
        $backupContainer = "$projectName-browser-backup-$id"
        try {
            if ($runningBrowser) {
                Compose @('stop', 'browser') 'Não foi possível pausar o navegador para o backup.'
            }
            Compose @('run', '-T', '--no-deps', '--name', $backupContainer, '--user', '0',
                '--entrypoint', 'tar', 'browser', '-C', '/profiles', '-cf', '/tmp/browser-profiles.tar', '.') 'O backup dos perfis de navegador falhou.'
            $archive = Join-Path $backupDir 'browser-profiles.tar'
            Invoke-Checked $docker @('cp', "${backupContainer}:/tmp/browser-profiles.tar", $archive) 'Não foi possível copiar o backup do navegador.'
            if ((Get-Item -LiteralPath $archive -ErrorAction Stop).Length -eq 0) {
                throw 'O backup do navegador ficou vazio.'
            }
        } finally {
            & $docker rm -f $backupContainer 2>$null | Out-Null
            if ($runningBrowser) {
                Compose @('start', 'browser') 'Não foi possível reiniciar o navegador.'
            }
        }
    }

    # Os logins de cada bot ficam em volumes próprios, criados pelo supervisor fora do compose.yaml.
    $botVolumes = @(Invoke-Checked $docker @('volume', 'ls', '--quiet', '--filter', 'name=zaizai-profiles-') 'Não foi possível listar os logins dos bots.' |
        Where-Object { $_ -like 'zaizai-profiles-*' })
    if ($botVolumes.Count -gt 0) {
        $supervisor = $null
        # Sem supervisor (desligado na instalação), o serviço browser tem a mesma imagem.
        foreach ($service in @('browser-supervisor', 'browser')) {
            $supervisor = Invoke-Checked $docker @('ps', '--all', '--quiet', '--filter', "label=com.docker.compose.service=$service",
                '--filter', "label=com.docker.compose.project=$projectName") 'Não foi possível localizar o serviço do navegador.' | Select-Object -First 1
            if ($supervisor) { break }
        }
        if (-not $supervisor) { throw 'Não encontrei os contêineres do navegador para copiar os logins dos bots.' }
        $image = Invoke-Checked $docker @('inspect', '--format', '{{.Image}}', $supervisor) 'Não foi possível ler a imagem do navegador.'
        $supervisorRunning = (Invoke-Checked $docker @('inspect', '--format', '{{.State.Running}}', $supervisor) 'Não foi possível ler o serviço do navegador.') -eq 'true'
        $loginsContainer = "$projectName-logins-backup-$id"
        try {
            # O supervisor para primeiro: ligado, ele acordaria um navegador no meio da cópia.
            if ($supervisorRunning) { Invoke-Checked $docker @('stop', $supervisor) 'Não foi possível pausar o serviço do navegador.' | Out-Null }
            $machines = @(Invoke-Checked $docker @('ps', '--quiet', '--filter', 'label=zaizai.bot') 'Não foi possível listar os navegadores dos bots.')
            if ($machines.Count -gt 0) {
                Invoke-Checked $docker (@('stop', '-t', '30') + $machines) 'Não foi possível pausar os navegadores dos bots.' | Out-Null
            }
            $mounts = @()
            foreach ($volume in $botVolumes) { $mounts += @('--volume', "${volume}:/bots/${volume}:ro") }
            Invoke-Checked $docker (@('run', '--name', $loginsContainer, '--network', 'none', '--user', '0', '--entrypoint', 'tar') +
                $mounts + @($image, '-C', '/bots', '-cf', '/tmp/logins.tar', '.')) 'O backup dos logins dos bots falhou.'
            $logins = Join-Path $backupDir 'logins-dos-bots.tar'
            Invoke-Checked $docker @('cp', "${loginsContainer}:/tmp/logins.tar", $logins) 'Não foi possível copiar os logins dos bots.'
            if ((Get-Item -LiteralPath $logins -ErrorAction Stop).Length -eq 0) { throw 'O backup dos logins dos bots ficou vazio.' }
            Write-Host "Logins de $($botVolumes.Count) bot(s) salvos."
        } finally {
            & $docker rm -f $loginsContainer 2>$null | Out-Null
            if ($supervisorRunning) { Invoke-Checked $docker @('start', $supervisor) 'Não foi possível religar o serviço do navegador.' | Out-Null }
        }
    }

    if ($upstream) {
        Invoke-Checked $git @('merge', '--ff-only', '--no-overwrite-ignore', $upstream) 'O Git não conseguiu aplicar a atualização.'
        $newConfig = Read-ComposeConfig
        foreach ($volume in $volumes) {
            if ($config.volumes.$volume.name -cne $newConfig.volumes.$volume.name) {
                throw "A versão nova mudou o volume $volume. A atualização dos contêineres foi interrompida."
            }
        }
        if ($config.services.api.environment.DATABASE_URL -cne $newConfig.services.api.environment.DATABASE_URL -or
            $config.services.api.environment.DB_SCHEMA -cne $newConfig.services.api.environment.DB_SCHEMA -or
            $config.services.db.deploy.replicas -ne $newConfig.services.db.deploy.replicas) {
            throw 'A versão nova mudou a configuração do banco. A atualização dos contêineres foi interrompida.'
        }
    }

    Write-Host 'Construindo a nova versão e aplicando as migrações...'
    Compose @('up', '-d', '--build') 'O Docker Compose não conseguiu atualizar o Hatchbot.'

    $deadline = (Get-Date).AddMinutes(2)
    do {
        $response = & $docker compose @composeOptions exec -T web wget -Y off -T 3 -q -O - http://127.0.0.1/api/health 2>$null
        if ($LASTEXITCODE -eq 0 -and ($response -join '') -match '"status"\s*:\s*"ok"') {
            Write-Host "Hatchbot atualizado. Backup: $backupDir" -ForegroundColor Green
            break
        }
        Start-Sleep -Seconds 2
    } while ((Get-Date) -lt $deadline)

    if ($LASTEXITCODE -ne 0 -or ($response -join '') -notmatch '"status"\s*:\s*"ok"') {
        & $docker compose @composeOptions ps -a
        throw 'O app não respondeu após a atualização. Confira os logs de bootstrap, api e web.'
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    if ($backupDir) { Write-Host "Arquivos da tentativa de backup: $backupDir" }
    $exitCode = 1
} finally {
    if ($updateLock) { $updateLock.Dispose() }
    if ($locationChanged) { Pop-Location }
}
exit $exitCode
