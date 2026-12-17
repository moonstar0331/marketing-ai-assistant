param(
    [switch]$Build,
    [switch]$Offline,
    [switch]$OpenAI,
    [switch]$GptOnly,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path -Parent $PSScriptRoot
$priorAppImage = $env:APP_IMAGE
$priorOllamaImage = $env:OLLAMA_IMAGE

Push-Location -LiteralPath $root
try {
    $engine = & docker version --format '{{.Server.Version}}'
    if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop Linux engine is unavailable. Start Docker Desktop with WSL 2 and verify your Docker access.' }
    if ($engine -notmatch '^(\d+)\.' -or [int]$Matches[1] -lt 28) { throw 'Docker Engine 28 or newer is required for loopback-only port publishing.' }
    $compose = @()
    if ($Offline -or (Test-Path -LiteralPath 'release.json')) {
        if ($GptOnly) { throw 'The offline distribution requires the local model service.' }
        if ($OpenAI) { throw 'The offline distribution does not include the GPT configuration.' }
        if ($Build) { throw 'Build is only available in the source checkout.' }
        $release = Get-Content -Raw -LiteralPath 'release.json' | ConvertFrom-Json
        $env:APP_IMAGE = $release.images.app.tag
        $env:OLLAMA_IMAGE = $release.images.ollama.tag
        foreach ($image in @($release.images.app, $release.images.ollama)) {
            $installedId = & docker image inspect --format '{{.Id}}' $image.tag
            if ($LASTEXITCODE -ne 0 -or $installedId -ne $image.id) {
                throw "The installed image for $($image.tag) does not match this release. Run scripts\install-offline.ps1."
            }
        }
        $compose = @('-f', 'docker-compose.yml', '-f', 'docker/compose.offline.yml')
        $config = & docker compose @compose config --format json
        if ($LASTEXITCODE -ne 0) { throw 'Could not read the offline Compose configuration.' }
        $models = ($config | ConvertFrom-Json).services.app.environment
        if ($models.APP_GENERATION_MODEL -ne $release.modelTags[0] -or $models.APP_EMBEDDING_MODEL -ne $release.modelTags[1]) {
            throw 'The .env model tags must match the generation and embedding models listed in release.json.'
        }
    } elseif ($OpenAI) {
        $compose = @('-f', 'docker-compose.yml', '-f', 'docker/compose.gpt.yml')
    }

    if ($Build) {
        Write-Host 'Building the app image...'
        & docker compose @compose --progress plain build app
        if ($LASTEXITCODE -ne 0) {
            throw "App image build failed (Docker exit code $LASTEXITCODE). See the failed build step above."
        }
    }

    $services = @()
    if ($GptOnly) {
        $services = @('app')
        Write-Host 'Starting the app for GPT and local document tools...'
    } else {
        Write-Host 'Starting the app and Ollama...'
    }
    & docker compose @compose --progress plain up -d --no-build --wait --wait-timeout 120 @services
    if ($LASTEXITCODE -ne 0) {
        $startupExitCode = $LASTEXITCODE
        Write-Host 'Container status:'
        & docker compose @compose ps -a
        Write-Host 'Recent container logs:'
        & docker compose @compose logs --no-color --tail 30 app ollama
        throw "Container startup failed (Docker exit code $startupExitCode). See the Docker error, status and logs above."
    }

    $published = & docker compose @compose port app 8000
    if ($LASTEXITCODE -ne 0 -or $published -notmatch '^127\.0\.0\.1:\d+$') { throw 'The web port is not published on IPv4 loopback.' }
    $url = "http://$published"
    if ($NoBrowser) {
        Write-Output "App ready at $url. Run this script without -NoBrowser to open a browser session."
        return
    }

    $ticket = & docker compose @compose exec -T app python -m app.cli browser-ticket
    if ($LASTEXITCODE -ne 0 -or $ticket -notmatch '^[A-Za-z0-9_-]{43}$') { throw 'Could not issue a browser ticket.' }
    Start-Process -FilePath "$url/#ticket=$ticket"
    Write-Output "App ready at $url."
} finally {
    $env:APP_IMAGE = $priorAppImage
    $env:OLLAMA_IMAGE = $priorOllamaImage
    Pop-Location
}
