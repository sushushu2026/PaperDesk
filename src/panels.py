import hashlib
import sqlite3
import tkinter as tk
from tkinter import ttk,messagebox
from pathlib import Path
from cards import Cards,markup
import design_tokens as D
from ui_helpers import tip
from ui_icons import icon

class Panels:
    note_job=None
    note_baseline=''
    previewing=False
    only_page=False
    def setup_notes(self,panes,header,area):
        self.note_panes=panes
        self.last_split=None
        panes.bind('<Double-Button-1>',self.fold_notes)
        self.preview_button=ttk.Button(header,text='预览',style='Ghost.TButton',command=self.preview_note)
        self.preview_button.pack(side='right')
        self.note_status=ttk.Label(header,style='Muted.TLabel',font=D.SMALL)
        self.note_status.pack(side='right',padx=D.TIGHT)
        self.note=self.text_panel(area,5,math=True)
        self.preview=self.text_panel(area,5,math=True)
        self.preview.master.pack_forget()
        for field in (self.note,self.preview):
            field.configure(spacing2=D.COMPACT,spacing3=D.XS)
            field.tag_bind('citation','<Button-1>',self.go_to_note_citation)
            field.tag_bind('citation','<Enter>',lambda e:e.widget.configure(cursor='hand2'))
            field.tag_bind('citation','<Leave>',lambda e:e.widget.configure(cursor='xterm'))
            field.bind('<Control-s>',self.save_note)
            field.bars=[]
            field.bind('<Configure>',lambda e,f=field:self.after_idle(self.quote_bars,f),'+')
        self.note.bind('<<Modified>>',self.note_change,'+')

    def quote_bars(self,field):
        if not hasattr(field,'bars') or not field.winfo_viewable():return
        for bar in field.bars:bar.place_forget()
        top,bottom=field.index('@0,0'),field.index('@0,%d'%field.winfo_height())
        bounds=field.tag_ranges('block')
        used=0
        for l,r in zip(bounds[::2],bounds[1::2]):
            if field.compare(r,'<=',top) or field.compare(l,'>',bottom):continue
            first=field.dlineinfo(l)
            last=field.dlineinfo(f'{r}-1c')
            y=first[1] if first else 0
            end=last[1]+last[3] if last else field.winfo_height()
            if len(field.bars)<=used:field.bars.append(tk.Frame(field))
            bar=field.bars[used]
            bar.configure(bg=self.t.thumb)
            bar.place(x=7,y=y,width=3,height=max(1,end-y))
            used+=1

    def fold_notes(self,event):
        p=self.note_panes
        if event and p.identify(event.x,event.y)=='':return
        self.after_idle(self.place_grip)
        if self.last_split is None:
            self.last_split=p.sashpos(0)
            p.sashpos(0,0)
        else:
            p.sashpos(0,self.last_split)
            self.last_split=None
        return 'break'

    def note_change(self,event=None):
        if not self.path:return
        if self.note_job:self.after_cancel(self.note_job)
        self.note_job=None
        if self.note.markup()!=self.note_baseline:
            self.note_status.configure(text='待保存')
            self.note_job=self.after(750,self.flush_note)
        else:self.note_status.configure(text='已保存')

    def flush_note(self):
        if self.note_job:self.after_cancel(self.note_job)
        self.note_job=None
        if self.path and self.note.markup()!=self.note_baseline:
            self.save_note(auto=True)
            if self.note.markup()!=self.note_baseline:
                messagebox.showerror('未能保存笔记','请检查磁盘空间和数据库写入权限，再按 Ctrl+S 重试。',parent=self)
                return False
        return True

    def preview_note(self):
        self.previewing=not self.previewing
        self.preview_button.configure(text='编辑' if self.previewing else '预览')
        if self.previewing:
            self.note.master.pack_forget()
            self.preview.master.pack(fill='both',expand=True)
            self.preview.configure(state='normal')
            self.preview.delete('1.0','end')
            self.preview.append_markup(markup(self.note.markup()))
            self.style_note_citations(self.preview)
            self.preview.configure(state='disabled')
        else:
            self.preview.master.pack_forget()
            self.note.master.pack(fill='both',expand=True)
            self.note.focus_set()

    def setup_formulas(self,header,area):
        self.filter_btn=ttk.Button(header,text='仅当前页',style='Toggle.TButton',command=self.filter_page)
        self.filter_btn.pack(side='right')
        self.total=ttk.Label(header,style='Section.TLabel')
        self.total.pack(side='left')
        self.revision_label=ttk.Label(area,style='Muted.TLabel',font=D.SMALL)
        self.revision_label.pack(fill='x',pady=(0,D.GAP))
        tip(self.revision_label,'蓝点表示已记录的人工修订。旧版公式不推断修订状态。')
        self.equations=Cards(area,self,True)
        self.equations.bind('<Control-a>',self.select_all_formula_pages)
        self.bind('<Control-s>',self.save_note)

    def filter_page(self):
        self.only_page=not self.only_page
        self.filter_btn.state(['selected' if self.only_page else '!selected'])
        self.follow_page()

    def follow_page(self):
        self.equations.expanded={self.page}
        self.equations.follow=True
        self.equations.schedule()

    def locate_formula(self,key,edit=False):
        p,coords=key
        self.active_formula=key
        self.layer_visible=True
        self.mode_style()
        box=next(box for box,_ in self.formulas_by_page[p] if tuple(box)==coords)
        y=(box*self.doc[p].rotation_matrix).y0
        self.canvas.yview_moveto((self.offsets[p]+max(0,y*self.scale-95))/self.canvas_size[1])
        self.render_visible()
        self.draw_formula_highlights()
        self.equations.schedule()
        if edit and key in self.targets:self.edit_active()

    def confirm_mark(self,key):
        if messagebox.askyesno('删除批注','删除这条批注？已引用到笔记的内容会保留。',parent=self):
            self.remove_mark(key)

    def init_revisions(self,folder):
        self.revision_store=sqlite3.connect(Path(folder)/'paperdesk-ui.sqlite3')
        self.revision_store.execute('CREATE TABLE IF NOT EXISTS revised(doc TEXT, token TEXT, PRIMARY KEY(doc,token))')
        self.tokens=set()

    def fingerprint(self,p,box,tex):
        return hashlib.sha256(repr((p,tuple(map(float,box)),tex)).encode()).hexdigest()

    def revised(self,p,box,tex):
        return self.fingerprint(p,box,tex) in self.tokens

    def record_revision(self,p,box,tex):
        token=self.fingerprint(p,box,tex)
        with self.revision_store:
            self.revision_store.execute('INSERT OR IGNORE INTO revised VALUES(?,?)',(self.path,token))
        self.tokens.add(token)

    def refresh_counts(self):
        self.tokens={row[0] for row in self.revision_store.execute('SELECT token FROM revised WHERE doc=?',(self.path,))}
        count=sum(len(v) for v in self.formulas_by_page.values())
        edited=sum(self.revised(p,b,v) for p,items in self.formulas_by_page.items() for b,v in items)
        self.total.configure(text=f'已识别 {count}')
        self.revision_label.configure(text=f'人工修订 {edited}   ·   自 v1.1.4 起记录')
        self.follow_page()

