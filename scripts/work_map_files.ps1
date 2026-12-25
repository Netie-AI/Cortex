<#
Lists the files in folders that YOU name, for the Netie work map.

It writes four things for each file: path, size, last changed, extension.
It never opens a file. It sends nothing anywhere. The list is saved on this
computer, so you can read it (and delete lines from it) before you import it.

  powershell -ExecutionPolicy Bypass -File work_map_files.ps1 -Folders "C:\Work\Reports","C:\Work\Stock"
#>
param(
    [Parameter(Mandatory = $true)][string[]]$Folders,
    [string]$Out = (Join-Path ([Environment]::GetFolderPath("MyDocuments")) "work-map-files.json")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# "powershell -File" hands over "a","b" as one text, so split it here.
$Folders = @($Folders | ForEach-Object { $_ -split "," } | ForEach-Object { $_.Trim(' "''') } | Where-Object { $_ })

$rows = New-Object System.Collections.ArrayList
$roots = @()
foreach ($folder in $Folders) {
    if (-not (Test-Path -LiteralPath $folder -PathType Container)) {
        Write-Warning "Skipped, not a folder: $folder"
        continue
    }
    $root = (Resolve-Path -LiteralPath $folder).ProviderPath.TrimEnd("\")
    if ($root -match "^[A-Za-z]:$" -or $root -eq $env:USERPROFILE) {
        Write-Warning "Skipped, too wide. Please name a work folder inside it: $folder"
        continue
    }
    $roots += $root
    # Hidden and system files are left out because -Force is not used.
    Get-ChildItem -LiteralPath $root -File -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
        [void]$rows.Add([ordered]@{
            path     = $_.FullName
            size     = $_.Length
            modified = $_.LastWriteTimeUtc.ToString("yyyy-MM-ddTHH:mm:ssZ", [Globalization.CultureInfo]::InvariantCulture)
            ext      = $_.Extension
        })
    }
}

$list = [ordered]@{ made_by = "work_map_files.ps1"; folders = @($roots); files = @($rows) }
$json = $list | ConvertTo-Json -Depth 4 -Compress
[IO.File]::WriteAllText($Out, $json, (New-Object Text.UTF8Encoding($false)))

Write-Host "$($rows.Count) files listed. Nothing was opened or sent."
Write-Host "Please look at the list before you import it: $Out"
