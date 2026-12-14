# Configura a API HTTP do SendGrid no recurso do Coolify via API v1.
# Segredos são solicitados no terminal; nunca passe chaves como argumentos.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$CoolifyUrl,

    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9_-]+$')]
    [string]$ResourceUuid,

    [Parameter(Mandatory = $true)]
    [ValidateSet('applications', 'services')]
    [string]$ResourceType,

    [Parameter(Mandatory = $true)]
    [string]$PublicUrl,

    [string]$FromEmail = 'noreply@xunseen.com',
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

function Require-HttpsOrigin([string]$Value, [string]$Label) {
    $uri = $null
    if (-not [Uri]::TryCreate($Value, [UriKind]::Absolute, [ref]$uri) -or
        $uri.Scheme -ne 'https' -or [string]::IsNullOrWhiteSpace($uri.Host) -or
        $uri.UserInfo -or $uri.Query -or $uri.Fragment -or $uri.AbsolutePath -ne '/') {
        throw "$Label deve ser a origem HTTPS, sem caminho, query ou fragmento."
    }
    return $uri.GetLeftPart([UriPartial]::Authority)
}

$coolify = Require-HttpsOrigin $CoolifyUrl 'CoolifyUrl'
$public = Require-HttpsOrigin $PublicUrl 'PublicUrl'
try {
    $address = [System.Net.Mail.MailAddress]::new($FromEmail)
    if ($address.Address -ne $FromEmail -or
        $FromEmail -cnotmatch '^[\x21-\x7E]+$' -or
        $FromEmail -cnotmatch '^[^@]+@[^@]+\.[^@]+$') {
        throw 'Endereço inválido.'
    }
} catch {
    throw 'FromEmail deve ser um endereço de e-mail simples e verificado no SendGrid.'
}

$path = "$coolify/api/v1/$ResourceType/$ResourceUuid"
$keys = @(
    'DOT_PUBLIC_URL', 'DOT_DEMO_MODE', 'COOKIE_SECURE',
    'DOT_MAIL_FROM', 'DOT_SENDGRID_API_KEY'
)
Write-Host "Recurso: $ResourceType/$ResourceUuid em $coolify"
Write-Host "App: $public | Remetente: $FromEmail"
Write-Host "Variáveis que serão atualizadas: $($keys -join ', ')"
if ($DryRun) {
    Write-Host 'DryRun: nenhuma chamada à API foi feita. Nenhum segredo foi solicitado.'
    return
}

$confirmation = Read-Host 'Digite CONFIGURAR para continuar'
if ($confirmation -cne 'CONFIGURAR') {
    throw 'Operação cancelada.'
}

$token = [System.Net.NetworkCredential]::new(
    '', (Read-Host 'Token de API do Coolify' -AsSecureString)
).Password
if ([string]::IsNullOrWhiteSpace($token) -or $token.Contains("`n") -or $token.Contains("`r")) {
    throw 'Token de API inválido.'
}
$headers = @{ Authorization = "Bearer $token"; Accept = 'application/json' }

try {
    # Confirma acesso ao recurso antes de solicitar a chave do SendGrid.
    $null = Invoke-RestMethod -Uri $path -Method Get -Headers $headers -TimeoutSec 20
} catch {
    $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 'conexão' }
    throw "Não foi possível acessar o recurso no Coolify (HTTP $status). Confira URL, tipo, UUID e permissão do token."
}

$sendgridKey = [System.Net.NetworkCredential]::new(
    '', (Read-Host 'Nova chave de API do SendGrid com permissao Mail Send (entrada oculta)' -AsSecureString)
).Password
if ($sendgridKey -notmatch '^SG\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$') {
    throw 'Chave SendGrid inválida. Gere uma nova chave com permissão Mail Send.'
}

$values = [ordered]@{
    DOT_PUBLIC_URL = $public
    DOT_DEMO_MODE = '0'
    COOKIE_SECURE = '1'
    DOT_MAIL_FROM = $FromEmail
    DOT_SENDGRID_API_KEY = $sendgridKey
}
$body = @{
    data = @($values.GetEnumerator() | ForEach-Object {
        @{ key = $_.Key; value = $_.Value; is_shown_once = ($_.Key -eq 'DOT_SENDGRID_API_KEY') }
    })
} | ConvertTo-Json -Depth 5 -Compress
try {
    $null = Invoke-RestMethod -Uri "$path/envs/bulk" -Method Patch -Headers $headers `
        -ContentType 'application/json' -Body $body -TimeoutSec 30
    $saved = @(Invoke-RestMethod -Uri "$path/envs" -Method Get -Headers $headers -TimeoutSec 20)
    $bad = @($keys | Where-Object {
        $key = $_
        @($saved | Where-Object { $_.key -eq $key -and -not $_.is_preview }).Count -ne 1
    })
    if ($bad.Count) {
        throw 'Variáveis ausentes ou duplicadas. Confira a lista no painel antes de implantar.'
    }
} catch {
    $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 'conexão' }
    throw "Coolify não confirmou a atualização/verificação (HTTP $status). Verifique as variáveis no painel antes de repetir."
} finally {
    $body = $null
    $sendgridKey = $null
    $token = $null
    $headers = $null
}
Write-Host 'Variáveis salvas no Coolify. A chave não foi exibida.'
Write-Host 'Reimplante o recurso no painel do Coolify para aplicar as variáveis.'
