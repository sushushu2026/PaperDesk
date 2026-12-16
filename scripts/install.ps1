param([Parameter(Mandatory)][string]$Version,[string]$InstallDir,[switch]$WorkspaceOnly)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$name="PaperDesk-v$Version-Setup.exe"
$setup=Join-Path "$root\publish" $name
$line=Get-Content -LiteralPath "$root\publish\SHA256SUMS.txt" | Where-Object {$_.EndsWith("  $name")}
if(!$line -or (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash -ne $line.Substring(0,64)){throw 'Invalid Setup hash'}
$arguments=@('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/LOG="{0}\.local\install.log"' -f $root))
if($WorkspaceOnly){
    if($InstallDir -ne "$root\.local\installed"){throw 'Workspace install requires .local\installed'}
    $arguments+='/WORKSPACEONLY=1'
}
if($InstallDir){
    if(![IO.Path]::IsPathRooted($InstallDir) -or $InstallDir.Contains('"')){throw 'Use an absolute install directory'}
    $arguments+=('/DIR="{0}"' -f $InstallDir)
}
$proc=Start-Process -FilePath $setup -ArgumentList $arguments -PassThru -Wait -WindowStyle Hidden
if($proc.ExitCode -ne 0){throw "Setup failed ($($proc.ExitCode)). See .local\install.log"}
if($InstallDir -and (Get-Item -LiteralPath "$InstallDir\PaperDesk.exe").VersionInfo.ProductVersion -ne $Version){throw 'Install version mismatch'}
Write-Host "Installed PaperDesk $Version"
# Keep existing local launchers in sync when switching installation targets.
if(!$InstallDir){
    $entry=Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\PaperDesk.Reader.9F25DB1F_is1' -ErrorAction SilentlyContinue
    $InstallDir=$entry.InstallLocation
}
if($InstallDir -and (Test-Path -LiteralPath "$InstallDir\PaperDesk.exe")){
    foreach($name in 'PaperDesk.lnk','墨页.lnk'){
        if(!(Test-Path -LiteralPath "$root\$name")){continue}
        $link=(New-Object -ComObject WScript.Shell).CreateShortcut("$root\$name")
        if((Split-Path -Leaf $link.TargetPath) -ne 'PaperDesk.exe'){continue}
        $link.TargetPath=Join-Path $InstallDir 'PaperDesk.exe'
        $link.IconLocation=$link.TargetPath+',0'
        $link.WorkingDirectory=$InstallDir
        $link.Description="PaperDesk $Version"
        $link.Save()
    }
}
