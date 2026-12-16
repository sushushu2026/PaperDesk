import tkinter as tk
from tkinter import ttk, font

from time import perf_counter
from desk_widgets import blend
import design_tokens as D
from ui_icons import icon

def clip(f, text, width):
    if f.measure(text) <= width:
        return text
    lo,hi = 0,len(text)
    while lo<hi:
        mid=(lo+hi+1)//2
        if f.measure(text[:mid]+'…')<=width:
            lo=mid
        else:
            hi=mid-1
    return text[:lo]+'…'

def tip(widget, value, delay=450):
    timer = popup = last = None
    def hide(event=None):
        nonlocal timer,popup,last
        if timer: widget.after_cancel(timer)
        if popup: popup.destroy()
        timer = popup = last = None
    def show(text,x,y):
        nonlocal popup
        popup=tk.Toplevel(widget)
        popup.overrideredirect(True)
        ttk.Label(popup,text=text,padding=D.GAP,style='Card.TLabel',wraplength=520,
                  borderwidth=1,relief='solid').pack()
        popup.update_idletasks()
        popup.geometry('+%d+%d'%(max(0,min(x,widget.winfo_screenwidth()-popup.winfo_reqwidth())),
                                 max(0,min(y+18,widget.winfo_screenheight()-popup.winfo_reqheight()))))
    def move(e):
        nonlocal timer,last
        text=value(e) if callable(value) else value
        if text==last:return
        hide()
        last=text
        if text:timer=widget.after(delay,show,text,e.x_root,e.y_root)
    widget.bind('<Motion>',move,'+')
    for seq in ('<Leave>','<ButtonPress>','<Unmap>','<MouseWheel>'):
        widget.bind(seq,hide,'+')

class Feedback(ttk.Label):
    job=None
    def config(self, **options):
        if self.job:self.after_cancel(self.job)
        self.job=None
        text=options.get('text','')
        super().configure(**options)
        if text:
            self.master.pack(side='bottom',fill='x',before=self.master.master.body)
            if '…' not in text and 'Esc' not in text:
                self.job=self.after(4500,lambda:self.config(text=''))
        else:self.master.pack_forget()
    configure=config

