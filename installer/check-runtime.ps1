# Read-only check: 0 ready, 1 missing/outdated, 2 unsupported or invalid manifest.
param([string]$RequirementsPath = (Join-Path $PSScriptRoot 'RUNTIME-REQUIREMENTS.json'))
$ErrorActionPreference = 'Stop'
try {
    $build = [int](Get-ItemPropertyValue -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -Name CurrentBuildNumber)
    if (-not [Environment]::Is64BitProcess -or $build -lt 10240) { throw 'Windows 10/11 x64 required; use 64-bit PowerShell.' }
    $req = Get-Content -LiteralPath $RequirementsPath -Raw | ConvertFrom-Json
    $names = @('msvcp140.dll','msvcp140_1.dll','msvcp140_2.dll','vcruntime140.dll','vcruntime140_1.dll')
    $props = @($req.required_files.PSObject.Properties)
    if ($props.Count -ne $names.Count) { throw 'Invalid runtime requirements.' }
    foreach ($name in $names) {
        $min = [version]($req.required_files.$name)
        if ($min.Major -ne 14 -or $min.Build -lt 0 -or $min.Revision -lt 0) { throw 'Invalid runtime version.' }
    }
} catch { Write-Output "Cannot validate runtime requirements: $_"; exit 2 }
try {
    foreach ($name in $names) {
        $min = [version]($req.required_files.$name)
        $file = Get-Item -LiteralPath (Join-Path ([Environment]::SystemDirectory) $name)
        $v = $file.VersionInfo
        $actual = [version]::new($v.FileMajorPart,$v.FileMinorPart,$v.FileBuildPart,$v.FilePrivatePart)
        if ($actual -lt $min) { throw "$name $actual < $min" }
    }
    Write-Output 'Microsoft Visual C++ x64 runtime ready.'
    exit 0
} catch { Write-Output "Microsoft Visual C++ x64 runtime missing or outdated: $_"; exit 1 }
