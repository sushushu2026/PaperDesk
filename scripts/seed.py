"""Capture an audited, versioned Windows dependency bundle, never a user profile."""
import hashlib, sys, zipfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sdk=Path(sys.argv[1]).resolve()
tools=Path(sys.argv[2]).resolve()
out=root/'.local'/'PaperDesk-runtime-v1.zip'
out.parent.mkdir(exist_ok=True)
parts=[(sdk/name,'app/'+name) for name in ('ocr-runtime','node-runtime','deps','math-deps','node_modules','model','dictionary.sqlite3','ECDICT-LICENSE.txt')]
parts += [(tools,'toolchain')]+[(sdk/'_internal'/name,name) for name in ('_tcl_data','_tk_data')]
with zipfile.ZipFile(out,'x',zipfile.ZIP_DEFLATED,compresslevel=1) as z:
    for base,prefix in parts:
        if not base.exists():raise FileNotFoundError(base)
        if base.is_file():z.write(base,prefix);continue
        for p in sorted(base.rglob('*')):
            if '__pycache__' in p.parts or p.suffix.lower() in {'.pyc','.log'}:continue
            if p.is_file():
                if p.name.lower() in {'preferences.xml','translation-usage.xml','library.sqlite3','paperdesk-ui.sqlite3','.env'} or p.is_symlink():raise ValueError(p)
                z.write(p,Path(prefix)/p.relative_to(base))
with zipfile.ZipFile(out) as z:
    assert not z.testzip()
    print(len(z.namelist()),out.stat().st_size)
with out.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
(root/'scripts'/'runtime.sha256').write_text(digest+'\n',encoding='ascii')
print(digest)
