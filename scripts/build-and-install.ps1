#requires -Version 7.3
[CmdletBinding()]
param([string]$Version,[string]$Repository=$env:GITHUB_REPOSITORY,
      [string]$ISCC=$env:ISCC_PATH,[string]$InstallDir,[switch]$PackageOnly,[switch]$WorkspaceOnly)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
if($WorkspaceOnly){$InstallDir=Join-Path $root '.local\installed'}
if(!$Version){$Version=(Get-Content -LiteralPath "$root\VERSION" -Raw).Trim()}
if($Version -notmatch '^\d+\.\d+\.\d+$'){throw 'Use X.Y.Z'}
if(!$Repository -and (Get-Command git -ErrorAction SilentlyContinue)){
    $remote=git -C $root remote get-url origin 2>$null
    if($remote -match '^(?:https://github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?/?$'){$Repository=$Matches[1]}
}
if(!$ISCC){
    $ISCC=@((Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source,"C:\Program Files (x86)\Inno Setup 6\ISCC.exe","$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe","$root\.local\Inno6\ISCC.exe") | Where-Object {$_ -and (Test-Path -LiteralPath $_ -PathType Leaf)} | Select-Object -First 1
}
if(!$ISCC -or !(Test-Path -LiteralPath $ISCC)){throw 'Install Inno Setup 6 or set ISCC_PATH'}
if(!(Test-Path -LiteralPath "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe")){throw 'Missing .NET Framework csc'}
$local=Join-Path $root '.local'
New-Item -ItemType Directory -Force $local | Out-Null
$bundle=Join-Path $local 'PaperDesk-runtime-v1.zip'
if(!(Test-Path -LiteralPath $bundle)){
    if(!$Repository -or $Repository -notmatch '^[\w.-]+/[\w.-]+$'){throw 'Missing .local/PaperDesk-runtime-v1.zip and repository'}
    Invoke-WebRequest "https://github.com/$Repository/releases/download/runtime-v1/PaperDesk-runtime-v1.zip" -OutFile "$bundle.part"
    if((Get-FileHash -LiteralPath "$bundle.part").Hash -ne (Get-Content "$PSScriptRoot\runtime.sha256" -Raw).Trim()){throw 'Runtime checksum failed'}
    Move-Item -LiteralPath "$bundle.part" -Destination $bundle
}
if(!$PackageOnly){
    $known=@("$env:LOCALAPPDATA\Programs\PaperDesk\PaperDesk.exe","$root\.local\installed\PaperDesk.exe")
    if($InstallDir){$known+=(Join-Path $InstallDir 'PaperDesk.exe')}
    $reg=Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PaperDesk.Reader.9F25DB1F_is1' -ErrorAction SilentlyContinue
    if($reg.InstallLocation){$known+=(Join-Path $reg.InstallLocation 'PaperDesk.exe')}
    foreach($app in (Get-Process -Name PaperDesk -ErrorAction SilentlyContinue)){
        if(!$app.Path -or !$app.MainWindowHandle){continue}
        if($app.Path -in $known -or $app.Path.StartsWith("$root\versions\",[StringComparison]::OrdinalIgnoreCase)){
            if(!$app.CloseMainWindow() -or !$app.WaitForExit(60000)){throw 'Finish unsaved edits in PaperDesk before retrying'}
        }
    }
}
& "$PSScriptRoot\clean.ps1"
$stage=Join-Path $root '.work\build'
New-Item -ItemType Directory -Force $stage | Out-Null
try {
    python -B "$PSScriptRoot\package.py" prepare $Version ([string]$Repository) $bundle
    if($LASTEXITCODE){throw 'Runtime preparation failed'}
    pwsh -NoProfile -File "$PSScriptRoot\compile.ps1" -Version $Version -ISCC $ISCC
    if($LASTEXITCODE){throw 'Build failed'}
    & "$PSScriptRoot\publish.ps1" -Version $Version
    if(!$PackageOnly){& "$PSScriptRoot\install.ps1" -Version $Version -InstallDir $InstallDir -WorkspaceOnly:$WorkspaceOnly}
} finally {
    & "$PSScriptRoot\clean.ps1"
}
