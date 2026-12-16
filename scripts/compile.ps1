param([Parameter(Mandatory)][string]$Version,[Parameter(Mandatory)][string]$ISCC)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$stage=Join-Path $root '.work\build'
$py="$stage\app\ocr-runtime\python.exe"
$env:PYTHONPATH="$stage\toolchain;$stage\src"
$env:TCL_LIBRARY="$stage\_tcl_data"
$env:TK_LIBRARY="$stage\_tk_data"
$env:PYINSTALLER_CONFIG_DIR="$stage\pyinstaller-cache"
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:TEMP=$stage
$env:TMP=$stage
$csc="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
$files=@((Get-ChildItem -LiteralPath "$stage\src" -Filter '*.cs' -File).FullName)+@("$stage\version.cs")
& $csc /nologo /codepage:65001 /target:exe "/out:$stage\app\translate.exe" /r:System.Xml.Linq.dll /r:System.Web.Extensions.dll /r:System.Security.dll $files
if($LASTEXITCODE){throw 'Translation bridge compilation failed'}
& $py -B "$root\tests\test_updates.py"
if($LASTEXITCODE){throw 'Update regression tests failed'}
& $py -B "$root\tests\regression.py"
if($LASTEXITCODE){throw 'UI regression tests failed'}
& $py -B -m PyInstaller --noconfirm --windowed --name PaperDesk --icon "$stage\src\PaperDesk.ico" --version-file "$stage\version.txt" --distpath "$stage\dist" --workpath "$stage\work" --specpath "$stage" --exclude-module paddleocr --exclude-module paddlex --exclude-module paddle --collect-all pymupdf "$stage\src\reader.py"
if($LASTEXITCODE){throw 'PyInstaller failed'}
& $py -B "$PSScriptRoot\package.py" bundle $Version
if($LASTEXITCODE){throw 'Portable packaging failed'}
& $ISCC /Q "/DAppVersion=$Version" "/DAppDir=$stage\app" "/DOutDir=$stage\out" "$root\installer\PaperDesk.iss"
if($LASTEXITCODE){throw 'Inno Setup failed'}
& $py -B "$PSScriptRoot\package.py" finish $Version
if($LASTEXITCODE){throw 'Checksum generation failed'}
