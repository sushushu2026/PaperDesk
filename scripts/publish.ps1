param([Parameter(Mandatory)][string]$Version)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$output=Join-Path $root 'publish'
New-Item -ItemType Directory -Force $output | Out-Null
if((Get-Item -LiteralPath $output).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Linked publish directory'}
$names=@("PaperDesk-v$Version-Setup.exe","PaperDesk-v$Version-Portable.zip",'SHA256SUMS.txt')
foreach($name in $names){
    if(!(Test-Path -LiteralPath "$root\.work\build\out\$name" -PathType Leaf)){throw "Missing $name"}
}
foreach($name in $names){
    Move-Item -LiteralPath "$root\.work\build\out\$name" -Destination (Join-Path $output $name) -Force
}
Get-ChildItem -LiteralPath $output -File | Where-Object {$_.Name -notin $names -and $_.Name -match '^PaperDesk-v\d+\.\d+\.\d+-(Setup\.exe|Portable\.zip)$'} | ForEach-Object {Remove-Item -LiteralPath $_.FullName -Force}
