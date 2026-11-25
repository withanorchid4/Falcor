param([double]$BrickSize=.2)
$ErrorActionPreference='Stop'
$projectRoot=Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
& "$projectRoot/.venv-sdf/Scripts/python.exe" "$PSScriptRoot/prepare_sample.py" --mode gi --brick-size $BrickSize
if($LASTEXITCODE -ne 0){throw 'Scene preparation failed'}
$sdkBin=Join-Path $projectRoot 'build/amd-native/FidelityFX-SDK/bin'
# Interactive entry point for the user; F1/F2 show settings and profiler.
Push-Location $sdkBin
try { & './FFX_BRIXELIZER_GI_DX12.exe' }
finally { Pop-Location }
