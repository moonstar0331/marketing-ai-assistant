param(
    [ValidatePattern('^[0-9]+\.[0-9]+\.[0-9]+([.-][a-zA-Z0-9.-]+)?$')]
    [string]$Version = '0.2.0',
    [string]$OutputDirectory = 'tmp/release'
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = Split-Path -Parent $PSScriptRoot

function Invoke-Docker {
    & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker command failed ($LASTEXITCODE): $($args -join ' ')" }
}

Push-Location -LiteralPath $root
try {
    $engine = Invoke-Docker version --format '{{.Server.Version}}'
    if ($engine -notmatch '^(\d+)\.' -or [int]$Matches[1] -lt 28) { throw 'Docker Engine 28 or newer is required.' }
    $base = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
    $target = Join-Path $base "marketing-ai-assistant-$Version"
    if (Test-Path -LiteralPath $target) { throw "The release directory already exists: $target" }

    $modelFiles = [ordered]@{
        'models/Qwen3-0.6B-Q8_0.gguf' = '9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031'
        'models/Qwen3-Embedding-0.6B-Q8_0.gguf' = '06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439'
    }
    foreach ($name in $modelFiles.Keys) {
        if ((Get-FileHash -LiteralPath $name -Algorithm SHA256).Hash -ne $modelFiles[$name]) {
            throw "Model hash does not match the pinned Qwen release: $name"
        }
    }

    $staging = "$target.partial-$([guid]::NewGuid().ToString('N'))"
    foreach ($directory in @('', 'docker', 'scripts', 'models', 'licenses')) {
        $destination = if ($directory) { Join-Path $staging $directory } else { $staging }
        New-Item -ItemType Directory -Path $destination -Force | Out-Null
    }
    $files = @(
        'docker-compose.yml', 'docker/compose.offline.yml', '.env.example',
        'scripts/start.ps1', 'scripts/stop.ps1', 'scripts/import-models.ps1', 'scripts/install-offline.ps1',
        'models/Modelfile.smoke', 'models/Modelfile.embedding'
    ) + @($modelFiles.Keys)
    foreach ($name in $files) {
        Copy-Item -LiteralPath $name -Destination (Join-Path $staging $name)
    }
    Copy-Item -LiteralPath 'docs/guides/OFFLINE.md' -Destination (Join-Path $staging 'OFFLINE.md')
    $files += 'OFFLINE.md'

    $app = "marketing-ai-assistant:$Version"
    $ollama = 'ollama/ollama:0.40.21'
    $examplePath = Join-Path $staging '.env.example'
    $releaseSettings = [IO.File]::ReadAllText($examplePath) -replace '(?m)^APP_IMAGE=[^\r\n]+', "APP_IMAGE=$app"
    [IO.File]::WriteAllText($examplePath, $releaseSettings, [Text.UTF8Encoding]::new($false))
    Invoke-Docker build --platform linux/amd64 -f docker/app.Dockerfile -t $app .
    Invoke-Docker pull --platform linux/amd64 $ollama
    Invoke-Docker image save --platform linux/amd64 --output (Join-Path $staging 'images.tar') $app $ollama

    $licenses = @{
        'licenses/Qwen-Apache-2.0.txt' = 'https://www.apache.org/licenses/LICENSE-2.0.txt'
        'licenses/Ollama-MIT.txt' = 'https://raw.githubusercontent.com/ollama/ollama/v0.40.21/LICENSE'
    }
    foreach ($name in $licenses.Keys) {
        Invoke-WebRequest -UseBasicParsing -Uri $licenses[$name] -OutFile (Join-Path $staging $name)
    }
    $images = [ordered]@{}
    foreach ($service in @('app', 'ollama')) {
        $tag = if ($service -eq 'app') { $app } else { $ollama }
        $details = Invoke-Docker image inspect --platform linux/amd64 $tag | ConvertFrom-Json
        $images[$service] = @{ tag = $tag; id = $details.Id; bytes = $details.Size; digests = @($details.RepoDigests) }
    }
    $manifestFiles = foreach ($name in ($files + @($licenses.Keys) + 'images.tar')) {
        $item = Get-Item -LiteralPath (Join-Path $staging $name) -Force
        @{ path = $name; bytes = $item.Length; sha256 = (Get-FileHash -LiteralPath $item.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
    }
    @{
        format = 1; version = $Version; platform = 'linux/amd64'; images = $images; files = @($manifestFiles)
        modelTags = @('marketing-qwen3:0.6b-q8-0', 'marketing-qwen3:embedding-0.6b-q8-0')
    } | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 -LiteralPath (Join-Path $staging 'release.json')
    Move-Item -LiteralPath $staging -Destination $target
    Write-Host "Offline release: $target"
    Get-FileHash -LiteralPath (Join-Path $target 'release.json') -Algorithm SHA256
} finally {
    Pop-Location
}
