param(
    [switch]$Build,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

Push-Location -LiteralPath $root
try {
    $engine = & docker version --format '{{.Server.Version}}'
    if ($LASTEXITCODE -ne 0) { throw 'Docker Desktop Linux engine is unavailable. Start Docker Desktop with WSL 2 and verify your Docker access.' }
    if ($engine -notmatch '^(\d+)\.' -or [int]$Matches[1] -lt 28) { throw 'Docker Engine 28 or newer is required for loopback-only port publishing.' }

    $arguments = @('compose', 'up', '-d', '--wait', '--wait-timeout', '120')
    if ($Build) { $arguments += '--build' } else { $arguments += '--no-build' }
    & docker @arguments
    if ($LASTEXITCODE -ne 0) {
        throw 'Container startup failed. Check Docker output for a port conflict or a missing image. If the port is busy, set APP_PORT in .env.'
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
