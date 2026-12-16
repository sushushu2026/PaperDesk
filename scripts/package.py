"""Build metadata, verify the pinned runtime, and create portable archives."""
import hashlib, json, os, re, shutil, sys, zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
STAGE=ROOT/'.work'/'build'
APP=STAGE/'app'
def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def prepare(version,repo,archive):
    if not re.fullmatch(r'\d+\.\d+\.\d+',version) or max(map(int,version.split('.')))>65535:
        raise ValueError('Invalid version')
    if repo and not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+',repo):raise ValueError('Invalid repository')
    if sha(Path(archive))!=(ROOT/'scripts/runtime.sha256').read_text().strip():raise ValueError('Runtime checksum mismatch')
    with zipfile.ZipFile(archive) as z:z.extractall(STAGE)
    shutil.copytree(ROOT/'src', STAGE/'src',ignore=shutil.ignore_patterns('__pycache__','*.pyc','bin','obj'))
    (STAGE/'src/build_info.py').write_text(f'VERSION={version!r}\nREPOSITORY={repo!r}\n','utf8')
    (STAGE/'version.cs').write_text(f'[assembly:System.Reflection.AssemblyVersion("{version}.0")]\n[assembly:System.Reflection.AssemblyFileVersion("{version}.0")]\n','utf8')
    parts=tuple(map(int,version.split('.')))+(0,)
    (STAGE/'version.txt').write_text(f"""VSVersionInfo(ffi=FixedFileInfo(filevers={parts},prodvers={parts},mask=63,flags=0,OS=262148,fileType=1,subtype=0,date=(0,0)),kids=[
        StringFileInfo([StringTable('040904B0',[StringStruct('ProductName','PaperDesk'),StringStruct('FileVersion','{version}'),StringStruct('ProductVersion','{version}'),StringStruct('OriginalFilename','PaperDesk.exe')])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])""",'utf8')

def bundle(version):
    output=STAGE/'out'
    output.mkdir(exist_ok=True)
    for f in ('PaperDesk.exe','_internal'):
        (STAGE/'dist'/'PaperDesk'/f).rename(APP/f)
    for f in ('formula_worker.py','math_worker.py','math_svg.cjs','PaperDesk.ico','text_ocr.ps1','apply-update.ps1'):
        shutil.copy2(ROOT/'src'/f,APP/f)
    for f in ('LICENSE','THIRD_PARTY.md'):shutil.copy2(ROOT/f,APP/f)
    notices=APP/'_internal'/'paperdesk-licenses'
    notices.mkdir(exist_ok=True)
    for f in ('THIRD_PARTY_NOTICES.txt','DEPENDENCIES.tsv','SOURCE_CODE.md'):shutil.copy2(ROOT/f,notices/f)
    (APP/'release.json').write_text(json.dumps({'version':version}),'utf8')
    for name in ('translate.exe','node-runtime/node.exe','ocr-runtime/python.exe','model/inference.pdiparams','dictionary.sqlite3','node_modules/mathjax-full/package.json','_internal/_tk_data/tk.tcl'):
        if not (APP/name).is_file():raise FileNotFoundError(name)
    dest=output/f'PaperDesk-v{version}-Portable.zip'
    with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
        z.writestr('PaperDesk/portable.mode','1\n')
        for f in APP.rglob('*'):
            if f.is_file() and '__pycache__' not in f.parts:
                z.write(f,Path('PaperDesk')/f.relative_to(APP))
    with zipfile.ZipFile(dest) as z:
        if z.testzip():raise ValueError('Portable CRC failed')

def finish(version):
    dest=STAGE/'out'
    files=[dest/f'PaperDesk-v{version}-{suffix}' for suffix in ('Setup.exe','Portable.zip')]
    (dest/'SHA256SUMS.txt').write_text(''.join(f'{sha(p)}  {p.name}\n' for p in files),'ascii')
if __name__=='__main__':
    {'prepare':prepare,'bundle':bundle,'finish':finish}[sys.argv[1]](*sys.argv[2:])
