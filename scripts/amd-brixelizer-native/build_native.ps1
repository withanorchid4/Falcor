$ErrorActionPreference='Stop'
$projectRoot=Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$sdkRoot=Join-Path $projectRoot 'build/amd-native/FidelityFX-SDK'
$cmakePath='C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
if(!(Test-Path -LiteralPath "$sdkRoot/.git")){
    git clone --depth 1 --branch v1.1.4 --filter=blob:none https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK.git $sdkRoot
    if($LASTEXITCODE -ne 0){throw 'SDK clone failed'}
}
Push-Location $sdkRoot
try {
    $revision=git rev-parse HEAD
    if($revision -ne 'c6efa6bf7f2027b3ec94f28578bb5965eabb9e55'){throw "Unexpected SDK revision $revision"}
    git apply --check "$PSScriptRoot/sample-harness.patch" 2>$null
    if($LASTEXITCODE -eq 0){git apply "$PSScriptRoot/sample-harness.patch"}
    else {
        git apply --reverse --check "$PSScriptRoot/sample-harness.patch" 2>$null
        if($LASTEXITCODE -ne 0){throw 'Harness patch conflicts with local edits'}
    }
    & $cmakePath -S sdk -B sdk/build -G 'Visual Studio 17 2022' -A x64 -DFFX_API_BACKEND=DX12_X64 -DFFX_BRIXELIZER=ON -DFFX_BRIXELIZER_GI=ON -DFFX_AUTO_COMPILE_SHADERS=1
    if($LASTEXITCODE -ne 0){throw 'SDK configure failed'}
    & $cmakePath --build sdk/build --config Release --parallel 4 -- /p:CL_MPcount=8 /nologo /v:minimal
    if($LASTEXITCODE -ne 0){throw 'SDK build failed'}
    & $cmakePath -S . -B build -G 'Visual Studio 17 2022' -A x64 -DBUILD_TYPE=SAMPLES_DX12 -DFFX_BRIXELIZER_GI=ON -DRUNTIME_SHADER_RECOMPILE=0
    if($LASTEXITCODE -ne 0){throw 'Sample configure failed'}
    & $cmakePath --build build --config ReleaseDX12 --target FFX_BRIXELIZER_GI --parallel 4 -- /p:CL_MPcount=8 /nologo /v:minimal
    if($LASTEXITCODE -ne 0){throw 'Sample build failed'}
} finally {Pop-Location}
& "$projectRoot/.venv-sdf/Scripts/python.exe" "$PSScriptRoot/fetch_support_media.py"
if($LASTEXITCODE -ne 0){throw 'Support texture download failed'}
& "$projectRoot/.venv-sdf/Scripts/python.exe" "$PSScriptRoot/prepare_sample.py" --mode gi --brick-size .2
if($LASTEXITCODE -ne 0){throw 'Scene preparation failed'}
