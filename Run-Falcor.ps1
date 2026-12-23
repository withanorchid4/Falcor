param(
    [string]$Scene = '',
    [switch]$FloorMirror,
    [ValidateSet('vulkan', 'd3d12')]
    [string]$Device = 'd3d12',
    [ValidateSet('PathTracer', 'Probe', 'DDGI', 'DDGI-KajiyaRTDGI', 'LumenScreenProbe', 'WorldCache', 'SHaRC', 'Kajiya', 'Kajiya-RTDGI', 'SurfelGI')]
    [string]$Renderer = 'PathTracer',
    [ValidateSet('manual', 'auto', 'bake', 'load')][string]$Mode = 'manual',
    [ValidateRange(1, 65536)][int]$Samples = 2048,
    [string]$Revision = '1'
)

$ErrorActionPreference = 'Stop'
$ueScenes = @('SponzaUE', 'SponzaUELambert')

# With no scene supplied, use this as the single interactive entry point.
if (-not $PSBoundParameters.ContainsKey('Scene')) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    [System.Windows.Forms.Application]::EnableVisualStyles()

    $form = New-Object System.Windows.Forms.Form
    $form.Text = 'Falcor Scene Launcher'
    $form.StartPosition = 'CenterScreen'
    $form.FormBorderStyle = 'FixedDialog'
    $form.MaximizeBox = $false
    $form.MinimizeBox = $false
    $form.ClientSize = New-Object System.Drawing.Size(380, 218)

    $sceneLabel = New-Object System.Windows.Forms.Label
    $sceneLabel.Text = 'Scene'
    $sceneLabel.Location = New-Object System.Drawing.Point(20, 24)
    $sceneLabel.Size = New-Object System.Drawing.Size(80, 24)
    $form.Controls.Add($sceneLabel)

    $sceneBox = New-Object System.Windows.Forms.ComboBox
    $sceneBox.DropDownStyle = [System.Windows.Forms.ComboBoxStyle]::DropDownList
    [void]$sceneBox.Items.Add('Room')
    [void]$sceneBox.Items.Add('Cornell')
    [void]$sceneBox.Items.Add('CornellLambert')
    [void]$sceneBox.Items.Add('Arcade')
    [void]$sceneBox.Items.Add('Bistro')
    [void]$sceneBox.Items.Add('Sponza')
    $sceneBox.Items.AddRange($ueScenes)
    [void]$sceneBox.Items.Add('SponzaLambert')
    [void]$sceneBox.Items.Add('EmeraldSquare')
    [void]$sceneBox.Items.Add('EmeraldSquareLambert')
    [void]$sceneBox.Items.Add('BreakfastRoom')
    [void]$sceneBox.Items.Add('WhiteRoom')
    [void]$sceneBox.Items.Add('WoodenStaircase')
    $sceneBox.SelectedItem = 'Bistro'
    $sceneBox.Location = New-Object System.Drawing.Point(110, 20)
    $sceneBox.Size = New-Object System.Drawing.Size(240, 28)
    $form.Controls.Add($sceneBox)

    $rendererLabel = New-Object System.Windows.Forms.Label
    $rendererLabel.Text = 'Renderer'
    $rendererLabel.Location = New-Object System.Drawing.Point(20, 66)
    $rendererLabel.Size = New-Object System.Drawing.Size(80, 24)
    $form.Controls.Add($rendererLabel)

    $rendererBox = New-Object System.Windows.Forms.ComboBox
    $rendererBox.DropDownStyle = [System.Windows.Forms.ComboBoxStyle]::DropDownList
    [void]$rendererBox.Items.Add('DDGI')
    [void]$rendererBox.Items.Add('DDGI-KajiyaRTDGI')
    [void]$rendererBox.Items.Add('LumenScreenProbe')
    [void]$rendererBox.Items.Add('WorldCache')
    [void]$rendererBox.Items.Add('SHaRC')
    [void]$rendererBox.Items.Add('Kajiya')
    [void]$rendererBox.Items.Add('Kajiya-RTDGI')
    [void]$rendererBox.Items.Add('SurfelGI')
    [void]$rendererBox.Items.Add('PathTracer')
    [void]$rendererBox.Items.Add('Probe')
    $defaultRenderer = 'DDGI'
    if ($PSBoundParameters.ContainsKey('Renderer')) { $defaultRenderer = $Renderer }
    $rendererBox.SelectedItem = $defaultRenderer
    $rendererBox.Location = New-Object System.Drawing.Point(110, 62)
    $rendererBox.Size = New-Object System.Drawing.Size(240, 28)
    $form.Controls.Add($rendererBox)

    $mirrorBox = New-Object System.Windows.Forms.CheckBox
    $mirrorBox.Text = 'Floor mirror'
    $mirrorBox.Location = New-Object System.Drawing.Point(110, 94)
    $mirrorBox.AutoSize = $true
    $mirrorBox.Checked = $FloorMirror.IsPresent
    $mirrorBox.Tag = $PSBoundParameters.ContainsKey('FloorMirror')
    $mirrorBox.Add_Click({ $mirrorBox.Tag = $true })
    $form.Controls.Add($mirrorBox)

    $note = New-Object System.Windows.Forms.Label
    $note.Text = 'Kajiya-RTDGI: Kajiya cache + temporal final gather.'
    $note.Location = New-Object System.Drawing.Point(20, 124)
    $note.Size = New-Object System.Drawing.Size(340, 36)
    $form.Controls.Add($note)
    # Pick the matched default on scene changes until the user chooses a renderer.
    $rendererBox.Tag = $PSBoundParameters.ContainsKey('Renderer')
    $rendererBox.Add_SelectionChangeCommitted({ $rendererBox.Tag = $true })
    $defaultNote = $note.Text
    $sceneBox.Add_SelectedIndexChanged({
        $matched = $sceneBox.SelectedItem -in $ueScenes
        if (!$mirrorBox.Tag) { $mirrorBox.Checked = $sceneBox.SelectedItem -eq 'SponzaUE' }
        if (!$rendererBox.Tag) {
            $rendererBox.SelectedItem = if ($matched) { 'WorldCache' } else { $defaultRenderer }
        }
        $note.Text = if ($sceneBox.SelectedItem -eq 'SponzaUELambert') {
            'Lambert surfaces, optional floor mirror. All renderers use 0 EV.'
        } elseif ($matched) {
            'UE lighting. Select PT_ZeroEV in Active Graph for equal exposure.'
        } else {
            $defaultNote
        }
    })

    $launchButton = New-Object System.Windows.Forms.Button
    $launchButton.Text = 'Launch'
    $launchButton.Location = New-Object System.Drawing.Point(190, 168)
    $launchButton.Size = New-Object System.Drawing.Size(75, 30)
    $launchButton.DialogResult = [System.Windows.Forms.DialogResult]::OK
    $form.Controls.Add($launchButton)
    $form.AcceptButton = $launchButton

    $cancelButton = New-Object System.Windows.Forms.Button
    $cancelButton.Text = 'Cancel'
    $cancelButton.Location = New-Object System.Drawing.Point(275, 168)
    $cancelButton.Size = New-Object System.Drawing.Size(75, 30)
    $cancelButton.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
    $form.Controls.Add($cancelButton)
    $form.CancelButton = $cancelButton

    if ($form.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 0 }
    $Scene = [string]$sceneBox.SelectedItem
    $Renderer = [string]$rendererBox.SelectedItem
    $FloorMirror = $mirrorBox.Checked
} elseif (!$PSBoundParameters.ContainsKey('FloorMirror')) {
    $FloorMirror = $Scene -eq 'SponzaUE'
}

