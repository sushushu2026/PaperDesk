"""Scrollable card lists. Keep widget count independent of the number of equations."""
import re
import tkinter as tk
from tkinter import ttk,font
from PIL import Image,ImageDraw,ImageTk
import design_tokens as D
from ui_helpers import tip
from ui_icons import icon

MATH=re.compile(r'⟦([^⟧]+)⟧|\\\((.+?)\\\)|\\\[(.+?)\\\]|\$\$(.+?)\$\$|(?<!\\)\$([^$\n]+)\$',re.S)
def markup(text):
    return MATH.sub(lambda m:'⟦'+next(v for v in m.groups() if v is not None)+'⟧',text)

class Cards(tk.Canvas):
    def __init__(self,host,app,formulas=False):
        super().__init__(host,highlightthickness=0,width=1,height=1,yscrollincrement=1)
        self.app=app
        self.formulas=formulas
        self.body=font.Font(self,font=D.BODY)
        self.selected=None
        self.expanded=set()
        self.hover=None
        self.job=None
        self.images={}
        self.waiting=set()
        self.actions=[]
        self.rows=[]
        self.scroll=ttk.Scrollbar(host,command=self.yview)
        self.configure(yscrollcommand=self.scroll.set)
        self.scroll.pack(side='right',fill='y')
        self.pack(fill='both',expand=True,padx=D.TIGHT)
        self.bind('<Configure>',self.schedule)
        self.bind('<Map>',self.schedule)
        self.bind('<MouseWheel>',self.wheel)
        self.bind('<Motion>',self.motion)
        self.bind('<Leave>',lambda e:self.motion(None))
        self.bind('<Button-1>',self.press)
        tip(self,lambda e:self.action(e)[1])
        self.bind('<Return>',lambda e:app.edit_formula() if formulas else app.edit_mark(self.selected,True) if self.selected else None)


    def wheel(self,e):
        self.yview_scroll(-int(e.delta*.65),'units')
        self.motion(e)
        return 'break'

    def schedule(self,event=None):
        if not self.job:self.job=self.after_idle(self.redraw)

    def action(self,e):
        if e:
            x,y=e.x,self.canvasy(e.y)
            for l,t,r,b,cmd,title in reversed(self.actions):
                if l<=x<=r and t<=y<=b:return cmd,title
        return None,''

    def motion(self,e):
        y=self.canvasy(e.y) if e else -1
        key=next((key for top,end,key in self.rows if top<=y<=end),None)
        if self.hover!=key:
            self.hover=key
            self.show_actions()
        self.configure(cursor='hand2' if key is not None or self.action(e)[0] else '')

    def press(self,e):
        self.focus_set()
        cmd,_=self.action(e)
        if cmd:cmd()
        return 'break'

    def rounded(self,x,y,w,h,fill,edge=None,radius=D.CARD_RADIUS):
        if w<=0:return
        key=w,h,fill,edge,radius
        if key not in self.tiles:
            im=Image.new('RGBA',(w*2,h*2))
            ImageDraw.Draw(im).rounded_rectangle((0,0,w*2-1,h*2-1),2*radius,fill=fill,outline=edge,width=2)
            self.tiles[key]=ImageTk.PhotoImage(im.resize((w,h),Image.Resampling.LANCZOS),master=self)
        self.create_image(x,y,anchor='nw',image=self.tiles[key])

    def math(self,tex):
        key=tex,self.app.t.ink
        if key not in self.images and key not in self.waiting:
            self.waiting.add(key)
            def ready(image):
                self.waiting.discard(key)
                self.images[key]=image

                if self.winfo_exists():self.schedule()
            self.app.math_renderer.request(*key,ready)
        return self.images.get(key)

    def wrap(self,text,width,limit):
        lines=[]
        pieces=[]
        x=0
        height=self.body.metrics('linespace')+4
        for part in re.findall(r'⟦[^⟧]+⟧|[a-zA-Z0-9]+ *|.',markup(text),re.S):
            math=part.startswith('⟦') and part.endswith('⟧')
            img=self.math(part[1:-1]) if math else None
            if math and not img:part='…'
            if img and img.width()>width and hasattr(img,'subsample'):
                img=img.subsample((img.width()+width-1)//width)
                self.kept.append(img)
            size=img.width() if img else self.body.measure(part)
            if part=='\n' or (x and x+size>width):
                if len(lines)+1==limit:
                    while pieces and pieces[-1][0]>width-35:pieces.pop()
                    pieces.append((width-18,'…',None))
                    break
                lines.append((height,pieces))
                x,pieces,height=0,[],self.body.metrics('linespace')+4
                if part=='\n':continue
            if img:height=max(height,img.height()+4)
            pieces.append((x,part,img))
            x+=size
        lines.append((height,pieces))
        return lines

    def redraw(self):
        self.job=None
        if not self.winfo_viewable() or self.winfo_width()<70:return
        a=self.app
        t=a.t
        if getattr(self,'document',None)!=a.path:
            self.images.clear()
            self.document=a.path
            self.yview_moveto(0)
        self.configure(bg=t.bar)
        self.delete('all')
        self.tiles={}
        self.kept=[]
        self.rows=[]
        self.actions=[]
        self.commands={}
        w=self.winfo_width()-4
        self.w=w
        y=4
        focus=None
        if self.formulas:
            groups=a.formulas_by_page
            for p in ([a.page] if a.only_page else sorted(set(groups)|({a.page} if a.doc else set()))):
                items=groups.get(p,[])
                current=p==a.page
                if current:focus=y
                self.rounded(1,y,w,34,t.selected if current else t.bar,a.accent if current else None)
                col=a.accent if current else t.ink
                self.create_image(16,y+17,image=icon(a,'down' if p in self.expanded else 'right',col))
                self.create_text(32,y+17,text=f'第 {p+1} 页',font=D.BOLD if current else D.BODY,fill=col,anchor='w')
                self.rounded(w-49,y+6,42,22,a.accent if current else t.hover,radius=11)
                self.create_text(w-28,y+17,text=str(len(items)),font=D.NUM,fill=D.WHITE if current else t.muted)
                self.actions.append((0,y,w,y+34,lambda page=p:self.group(page),'折叠' if p in self.expanded else '展开'))
                y+=40
                if p not in self.expanded:continue
                for box,tex in items:
                    key=p,tuple(box)
                    self.commands[key]=[('locate','定位',lambda k=key:a.locate_formula(k)),('copy','复制 LaTeX',lambda v=tex:a.copy_tex(v)),('edit','编辑',lambda k=key:a.locate_formula(k,True))]
                    self.actions.append((0,y,w,y+58,self.commands[key][0][2],''))
                    self.rows.append((y,y+58,key))
                    self.rounded(1,y,w,58,t.card,a.accent if key==a.active_formula else t.border)
                    img=self.math(tex)
                    if img:
                        factor=max(1,(img.width()+max(1,w-28)-1)//max(1,w-28),(img.height()+47)//48)
                        if factor>1 and hasattr(img,'subsample'):
                            img=img.subsample(factor)
                            self.kept.append(img)
                        self.create_image(14,y+29,image=img,anchor='w')
                    else:self.create_text(14,y+29,text='…',fill=t.muted,anchor='w')
                    if a.revised(p,box,tex):self.create_oval(w-14,y+7,w-8,y+13,fill=a.accent,outline='')
                    y+=65
        else:
            for ident,p,x0,y0,x1,y1,comment,excerpt in getattr(a,'mark_rows',[]):
                selected=ident==self.selected
                if selected:focus=y
                lines=self.wrap(comment or excerpt or '',w-31,None if ident in self.expanded else 3)
                h=sum(line[0] for line in lines)+43
                self.rows.append((y,y+h,ident))
                self.rounded(1,y,w,h,t.card,a.accent if selected else t.border)
                self.create_oval(13,y+13,21,y+21,fill=D.MARK,outline='')
                self.rounded(28,y+6,44,22,t.selected,radius=6)
                self.create_text(50,y+17,text=f'P{p+1}',font=D.NUM,fill=a.accent)
                self.commands[ident]=[('quote','引用到笔记',lambda i=ident:a.quote_mark(i)),('locate','定位到原文',lambda pg=p,v=y0:a.jump(pg,v)),('edit','编辑批注',lambda i=ident:a.edit_mark(i,True)),('delete','删除批注',lambda i=ident:a.confirm_mark(i))]
                self.actions.append((0,y,w,y+h,lambda i=ident:self.expand_mark(i),''))
                line_y=y+33
                for height,pieces in lines:
                    for dx,text,img in pieces:
                        if img:self.create_image(14+dx,line_y+height/2,image=img,anchor='w')
                        else:self.create_text(14+dx,line_y+height/2,text=text,font=D.BODY,fill=t.ink,anchor='w')
                    line_y+=height
                y+=h+8
        if not self.rows and (not self.formulas or y<=44):
            self.create_text(14,y+20,anchor='w',text='暂无公式' if self.formulas else '暂无批注',font=D.BODY,fill=t.muted)
            y+=40
        self.configure(scrollregion=(0,0,w,y))
        if getattr(self,'follow',False):
            self.yview_moveto((focus or 0)/y)
            self.follow=False
        self.base_actions=len(self.actions)
        self.show_actions()

    def show_actions(self):
        if not hasattr(self,'base_actions'):return
        self.delete('tools')
        del self.actions[self.base_actions:]
        for top,_,key in self.rows:
            if self.hover!=key:continue
            a=self.app
            commands=self.commands[key]
            x=self.w-10-len(commands)*28
            self.create_rectangle(x,top+3,self.w-4,top+31,fill=a.t.card,outline='',tags='tools')
            for name,title,cmd in commands:
                if name=='delete':x+=6
                self.create_image(x+14,top+17,image=icon(a,name,a.t.danger if name=='delete' else a.accent),tags='tools')
                self.actions.append((x,top+3,x+28,top+31,cmd,title))
                x+=28

    def expand_mark(self,key):
        self.selected=key
        self.expanded.symmetric_difference_update({key})
        self.schedule()

    def group(self,page):
        if page not in self.expanded and page!=self.app.page:
            self.app.canvas.yview_moveto(self.app.offsets[page]/self.app.canvas_size[1])
            self.expanded={page}
        else:self.expanded.symmetric_difference_update({page})
        self.schedule()

