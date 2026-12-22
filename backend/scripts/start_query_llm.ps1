param([int]$Port = 8081, [string]$GpuDevice = 'Vulkan1', [switch]$Background)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$llmDirectory = Join-Path $projectRoot 'backend/data/retrieval/llm'
$server = Get-ChildItem -LiteralPath (Join-Path $llmDirectory 'runtime') -Filter 'llama-server.exe' -Recurse | Select-Object -First 1
$modelPath = Join-Path $llmDirectory 'Qwen2.5-3B-Instruct-Q4_K_M.gguf'
if (-not $server -or -not (Test-Path -LiteralPath $modelPath)) {
    throw 'Run .venv-ml/Scripts/python.exe backend/scripts/setup_query_llm.py first.'
}
$settings = Get-Content -LiteralPath (Join-Path $projectRoot 'backend/config/query-llm.json') -Raw | ConvertFrom-Json
$serverArguments = @('--model', ('"' + $modelPath + '"'), '--alias', $settings.model,
    '--host', '127.0.0.1', '--port', $Port, '--ctx-size', 4096, '--parallel', 1,
    '--device', $GpuDevice, '--split-mode', 'none', '--n-gpu-layers', 99,
    '--batch-size', 256, '--ubatch-size', 128, '--no-webui')
if ($Background) {
    $process = Start-Process -FilePath $server.FullName -ArgumentList $serverArguments -WorkingDirectory $server.DirectoryName -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $llmDirectory 'server.stdout.log') -RedirectStandardError (Join-Path $llmDirectory 'server.stderr.log')
    $process.Id | Set-Content -LiteralPath (Join-Path $llmDirectory 'server.pid')
    Write-Output "Local LLM started: PID $($process.Id), http://127.0.0.1:$Port/v1"
    return
}
# Pass the unquoted model path when invoking the native process directly.
& $server.FullName --model $modelPath --alias $settings.model --host 127.0.0.1 --port $Port --ctx-size 4096 --parallel 1 --device $GpuDevice --split-mode none --n-gpu-layers 99 --batch-size 256 --ubatch-size 128 --no-webui
exit $LASTEXITCODE
