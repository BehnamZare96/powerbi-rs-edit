[CmdletBinding()]
param(
    [ValidateSet('Install', 'Uninstall')][string]$Action = 'Install',
    [string]$SkillRoot
)

$ErrorActionPreference = 'Stop'
$name = 'powerbi-rs-edit'
$source = Join-Path $PSScriptRoot $name
if (!$SkillRoot) {
    $codexDirectory = $env:CODEX_HOME
    if (!$codexDirectory) { $codexDirectory = Join-Path ([Environment]::GetFolderPath('UserProfile')) '.codex' }
    $SkillRoot = Join-Path $codexDirectory 'skills'
}
$root = [IO.Path]::GetFullPath($SkillRoot)
$target = Join-Path $root $name
$marker = '.powerbi-rs-toolkit'
if ($target -eq [IO.Path]::GetFullPath($source)) { throw 'The installation target is the source package.' }
if ((Test-Path -LiteralPath $root) -and
    (Get-Item -LiteralPath $root -Force).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) {
    throw 'Specify the real skill root directory, without a junction or symlink.'
}

function Assert-Managed([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if (!$item.PSIsContainer -or $item.Attributes.HasFlag([IO.FileAttributes]::ReparsePoint) -or
        !(Test-Path -LiteralPath (Join-Path $Path $marker) -PathType Leaf) -or
        (Get-Content -Raw -LiteralPath (Join-Path $Path $marker)) -ne $name) {
        throw "Path is not a managed toolkit installation: $Path"
    }
    if ((Get-Item -LiteralPath $Path -Force).Parent.FullName.TrimEnd('\') -ne $root.TrimEnd('\')) {
        throw "Managed path is outside the skill root: $Path"
    }
}

if ($Action -eq 'Uninstall') {
    if (Test-Path -LiteralPath $target) {
        Assert-Managed $target
        Remove-Item -LiteralPath $target -Recurse -Force
    }
    "Uninstalled: $target"
    exit
}

if (Test-Path -LiteralPath $target) { Assert-Managed $target }
[void][IO.Directory]::CreateDirectory($root)
$suffix = [Guid]::NewGuid().ToString('N')
$stage = Join-Path $root ".$name-install-$suffix"
$backup = Join-Path $root ".$name-backup-$suffix"
[void][IO.Directory]::CreateDirectory($stage)
[IO.File]::WriteAllText((Join-Path $stage $marker), $name)
try {
    foreach ($file in 'SKILL.md','references/workflow.md','scripts/rs.py','scripts/desktop.ps1','scripts/ui.mjs') {
        $destination = Join-Path $stage $file
        [void][IO.Directory]::CreateDirectory((Split-Path $destination))
        Copy-Item -LiteralPath (Join-Path $source $file) -Destination $destination
    }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'config.example.json') -Destination $stage
    if (Test-Path -LiteralPath $target) { Move-Item -LiteralPath $target -Destination $backup }
    try { Move-Item -LiteralPath $stage -Destination $target }
    catch {
        if (Test-Path -LiteralPath $backup) { Move-Item -LiteralPath $backup -Destination $target }
        throw
    }
    if (Test-Path -LiteralPath $backup) {
        Assert-Managed $backup
        Remove-Item -LiteralPath $backup -Recurse -Force
    }
} finally {
    if (Test-Path -LiteralPath $stage) {
        Assert-Managed $stage
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}
"Installed: $target"