$availableScenes = @('Room', 'Cornell', 'CornellLambert', 'Arcade', 'Bistro', 'Sponza', 'SponzaLambert', 'EmeraldSquare', 'EmeraldSquareLambert', 'BreakfastRoom', 'WhiteRoom', 'WoodenStaircase') + $ueScenes
if ($Scene -notin $availableScenes) {
    throw "Unknown scene '$Scene'. Available scenes: $($availableScenes -join ', ')."
}

$isUEScene = $Scene -in $ueScenes
if ($isUEScene -and $PSBoundParameters.ContainsKey('Scene') -and !$PSBoundParameters.ContainsKey('Renderer')) {
    $Renderer = 'WorldCache'
}
if ($isUEScene -or $Renderer -in @('DDGI', 'DDGI-KajiyaRTDGI', 'LumenScreenProbe', 'WorldCache', 'SHaRC', 'Kajiya', 'Kajiya-RTDGI', 'SurfelGI')) {
    if ($PSBoundParameters.ContainsKey('Device') -and $Device -ne 'd3d12') {
        throw "$Renderer requires D3D12 in this integration. Use -Device d3d12 or omit -Device."
    }
    $Device = 'd3d12'
}
$projectRoot = $PSScriptRoot.TrimEnd('\')
$aliasRoot = 'F:\'

# Packman and parts of the build require a path without non-ASCII characters.
# SUBST provides an alias; all project files remain in their original folder.
if (Test-Path -LiteralPath $aliasRoot) {
    # Query the Unicode path directly; SUBST's console output can lose Chinese characters.
    if (-not ('FalcorPreview.NativeMethods' -as [type])) {
        Add-Type -Namespace FalcorPreview -Name NativeMethods -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet = System.Runtime.InteropServices.CharSet.Unicode)]
public static extern uint QueryDosDevice(string name, System.Text.StringBuilder target, int capacity);
'@
    }
    $mapping = New-Object System.Text.StringBuilder 4096
    $queryResult = [FalcorPreview.NativeMethods]::QueryDosDevice('F:', $mapping, $mapping.Capacity)
    $expected = '\??\' + $projectRoot
    if ($projectRoot -ine 'F:' -and ($queryResult -eq 0 -or $mapping.ToString().TrimEnd('\') -ine $expected)) {
        throw 'F: is already in use by another location. Free F: before launching this build.'
    }
} else {
    & subst F: $projectRoot
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the F: project alias.' }
}

$bin = 'F:\build\windows-vs2022\bin\Release'
$width = '1280'
$height = '720'
if ($isUEScene) {
    $width = '1436'
    $height = '850'
}
# The same World Cache plugin serves every D3D12 preview. Prefer a newer
# side-by-side build when the main DLL is locked by a running Mogwai.
if ($Device -eq 'd3d12') {
    $preview = 'F:\build\SponzaUE\Release'
    $newer = $false
    $compatible = $true
    foreach ($file in 'Mogwai.exe', 'plugins\RTXGIDDGI.dll', 'plugins\ToneMapper.dll') {
        $alternate = Get-Item -LiteralPath "$preview\$file" -ErrorAction SilentlyContinue
        $regular = Get-Item -LiteralPath "$bin\$file" -ErrorAction SilentlyContinue
        if (!$alternate -or ($regular -and $alternate.LastWriteTimeUtc -lt $regular.LastWriteTimeUtc)) {
            $compatible = $false
            break
        }
        if (!$regular -or $alternate.LastWriteTimeUtc -gt $regular.LastWriteTimeUtc) { $newer = $true }
    }
    if ($compatible -and $newer) { $bin = $preview }
}
$executable = "$bin\Mogwai.exe"
if (-not (Test-Path -LiteralPath $executable)) {
    throw 'Mogwai.exe was not found. Build the Release configuration first.'
}
if ($Device -eq 'd3d12' -and -not (Test-Path -LiteralPath "$bin\plugins\Surfel.dll")) {
    throw 'Surfel.dll was not found. Reconfigure CMake and build the Release Surfel target before using GIPreview.'
}

$scenes = @{
    Room = 'F:\media\test_scenes\grey_and_white_room\grey_and_white_room.pyscene'
    Cornell = 'F:\scripts\scenes\CornellRTXGI.pyscene'
    CornellLambert = 'F:\scripts\scenes\CornellLambert.pyscene'
    Arcade = 'F:\media\Arcade\Arcade.pyscene'
    Bistro = 'F:\media\ORCA_Bistro\Bistro_v5_2\BistroExterior.pyscene'
    Sponza = 'F:\scripts\scenes\Sponza.pyscene'
    SponzaUE = 'F:\scripts\scenes\SponzaUE.pyscene'
    SponzaUELambert = 'F:\scripts\scenes\SponzaUELambert.pyscene'
    SponzaLambert = 'F:\scripts\scenes\SponzaLambert.pyscene'
    EmeraldSquare = 'F:\scripts\scenes\EmeraldSquare.pyscene'
    EmeraldSquareLambert = 'F:\scripts\scenes\EmeraldSquareLambert.pyscene'
    BreakfastRoom = 'F:\scripts\scenes\BreakfastRoom.pyscene'
    WhiteRoom = 'F:\scripts\scenes\WhiteRoom.pyscene'
    WoodenStaircase = 'F:\scripts\scenes\WoodenStaircase.pyscene'
}
# A locally staged ORCA download can be used without changing Packman's shared media folder.
$localBistro = 'F:\build\scene-import\ORCA_Bistro\Bistro_v5_2\BistroExterior.pyscene'
if (!(Test-Path -LiteralPath $scenes.Bistro) -and (Test-Path -LiteralPath $localBistro)) {
    $scenes.Bistro = $localBistro
}
$env:FALCOR_MEDIA_FOLDERS = 'F:\media'
$env:FALCOR_SCENE_FOLDER = 'F:\media'
$env:FALCOR_START_RENDERER = $Renderer
$env:FALCOR_START_SCENE = $Scene
$env:FALCOR_PREVIEW_SCENE = $scenes[$Scene]
# The original SponzaUE file already includes its mirror. All other
# scene files are mirror-free. The variant inverts this one choice.
$sceneFile = $scenes[$Scene]
if ($FloorMirror.IsPresent -ne ($Scene -eq 'SponzaUE')) {
    $sceneFile = 'F:\scripts\scenes\PreviewFloorMirror.pyscene'
}
$env:PROBE_GI_MODE = $Mode
$env:PROBE_GI_SAMPLES = [string]$Samples
$env:PROBE_GI_REVISION = $Revision
$env:PROBE_GI_CACHE = ''
$env:PROBE_GI_ENABLED = '1'
$graphScript = if ($Device -eq 'd3d12') {
    'GIPreview.py'
} else {
    switch ($Renderer) {
        'Probe' { 'TraditionalProbeGI.py' }
        default { 'PathTracer.py' }
    }
}
$launchArguments = @(
    '--device-type', $Device,
    '--script', ('F:\scripts\' + $graphScript),
    '--scene', $sceneFile,
    '--width', $width, '--height', $height,
    '--logfile', ('F:\build\windows-vs2022\preview-' + $Scene + '.log')
)

Start-Process -FilePath $executable -ArgumentList $launchArguments `
    -WorkingDirectory $bin -WindowStyle Normal
