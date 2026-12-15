$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

Push-Location -LiteralPath $root
try {
    $configuration = & docker compose config --format json
    if ($LASTEXITCODE -ne 0) { throw 'Could not resolve Docker Compose configuration.' }
    $appEnvironment = ($configuration | ConvertFrom-Json).services.app.environment
    $mountedModels = @{
        'marketing-qwen3:0.6b-q8-0' = 'smoke'
        'marketing-qwen3.5:4b-q4-k-m' = 'quality'
        'marketing-qwen3:embedding-0.6b-q8-0' = 'embedding'
    }
    foreach ($tag in @($appEnvironment.APP_GENERATION_MODEL, $appEnvironment.APP_EMBEDDING_MODEL)) {
        if (-not $mountedModels.ContainsKey($tag)) { throw "No local Modelfile is registered for $tag." }
        & docker compose exec -T ollama ollama create $tag -f "/models/Modelfile.$($mountedModels[$tag])"
        if ($LASTEXITCODE -ne 0) { throw "Could not register $tag. Check the mounted GGUF file and Modelfile." }
    }
} finally {
    Pop-Location
}
