param(
    [ValidateSet('gi','direct','trace','trace-only','shaded','normal','diffuse','specular')][string]$Mode='gi',
    [double]$BrickSize=.2,
    [int]$Frames=240,
    [int]$EndCascade=7,
    [double]$SolveEpsilon=.5,
    [switch]$ExportRaw,
    [switch]$SkipGIUpdate,
    [switch]$FloatOutput,
    [string]$RunName=''
)
$ErrorActionPreference='Stop'
$projectRoot=Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$sdkRoot=Join-Path $projectRoot 'build/amd-native/FidelityFX-SDK'
$taskPython=Join-Path $projectRoot '.venv-sdf/Scripts/python.exe'
Push-Location $projectRoot
try {
    $prepareFlags=@()
    if($ExportRaw){$prepareFlags+='--export-raw'}
    if($SkipGIUpdate){$prepareFlags+='--skip-gi-update'}
    if($FloatOutput){$prepareFlags+='--float-output'}
    & $taskPython -I (Join-Path $PSScriptRoot 'prepare_sample.py') @prepareFlags --mode $Mode --brick-size $BrickSize --end-cascade $EndCascade --solve-epsilon $SolveEpsilon
    if($LASTEXITCODE -ne 0){throw 'Preparing native sample failed'}
    if(!$RunName){$RunName="$Mode-brick-$BrickSize"}
    if($RunName -notmatch '^[a-zA-Z0-9._-]+$'){throw 'RunName must be a simple folder name'}
    $runFolder=Join-Path $projectRoot "build/amd-native/results/$RunName"
    New-Item -ItemType Directory -Force $runFolder | Out-Null
    Copy-Item -LiteralPath "$sdkRoot/bin/configs/brixelizergiconfig.json" -Destination "$runFolder/sample-config.json"
    $previousUi=$env:AMD_NATIVE_HIDE_UI
    try {
        $env:AMD_NATIVE_HIDE_UI='1'
        $argsText="-benchmark duration=$Frames path=$($runFolder.Replace('\','/')) json -screenshot"
        $nativeProcess=Start-Process -FilePath "$sdkRoot/bin/FFX_BRIXELIZER_GI_DX12.exe" -ArgumentList $argsText -WorkingDirectory "$sdkRoot/bin" -WindowStyle Hidden -PassThru -Wait -RedirectStandardOutput "$runFolder/console.log" -RedirectStandardError "$runFolder/stderr.log"
    } finally {$env:AMD_NATIVE_HIDE_UI=$previousUi}
    $nativeProcess.WaitForExit()
    if(Test-Path -LiteralPath "$sdkRoot/bin/native-context.json"){Copy-Item -LiteralPath "$sdkRoot/bin/native-context.json" -Destination "$runFolder/native-context.json"}
    if(($Mode -eq 'trace-only' -or $ExportRaw) -and (Test-Path "$sdkRoot/bin/native-trace-result.bin")){Copy-Item "$sdkRoot/bin/native-trace-result.bin" "$runFolder/native-trace-result.bin"}
    Copy-Item -LiteralPath "$sdkRoot/bin/Cauldron.log" -Destination "$runFolder/Cauldron.log"
    if($nativeProcess.ExitCode -ne 0){throw "Native sample exited with $($nativeProcess.ExitCode): $runFolder"}
    if(!(Get-ChildItem -LiteralPath $runFolder -Filter '*-perf-*.json')){throw "Native sample did not export timings: $runFolder"}
    Write-Output "NATIVE_SAMPLE_PASS $RunName"
} finally {Pop-Location}
