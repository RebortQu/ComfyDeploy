[CmdletBinding()]
param(
    [switch]$Replace
)

$ErrorActionPreference = 'Stop'
# Robocopy uses codes 0 through 7 for successful copies.
$PSNativeCommandUseErrorActionPreference = $false

$projectRoot = (Get-Item -LiteralPath $PSScriptRoot).FullName
$source = Join-Path $projectRoot 'cloud-deploy'
$release = Join-Path $projectRoot 'cloud-deploy-release'

if (-not (Test-Path -LiteralPath $source -PathType Container)) {
    throw "Source directory not found: $source"
}

$existing = Get-Item -LiteralPath $release -Force -ErrorAction SilentlyContinue
if ($existing) {
    if (-not $Replace) {
        throw "Release directory already exists: $release. Use -Replace to regenerate it."
    }
    if (-not $existing.PSIsContainer -or $existing.Parent.FullName -ne $projectRoot -or
        ($existing.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a regular release directory under the project root: $release"
    }
}

$work = Join-Path $projectRoot ('.cloud-deploy-release-' + [guid]::NewGuid().ToString('N'))
$staged = Join-Path $work 'new'
$previous = Join-Path $work 'previous'
$keepWork = $false
[void][System.IO.Directory]::CreateDirectory($work)

try {
    $gitMetadataFiles = '.git', '.gitattributes', '.gitignore', '.gitmodules'
    & robocopy.exe $source $staged /E /XD '.git' /XF @gitMetadataFiles /XJ /SL /R:1 /W:1 /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) {
        throw "Could not copy $source (Robocopy exit code $LASTEXITCODE)."
    }

    if ($existing) {
        [System.IO.Directory]::Move($release, $previous)
    }
    try {
        [System.IO.Directory]::Move($staged, $release)
    } catch {
        if ($existing) {
            try {
                [System.IO.Directory]::Move($previous, $release)
            } catch {
                $keepWork = $true
                throw "Could not restore the previous release. It is available at $previous. $($_.Exception.Message)"
            }
        }
        throw
    }
} finally {
    if (-not $keepWork) {
        $workDirectory = Get-Item -LiteralPath $work -Force
        if (-not $workDirectory.PSIsContainer -or $workDirectory.Parent.FullName -ne $projectRoot -or
            ($workDirectory.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
            throw "Could not safely clean the staging directory: $work"
        }
        [System.IO.Directory]::Delete($workDirectory.FullName, $true)
    }
}

Write-Output "Release ready: $release"
