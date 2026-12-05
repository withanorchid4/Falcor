$ErrorActionPreference = 'Stop'
$taskRuntime = Join-Path $PSScriptRoot 'runtime'
$env:FALCOR_KAJIYA_RTR = '1'
$env:FALCOR_DEVMODE = '0'
$env:FALCOR_KAJIYA_RTR_REUSE_DIFFUSE = '0'
$taskViewer = Start-Process -FilePath (Join-Path $taskRuntime 'Mogwai.exe') -ArgumentList @('--device-type','d3d12','--script',(Join-Path $PSScriptRoot 'preview.py'),'--width','1280','--height','720','--logfile',(Join-Path $PSScriptRoot 'preview-Mogwai.log')) -WorkingDirectory $taskRuntime -WindowStyle Normal -RedirectStandardOutput (Join-Path $PSScriptRoot 'preview-console.log') -RedirectStandardError (Join-Path $PSScriptRoot 'preview-error.log') -PassThru
$taskViewer.Id | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'viewer.pid')
Write-Output "Falcor Kajiya RTR diagnostic PID: $($taskViewer.Id)"
