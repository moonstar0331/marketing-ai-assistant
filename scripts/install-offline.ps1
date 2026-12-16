param(
    [switch]$VerifyOnly,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path -Parent $PSScriptRoot

Push-Location -LiteralPath $root
try {
    $release = Get-Content -Raw -LiteralPath 'release.json' | ConvertFrom-Json
    if ($release.format -ne 1 -or $release.platform -ne 'linux/amd64') { throw 'Unsupported offline release format or platform.' }
    $seen = @{}
    foreach ($entry in $release.files) {
        $parts = $entry.path -split '/'
        if ($entry.path -notmatch '^[-a-zA-Z0-9._]+(/[-a-zA-Z0-9._]+)*$' -or $parts -contains '..' -or $parts -contains '.' -or $seen.ContainsKey($entry.path)) {
            throw 'Invalid or duplicate path in release.json.'
        }
        $seen[$entry.path] = $true
        $item = Get-Item -LiteralPath $entry.path -Force
        if ($item.PSIsContainer -or $item.Length -ne $entry.bytes -or
            (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash -ne $entry.sha256) {
            throw "Release file verification failed: $($entry.path)"
        }
    }
    foreach ($name in @('images.tar', 'docker-compose.yml', 'docker/compose.offline.yml', '.env.example', 'scripts/start.ps1',
        'scripts/import-models.ps1', 'models/Modelfile.smoke', 'models/Modelfile.embedding',
        'models/Qwen3-0.6B-Q8_0.gguf', 'models/Qwen3-Embedding-0.6B-Q8_0.gguf')) {
        if (-not $seen.ContainsKey($name)) { throw "Missing release file: $name" }
    }
    Write-Host 'Offline release files verified.'
    if ($VerifyOnly) { return }

    $platform = & docker version --format '{{.Server.Os}}/{{.Server.Arch}}'
    if ($LASTEXITCODE -ne 0 -or $platform -ne $release.platform) { throw 'Start the Docker Desktop x64 Linux engine (WSL 2).' }
    & docker image load --platform $release.platform --input images.tar
    if ($LASTEXITCODE -ne 0) { throw 'Could not load the offline images.' }
    if (-not (Test-Path -LiteralPath '.env')) {
        Copy-Item -LiteralPath '.env.example' -Destination '.env'
    }
    & .\scripts\start.ps1 -Offline -NoBrowser
    & .\scripts\import-models.ps1
    & docker compose exec -T app python -m app.cli probe-model
    if ($LASTEXITCODE -ne 0) { throw 'Local generation or embedding probe failed. Check the model tags and docker compose logs.' }
    if (-not $NoBrowser) { & .\scripts\start.ps1 -Offline }
} finally {
    Pop-Location
}