class Shell:
    def px(self,n):
        return round(self.winfo_fpixels('1i')*n/96)

    def chrome(self,style):
        t=self.t
        style.configure('Card.TLabel',background=t.card,foreground=t.ink)
        style.configure('TSeparator',background=t.border)
        style.configure('Treeview',indent=self.px(D.INDENT),rowheight=max(self.px(D.ROW),font.Font(self,font=D.BODY).metrics('linespace')+D.GAP),
                        background=t.bar,fieldbackground=t.bar)
        style.map('Treeview',background=[('selected',t.selected)])
        if not hasattr(self,'library'):return
        for btn,name in self.icon_buttons.items():
            btn.configure(image=icon(self,name,t.muted))
        self.library.tag_configure('current',background=t.selected,foreground=self.accent)
        self.library.tag_configure('over',background=t.hover)
        self.refresh_shell()
        self.fit_library()
        self.fit_title()
        for pane in self.all_widgets(self):
            if isinstance(pane,ttk.Panedwindow) and not hasattr(pane,'hotline'):
                self.sash_ui(pane)

    def sash_ui(self, pane):
        # Avoid ttk's shared cursor state and live resizing. Each pane owns its
        # own drag, and only commits geometry once the pointer is released.
        pane.bindtags(tuple(t for t in pane.bindtags() if t != 'TPanedwindow'))
        horizontal = str(pane.cget('orient')) == 'horizontal'
        cursor = 'sb_h_double_arrow' if horizontal else 'sb_v_double_arrow'
        guide = pane.hotline = tk.Frame(pane, bg=self.accent, cursor=cursor)
        drag = None
        hover = None
        guide_job = pending_pos = None

        def position(event=None):
            if pane is self.note_panes and pane.winfo_ismapped():
                pane.grip.place(relx=.5, y=pane.sashpos(0)+2, anchor='center',
                                width=32, height=3)
                pane.grip.lift()

        def line(pos, width):
            guide.configure(bg=self.accent)
            if horizontal:
                guide.place(x=pos, y=0, width=width, relheight=1)
            else:
                guide.place(x=0, y=pos, height=width, relwidth=1)
            guide.lift()

        def reset(event=None):
            nonlocal hover, drag, guide_job
            if guide_job is not None:
                pane.after_cancel(guide_job)
                guide_job = None
            hover = drag = None
            guide.place_forget()
            pane.configure(cursor='')

        def leave(event):
            if drag is None:
                reset()

        def motion(event):
            nonlocal hover
            if drag is not None:
                return
            index = pane.identify(event.x, event.y)
            if index == '':
                leave(event)
            elif hover != index:
                hover = index
                pane.configure(cursor=cursor)
                line(pane.sashpos(int(index))-1, 1)

        def axis(event):
            return event.x_root if horizontal else event.y_root

        def press(event):
            nonlocal drag
            if event.widget is pane:
                index = pane.identify(event.x, event.y)
            elif event.widget is guide:
                index = hover
            else:
                index = 0
            if index in ('', None):
                reset()
                return
            i = int(index)
            origin = pane.sashpos(i)
            width = pane.winfo_width() if horizontal else pane.winfo_height()
            last = len(pane.panes())-2
            low = pane.sashpos(i-1)+5 if i else 0
            high = (pane.sashpos(i+1) if i < last else width)-5
            drag = (i, origin, axis(event), low, high)
            pane.configure(cursor=cursor)
            line(origin+1, 2)
            return 'break'

        def target(event):
            _, origin, start, low, high = drag
            return max(low, min(high, origin+axis(event)-start))

        def paint_guide():
            nonlocal guide_job
            guide_job = None
            if drag is not None:
                if horizontal:
                    guide.place_configure(x=pending_pos)
                else:
                    guide.place_configure(y=pending_pos)

        def move(event):
            nonlocal guide_job, pending_pos
            if drag is not None:
                pending_pos = target(event)+1
                if guide_job is None:
                    guide_job = pane.after(8, paint_guide)
            return 'break'

        def release(event):
            if drag is not None:
                i, origin = drag[:2]
                pos = target(event)
                reset()
                if i+1 < len(pane.panes()) and origin != pos:
                    pane.sashpos(i, pos)
                    if pane is self.note_panes:
                        self.last_split = None
                        position()
            else:
                reset()
            return 'break'

        def fold(event):
            reset()
            return self.fold_notes(None)

        handles = [pane, guide]
        if pane is self.note_panes:
            grip = pane.grip = tk.Frame(pane, bg=self.t.thumb, cursor=cursor)
            handles.append(grip)
            pane.bind('<Configure>', position, '+')
            pane.bind('<Map>', position, '+')
            grip.bind('<Enter>', lambda e: grip.configure(bg=self.accent))
            grip.bind('<Leave>', lambda e: grip.configure(bg=self.t.thumb))
            self.place_grip = position
            for handle in handles:
                handle.bind('<Double-Button-1>', fold)

        for handle in handles:
            handle.bind('<ButtonPress-1>', press)
            handle.bind('<B1-Motion>', move)
            handle.bind('<ButtonRelease-1>', release)
        pane.bind('<Motion>', motion)
        pane.bind('<Enter>', motion)
        pane.bind('<Leave>', leave)
        pane.bind('<<EnteredChild>>', leave)
        pane.bind('<Unmap>', reset)
        pane.bind('<FocusOut>', reset)

    def refresh_shell(self):
        for side,b in self.switches.items():
            hidden=str(self.sides[side]) not in self.body.panes()
            b.configure(image=icon(self,'panel'+side,self.accent if hidden else self.t.muted,hidden))
            b.hint=('展开' if hidden else '收起')+('文献库' if side=='L' else '辅助面板')

    def toggle(self,side):
        body=self.body
        for key,p in self.sides.items():
            if str(p) in body.panes(): self.widths[key]=p.winfo_width()
        pane=self.sides[side]
        if str(pane) in body.panes(): body.forget(pane)
        elif side=='L':body.insert(0,pane,weight=0)
        else:body.add(pane,weight=4)
        body.update_idletasks()
        width=body.winfo_width()
        if str(self.sides['L']) in body.panes():body.sashpos(0,min(self.widths['L'],width//3))
        if str(self.sides['R']) in body.panes():body.sashpos(len(body.panes())-2,width-min(self.widths['R'],int(width*.42))-5)
        self.refresh_shell()

    def fit_title(self,event=None):
        title=self.document_title
        title.config(text=clip(self.label_font,self.full_title,title.winfo_width()-D.GAP))

    def fit_library(self, event=None):
        if not getattr(self, 'library_job', None):
            self.library_job = self.after_idle(self.fit_visible_rows)

    def fit_visible_rows(self):
        self.library_job = None
        tree = self.library
        if not hasattr(self, 'names') or not tree.winfo_ismapped():
            return
        height = int(ttk.Style(self).lookup('Treeview', 'rowheight'))
        visible = dict.fromkeys(tree.identify_row(y) for y in
                                range(3, tree.winfo_height()+height, height))
        stripe = None
        for node in visible:
            if node not in self.names:
                continue
            name, level = self.names[node]
            kind, path, _ = self.library_items[node]
            current = path == self.path and kind == 'paper'
            if current and not stripe:
                stripe = tree.bbox(node)
            width = tree.winfo_width()-self.px(D.INDENT*level+D.ICON+38)
            color = self.accent if current else self.t.muted
            state = (width, current, color)
            if self.row_styles.get(node) == state:
                continue
            self.row_styles[node] = state
            tree.item(node, text=clip(self.label_font, name, width),
                      image=icon(self, 'folder' if kind=='folder' else 'file', color, gap=D.GAP),
                      tags=('current',) if current else ())
        if stripe:
            self.stripe.configure(bg=self.accent)
            self.stripe.place(x=0, y=stripe[1]+2, width=self.px(3), height=stripe[3]-4)
        else:
            self.stripe.place_forget()


    def shadow(self,x,y,w,h,tag):
        # Thin edge strips avoid full-size blurred bitmaps during zoom.
        for pad,opacity in ((7,.012),(5,.022),(3,.038),(1,.065)):
            color=blend(D.BLACK,self.t.canvas,opacity)
            for left,top,right,bottom in (
                (x-pad,y-pad+2,x,y+h+pad+2),(x+w,y-pad+2,x+w+pad,y+h+pad+2),
                (x,y+h,x+w,y+h+pad+2),(x,min(y,y-pad+2),x+w,y)):
                if top<bottom:
                    self.canvas.create_rectangle(left,top,right,bottom,outline='',fill=color,
                        tags=(tag,'shadow','shade-'+tag))

    marquee_job=None
    marquee_state=None

    def stop_marquee(self):
        if self.marquee_job:
            self.after_cancel(self.marquee_job)
            self.marquee_job=None
        if self.marquee_state:
            node,caption,base=self.marquee_state
            if self.library.exists(node):
                self.library.item(node,text=caption,image=base)
            self.marquee_state=None
            self.marquee_image=None

    def start_marquee(self,node):
        tree=self.library
        name,level=self.names[node]
        caption=tree.item(node,'text')
        width=tree.winfo_width()-self.px(D.INDENT*level+D.ICON+38)
        if self.label_font.measure(name)<=width:return
        caption=clip(self.label_font,name,width)
        def begin():
            self.marquee_job=None
            if node!=self.hover_row or not tree.exists(node) or not tree.bbox(node):return
            kind,path,_=self.library_items[node]
            active=kind=='paper' and path==self.path
            base=icon(self,'folder' if kind=='folder' else 'file',self.accent if active else self.t.muted,gap=D.GAP)
            width=tree.winfo_width()-self.px(D.INDENT*level+D.ICON+38)
            if width<8:return
            # Treeview on Windows caches item images. Change the actual text
            # column and preserve the original icon, selection and hit testing.
            self.marquee_state=(node,caption,base)
            measure=self.label_font.measure
            speed=max(1,self.px(D.TITLE_SPEED))
            def advance(index=0):
                if node!=self.hover_row or not tree.exists(node) or not tree.bbox(node):
                    self.stop_marquee()
                    return
                rest=name[index:]
                low,high=1,len(rest)
                while low<high:
                    mid=(low+high+1)//2
                    if measure(rest[:mid])<=width:low=mid
                    else:high=mid-1
                tree.item(node,text=rest[:low])
                end=low==len(rest)
                delay=1400 if end else max(65,round(1000*measure(rest[0])/speed))
                self.marquee_job=self.after(delay,advance,0 if end else index+1)
            advance()
        self.marquee_job=self.after(D.TITLE_DELAY,begin)
