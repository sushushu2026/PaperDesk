"""Use the repository embedded at build time. Never trust download URLs from JSON."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from urllib.request import Request, urlopen
from tkinter import messagebox
from build_info import VERSION, REPOSITORY

JOB=re.compile(r'job-[0-9a-f]{32}')
NAME=re.compile(r'PaperDesk-v\d+\.\d+\.\d+-(?:Portable\.zip|Setup\.exe)')
def data_home(package):
    if (package/'portable.mode').is_file():
        home=package/'Data'
        scratch=home/'Temp'
        scratch.mkdir(parents=True,exist_ok=True)
        os.environ.update(TEMP=str(scratch),TMP=str(scratch),PYTHONDONTWRITEBYTECODE='1')
        import tempfile
        tempfile.tempdir=str(scratch)
        return home
    return Path(os.environ.get('LOCALAPPDATA',os.path.expanduser('~')))/'MoyeReader'

def read_url(url,limit):
    with urlopen(Request(url,headers={'User-Agent':'PaperDesk/'+VERSION}),timeout=18) as r:
        value=r.read(limit+1)
    if len(value)>limit:raise ValueError('响应过大')
    return value.decode('utf8')

def latest(repo,portable):
    if not re.fullmatch(r'[A-Za-z0-9-]+/[\w.-]+',repo):raise ValueError('仓库名无效')
    doc=json.loads(read_url('https://api.github.com/repos/'+repo+'/releases/latest',2_000_000))
    tag=doc['tag_name']
    if not re.fullmatch(r'v\d+\.\d+\.\d+',tag) or doc.get('draft') or doc.get('prerelease'):return
    if tuple(map(int,tag[1:].split('.')))<=tuple(map(int,VERSION.split('.'))):return
    asset='PaperDesk-'+tag+('-Portable.zip' if portable else '-Setup.exe')
    sizes={v['name']:v['size'] for v in doc['assets']}
    if not 0<sizes[asset]<=2**31:raise ValueError('更新包大小异常')
    base='https://github.com/'+repo+'/releases/download/'+tag+'/'
    lines=read_url(base+'SHA256SUMS.txt',8192).splitlines()
    matches=[m[1] for l in lines if (m:=re.fullmatch(r'([0-9a-fA-F]{64})  '+re.escape(asset),l))]
    if len(matches)!=1:raise ValueError('缺失或重复的 SHA-256 校验项')
    return base+asset,asset,sizes[asset],matches[0].lower(),tag[1:]

def download(info,root):
    url,asset,size,digest,version=info
    job=root/('job-'+uuid.uuid4().hex)
    job.mkdir(parents=True)
    (job/'owner').write_text('PaperDesk','ascii')
    tmp=job/'download.part'
    try:
        sha=hashlib.sha256()
        with urlopen(Request(url,headers={'User-Agent':'PaperDesk/'+VERSION}),timeout=60) as response,tmp.open('xb') as out:
            while chunk:=response.read(1024*1024):
                if out.tell()+len(chunk)>size:raise ValueError('下载大小超出预期')
                sha.update(chunk)
                out.write(chunk)
        if tmp.stat().st_size!=size or sha.hexdigest()!=digest:raise ValueError('更新包校验失败')
        tmp.rename(job/asset)
        return job,asset,digest,version
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

def cleanup(root):
    if not root.is_dir() or root.is_symlink() or root.is_junction():return
    for job in root.iterdir():
        try:
            if not JOB.fullmatch(job.name) or not job.is_dir() or job.is_symlink() or job.is_junction():continue
            if (job/'owner').read_text('ascii')!='PaperDesk':continue
            age=time.time()-job.stat().st_mtime
            if (job/'rollback').exists():continue
            if not (job/'success').exists() and age<86400:continue
            for f in job.iterdir():
                if not f.is_file() or f.is_symlink():continue
                if NAME.fullmatch(f.name) or f.name in ('apply.ps1','download.part','success','ready','helper.pid'):
                    f.unlink(missing_ok=True)
                elif f.name=='update.log' and time.time()-f.stat().st_mtime>7*86400:
                    f.unlink()
            if {f.name for f in job.iterdir()}=={'owner'}:
                (job/'owner').unlink()
                job.rmdir()
        except (OSError,UnicodeError):continue

class Updating:
    checking=False
    pending_update=None
    def update_startup(self):
        self.update_root=self.home/'Updates'
        self.portable=(self.package/'portable.mode').is_file()
        marker=os.environ.pop('PAPERDESK_READY_JOB','')
        if JOB.fullmatch(marker):
            job=self.update_root/marker
            if (job/'owner').is_file():
                (job/'ready').write_text(VERSION,'ascii')
        self.after(3500,lambda:threading.Thread(target=cleanup,args=(self.update_root,),daemon=True).start())
        if REPOSITORY and getattr(sys,'frozen',False):self.after(6500,self.check_update)

    def check_update(self,manual=False):
        if not REPOSITORY:
            if manual:messagebox.showinfo('检查更新','本地构建未绑定发布仓库。通过 GitHub Actions 发布后自动启用更新。',parent=self)
            return
        if self.pending_update:
            self.apply_update()
            return
        if self.checking:
            if manual:self.status.config(text='正在检查或下载更新…')
            return
        self.checking=True
        def worker():
            update=None
            error=''
            try:
                info=latest(REPOSITORY,self.portable)
                if info:
                    self.background_updates.put((self.update_text,('正在下载并校验更新…',)))
                    update=download(info,self.update_root)
            except Exception as exc:error=str(exc)
            self.background_updates.put((self.update_result,(manual,update,error)))
        threading.Thread(target=worker,daemon=True).start()

    def update_text(self,text):
        self.status.config(text=text)

    def update_result(self,manual,update,error):
        self.checking=False
        if error or not update:
            if manual or error:self.status.config(text=('检查更新失败 · '+error[:130]) if error else '当前已是最新版本')
            return
        self.pending_update=update
        self.apply_update()

    def apply_update(self):
        if not self.pending_update:return
        if (self.ocr_busy or self.text_ocr_busy or self.translation_busy or self.review_items
            or self.mark_editor_target or self.start or self.grab_current() or not self.flush_note()):
            self.update_text('更新已就绪，完成编辑后通过设置中的检查更新安装')
            return
        job,asset,digest,version=self.pending_update
        try:
            helper=job/'apply.ps1'
            shutil.copyfile(self.package/'apply-update.ps1',helper)
            shell=Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
            subprocess.Popen([str(shell),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(helper),
                              '-ParentId',str(os.getpid()),'-AppDir',str(self.package),'-Asset',asset,
                              '-Digest',digest,'-Version',version],cwd=job,creationflags=subprocess.CREATE_NO_WINDOW)
        except OSError as e:
            self.update_text('更新启动失败 · '+str(e))
            return
        self.destroy()

