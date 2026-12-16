param([Parameter(Mandatory)][int]$ParentId,[Parameter(Mandatory)][string]$AppDir,
 [Parameter(Mandatory)][string]$Asset,[Parameter(Mandatory)][string]$Digest,
 [Parameter(Mandatory)][string]$Version)
$ErrorActionPreference='Stop'
$job=[IO.Path]::GetFullPath($PSScriptRoot)
$AppDir=(Resolve-Path -LiteralPath $AppDir).Path
$exe=Join-Path $AppDir 'PaperDesk.exe'
$portable=Test-Path -LiteralPath (Join-Path $AppDir 'portable.mode')
$suffix=if($portable){'Portable.zip'}else{'Setup.exe'}
if((Split-Path $job -Leaf) -notmatch '^job-[0-9a-f]{32}$' -or (Get-Content -LiteralPath "$job\owner" -Raw) -ne 'PaperDesk'){throw 'Unowned job'}
if($Version -notmatch '^\d+\.\d+\.\d+$' -or $Asset -cne "PaperDesk-v$Version-$suffix"){throw 'Unexpected update package'}
$pkg=Join-Path $job $Asset
$stage=Join-Path $job 'unpack'
$backup=Join-Path $job 'rollback'
$installed=@()
$replaced=@()
function Start-Reader {
    $env:PAPERDESK_READY_JOB=Split-Path $job -Leaf
    $app=Start-Process -FilePath $exe -WorkingDirectory $AppDir -PassThru
    for($i=0;$i -lt 120;$i++){
        Start-Sleep -Milliseconds 500
        if((Test-Path -LiteralPath "$job\ready") -and (Get-Content -LiteralPath "$job\ready" -Raw) -eq $Version){return}
        if($app.HasExited){throw 'New version exited before startup'}
    }
    throw 'No startup confirmation'
}
function Remove-JobFolder([string]$Path) {
    $resolved=(Resolve-Path -LiteralPath $Path).Path
    if($resolved -notin @("$job\unpack","$job\rollback") -or ((Get-Item -LiteralPath $resolved).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Unsafe cleanup target'}
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
try {
    $parent=Get-Process -Id $ParentId -ErrorAction SilentlyContinue
    if($parent -and !$parent.WaitForExit(90000)){throw 'Reader is still running'}
    if((Get-FileHash -LiteralPath $pkg -Algorithm SHA256).Hash -ne $Digest){throw 'SHA256 mismatch'}
    if(Get-Process -Name PaperDesk -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $exe}){throw 'Another reader is open'}
    if($portable){
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($pkg,$stage)
        $source=Join-Path $stage 'PaperDesk'
        $allowed=@('PaperDesk.exe','_internal','deps','math-deps','model','node_modules','node-runtime','ocr-runtime',
          'dictionary.sqlite3','ECDICT-LICENSE.txt','formula_worker.py','math_svg.cjs','math_worker.py','PaperDesk.ico',
          'text_ocr.ps1','translate.exe','apply-update.ps1','LICENSE','THIRD_PARTY.md','release.json','portable.mode')
        $files=Get-ChildItem -LiteralPath $source -Force
        if(!(Test-Path -LiteralPath "$source\PaperDesk.exe") -or !(Test-Path -LiteralPath "$source\portable.mode") -or
           (Get-Content -LiteralPath "$source\release.json" -Raw | ConvertFrom-Json).version -ne $Version){throw 'Invalid portable package'}
        foreach($item in $files){
            if($item.Name -notin $allowed){throw 'Unexpected portable entry'}
            $old=Join-Path $AppDir $item.Name
            if((Test-Path -LiteralPath $old) -and ((Get-Item -LiteralPath $old).Attributes -band [IO.FileAttributes]::ReparsePoint)){throw 'Refusing linked components'}
        }
        New-Item -ItemType Directory -Path $backup | Out-Null
        foreach($item in $files){
            $old=Join-Path $AppDir $item.Name
            if(Test-Path -LiteralPath $old){Move-Item -LiteralPath $old -Destination $backup;$replaced+=$item.Name}
            Move-Item -LiteralPath $item.FullName -Destination $AppDir
            $installed+=$item.Name
        }
    } else {
        $setup=Start-Process -FilePath $pkg -WindowStyle Hidden -Wait -PassThru -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',('/DIR="{0}"' -f $AppDir),('/LOG="{0}\update.log"' -f $job))
        if($setup.ExitCode -ne 0){throw "Setup failed: $($setup.ExitCode)"}
    }
    Start-Reader
    Set-Content -LiteralPath "$job\success" -Value $Version
} catch {
    Add-Content -LiteralPath "$job\update.log" -Value $_.Exception.Message
    if(!(Get-Process -Name PaperDesk -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $exe})){
        if($portable -and (Test-Path -LiteralPath $backup)){
            foreach($name in $installed){Move-Item -LiteralPath (Join-Path $AppDir $name) -Destination "$stage\PaperDesk"}
            foreach($name in $replaced){Move-Item -LiteralPath (Join-Path $backup $name) -Destination $AppDir}
            Remove-JobFolder $backup
        }
        if(Test-Path -LiteralPath $exe){Start-Process -FilePath $exe -WorkingDirectory $AppDir}
    }
    exit 1
} finally {
    if((Test-Path -LiteralPath $stage) -and !(Test-Path -LiteralPath $backup)){Remove-JobFolder $stage}
}
if($portable){Remove-JobFolder $backup;Remove-JobFolder $stage}
Remove-Item -LiteralPath $pkg -Force
Remove-Item -LiteralPath $PSCommandPath -Force

