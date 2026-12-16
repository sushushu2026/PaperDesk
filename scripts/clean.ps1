[CmdletBinding()]
param([switch]$Published)
$ErrorActionPreference='Stop'
$root=[IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if(!(Test-Path -LiteralPath "$root\src\reader.py")){throw 'Not the PaperDesk root'}
function Remove-BuildTree([string]$Relative){
    if($Relative -notin @('.work\build','dist','bin','obj','src\bin','src\obj','src\__pycache__','tests\__pycache__','scripts\__pycache__','src\dist','src\publish')){throw 'Unknown build folder'}
    $path=Join-Path $root $Relative
    if(!(Test-Path -LiteralPath $path)){return}
    $real=(Resolve-Path -LiteralPath $path).Path
    if($real -ne [IO.Path]::GetFullPath($path) -or !$real.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)){throw "Unsafe path $real"}
    $check=$real
    while($check -ne $root){
        if((Get-Item -LiteralPath $check -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw "Linked folder $check"}
        $check=Split-Path -Parent $check
    }
    if(Get-ChildItem -LiteralPath $real -Recurse -Force -Attributes ReparsePoint | Select-Object -First 1){throw "Link inside $real"}
    Remove-Item -LiteralPath $real -Force -Recurse
}
foreach($dir in @('.work\build','dist','bin','obj','src\bin','src\obj','src\__pycache__','tests\__pycache__','scripts\__pycache__','src\dist','src\publish')){Remove-BuildTree $dir}
if($Published -and (Test-Path -LiteralPath "$root\publish")){
    if((Get-Item -LiteralPath "$root\publish" -Force).Attributes -band [IO.FileAttributes]::ReparsePoint){throw 'Linked publish folder'}
    Get-ChildItem -LiteralPath "$root\publish" -File | Where-Object {$_.Name -match '^(PaperDesk-v\d+\.\d+\.\d+-(Setup\.exe|Portable\.zip)|SHA256SUMS\.txt)$'} | ForEach-Object {Remove-Item -LiteralPath $_.FullName -Force}
}
