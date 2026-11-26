param([Parameter(Mandatory=$true)][string]$SdkRoot,[string]$CMake='cmake')
$ErrorActionPreference='Stop'
$revision='c6efa6bf7f2027b3ec94f28578bb5965eabb9e55'
$SdkRoot=[IO.Path]::GetFullPath($SdkRoot)
if (!(Test-Path "$SdkRoot/.git")) {
    if ((Test-Path $SdkRoot) -and (Get-ChildItem -Force $SdkRoot)) { throw 'SDK destination must be empty' }
    git clone --branch v1.1.4 --depth 1 https://github.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK.git $SdkRoot
    if ($LASTEXITCODE -ne 0) { throw 'SDK clone failed' }
}
if ((git -C $SdkRoot rev-parse HEAD) -ne $revision) { throw 'Unexpected SDK revision' }
# No sample patch is required: only unmodified SDK libraries are built.
& $CMake -S "$SdkRoot/sdk" -B "$SdkRoot/sdk/build" -G 'Visual Studio 17 2022' -A x64 -DFFX_API_BACKEND=DX12_X64 -DFFX_BRIXELIZER=ON -DFFX_AUTO_COMPILE_SHADERS=1
if ($LASTEXITCODE -ne 0) { throw 'SDK configure failed' }
& $CMake --build "$SdkRoot/sdk/build" --config Release --parallel 4 -- /p:CL_MPcount=8 /nologo /v:minimal
if ($LASTEXITCODE -ne 0) { throw 'SDK build failed' }
