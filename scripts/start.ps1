param(
    [switch]$Build,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path -Parent $PSScriptRoot

Push-Location -LiteralPath $root
try {
    $engine = & docker version --format '{{.Server.Version}}'
    if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop Linux engine is unavailable. Start Docker Desktop with WSL 2 and verify your Docker access.' }
    if ($engine -notmatch '^(\d+)\.' -or [int]$Matches[1] -lt 28) { throw 'Docker Engine 28 or newer is required for loopback-only port publishing.' }

    if ($Build) {
        Write-Host 'Building the app image...'
        & docker compose --progress plain build app
        if ($LASTEXITCODE -ne 0) {
            throw "App image build failed (Docker exit code $LASTEXITCODE). See the failed build step above."
        }
    }

    Write-Host 'Starting the app and Ollama...'
    & docker compose --progress plain up -d --no-build --wait --wait-timeout 120
    if ($LASTEXITCODE -ne 0) {
        $startupExitCode = $LASTEXITCODE
        Write-Host 'Container status:'
        & docker compose ps -a
        Write-Host 'Recent container logs:'
        & docker compose logs --no-color --tail 30 app ollama
        throw "Container startup failed (Docker exit code $startupExitCode). See the Docker error, status and logs above."
    }

    $published = & docker compose port app 8000
    if ($LASTEXITCODE -ne 0 -or $published -notmatch '^127\.0\.0\.1:\d+$') { throw 'The web port is not published on IPv4 loopback.' }
    $url = "http://$published"
    if ($NoBrowser) {
        Write-Output "App ready at $url. Run this script without -NoBrowser to open a browser session."
        return
    }

    $ticket = & docker compose exec -T app python -m app.cli browser-ticket
    if ($LASTEXITCODE -ne 0 -or $ticket -notmatch '^[A-Za-z0-9_-]{43}$') { throw 'Could not issue a browser ticket.' }
    Start-Process -FilePath "$url/#ticket=$ticket"
    Write-Output "App ready at $url."
} finally {
    Pop-Location
}
