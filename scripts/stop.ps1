$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

Push-Location -LiteralPath $root
try {
    & docker compose stop
    if ($LASTEXITCODE -ne 0) { throw 'Could not stop the local app.' }
} finally {
    Pop-Location
}
