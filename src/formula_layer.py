"""Interactive formula overlay. All persisted rectangles stay in unrotated PDF points."""
import tkinter as tk
from tkinter import ttk,messagebox
import pymupdf as pdf
from PIL import Image, ImageTk
import design_tokens as D
from ui_icons import icon
from ui_helpers import tip

class Layer:
    active_formula=hover_formula=anchor_drag=None
    def init_layer(self,tools):
        self.layer_visible=True
        self.eye=ttk.Button(tools,style='Toggle.TButton',command=self.toggle_layer)
        self.eye.pack(side='left',padx=D.TIGHT)
        tip(self.eye,lambda e:'隐藏公式框' if self.layer_visible else '显示公式框')
        self.box_mode.trace_add('write',self.mode_style)
        self.floatbar=ttk.Frame(self.canvas,padding=D.MICRO)
        for title,name,cmd in [('复制 LaTeX','copy',self.copy_active),('修订','edit',self.edit_active),('删除','delete',self.delete_active)]:
            b=ttk.Button(self.floatbar,text=title,compound='left',style='Danger.TButton' if name=='delete' else 'Ghost.TButton',command=cmd)
            b.pack(side='left',padx=(D.GAP if name=='delete' else 0,0))
            self.icon_buttons[b]=name
        self.canvas.bind('<Motion>',self.hover_hit,'+')
        self.canvas.bind('<Leave>',lambda e:self.hover_hit(None),'+')
        self.mode_style()

    def mode_style(self,*args):
        for kind,b in self.modes.items():
            b.state(['selected' if self.box_mode.get() and self.box_kind==kind else '!selected'])
        self.eye.state(['selected' if self.layer_visible else '!selected'])
        self.eye.configure(image=icon(self,'eye' if self.layer_visible else 'off',self.accent if self.layer_visible else self.t.muted))

    def toggle_layer(self):
        self.layer_visible=not self.layer_visible
        self.mode_style()
        self.draw_formula_highlights()

    def goto_input(self,event):
        if not self.doc:return
        entry=ttk.Entry(self.page_status,font=D.NUM,justify='center')
        entry.insert(0,str(self.page_at(self.canvas.canvasy(0))+1))
        entry.place(relwidth=1,relheight=1)
        entry.focus_set()
        entry.selection_range(0,'end')
        def submit(e):
            try:page=int(entry.get())-1
            except ValueError:page=-1
            if not 0<=page<len(self.doc):
                entry.selection_range(0,'end')
                self.bell()
                return 'break'
            entry.destroy()
            self.canvas.yview_moveto(self.offsets[page]/self.canvas_size[1])
            self.canvas.focus_set()
            return 'break'
        entry.bind('<Return>',submit)
        entry.bind('<Escape>',lambda e:(entry.destroy(),'break')[1])
        entry.bind('<FocusOut>',lambda e:entry.destroy())

    def bounds(self,page,box):
        r=box*self.doc[page].rotation_matrix
        x,y=self.page_x(page),self.offsets[page]
        return x+r.x0*self.scale-2,y+r.y0*self.scale-2,x+r.x1*self.scale+2,y+r.y1*self.scale+2

    def layer_data(self):
        data={}
        for p in self.page_images:
            for box,value in self.formulas_by_page.get(p,()):
                data[p,tuple(box)]=(p,box,value,None)
        for i,(p,box,value) in enumerate(self.review_items):
            old=self.original_boxes.get(id(self.review_items[i]),box)
            data.pop((p,tuple(old)),None)
            if p in self.page_images:data[p,tuple(box)]=(p,box,value,i)
        return data

    def hit(self,event):
        if not event or not self.layer_visible or not self.doc or self.box_mode.get():return
        x,y=self.canvas.canvasx(event.x),self.canvas.canvasy(event.y)
        hits=[k for k,(l,t,r,b) in self.rects.items() if l<=x<=r and t<=y<=b]
        return min(hits,key=lambda k:pdf.Rect(k[1]).get_area(),default=None)

    def hover_hit(self,event):
        if self.start or self.anchor_drag or not hasattr(self,'rects'):return
        key=self.hit(event)
        if key!=self.hover_formula:
            self.hover_formula=key
            self.draw_focus()

    def draw_formula_highlights(self):
        c=self.canvas
        c.delete('formula-highlight')
        self.rects={}
        self.targets={}
        if self.doc and self.layer_visible:
            self.targets=self.layer_data()
            for k,(p,box,value,i) in self.targets.items():
                l,t,r,b=self.bounds(p,box)
                self.rects[k]=l,t,r,b
                c.create_line(l,b,r,b,width=1.5,fill=D.SOFT,tags=('formula-highlight',f'page-{p}'))
        if self.review_index is not None:
            p,box,_=self.review_items[self.review_index]
            self.active_formula=p,tuple(box)
        self.draw_focus()

    def draw_focus(self):
        c=self.canvas
        c.delete('formula-edit')
        self.floatbar.place_forget()
        self.corners=[]
        for key in (self.hover_formula,self.active_formula):
            if key not in self.rects:continue
            l,t,r,b=self.rects[key]
            if key==self.active_formula:
                c.create_rectangle(l,t,r,b,width=1.5,outline=D.BLUE,tags='formula-edit')
                self.corners=[(l,t),(l,b),(r,t),(r,b)]
                for x,y in self.corners:
                    c.create_rectangle(x-3,y-3,x+3,y+3,outline=D.BLUE,fill=D.WHITE,tags='formula-edit')
                self.place_float()
                break
            w,h=round(r-l),round(b-t)
            if 0<w<=5000 and 0<h<=3000:
                self.wash=ImageTk.PhotoImage(Image.new('RGBA',(w,h),D.TINT),master=self)
                c.create_image(l,t,anchor='nw',image=self.wash,tags='formula-edit')
            c.create_rectangle(l,t,r,b,width=1,outline=D.SOFT,tags='formula-edit')

    def place_float(self):
        if self.active_formula not in getattr(self,'rects',{}):return
        c=self.canvas
        l,t,r,b=self.rects[self.active_formula]
        x,y=c.canvasx(0),c.canvasy(0)
        w,h=c.winfo_width(),c.winfo_height()
        if b<y or t>y+h or r<x or l>x+w or self.anchor_drag:
            self.floatbar.place_forget()
            return
        fh=self.floatbar.winfo_reqheight()+D.GAP
        self.floatbar.place(x=max(0,min(l-x,w-self.floatbar.winfo_reqwidth())),y=t-y-fh if t-y>=fh else b-y+D.GAP)
        self.floatbar.lift()

    def pick_formula(self,event):
        key=self.hit(event)
        self.active_formula=key
        self.equations.schedule()
        self.hover_formula=None
        if key:
            i=self.targets[key][3]
            if i is not None:self.select_review(i)
        self.draw_focus()
        return bool(key)

    def select_review(self,i):
        self.review_index=i
        self.review_value.set(self.review_items[i][2])
        self.review_entry.state(['!disabled'])
        self.review_secondary.state(['!disabled'])
        self.review_entry.focus_set()
        self.review_entry.selection_range(0,'end')
        self.draw_formula_highlights()

    def copy_tex(self,value):
        self.clipboard_clear()
        self.clipboard_append(value)
        self.status.config(text='已复制 LaTeX')

    def copy_active(self):
        p,box,value,i=self.targets[self.active_formula]
        self.copy_tex(self.review_items[i][2] if i is not None else value)

    def edit_active(self):
        p,box,value,i=self.targets[self.active_formula]
        if i is None and (self.review_items or self.ocr_busy):
            self.status.config(text='请先完成当前识别或校对')
            return
        if str(self.sides['R']) not in self.body.panes():self.toggle('R')
        self.panels.select(self.formula_panel)
        if i is None:
            self.open_review(self.path,[(p,box,value)],editing=True)
            i=0
        self.select_review(i)

    def delete_active(self):
        p,box,value,i=self.targets[self.active_formula]
        if not messagebox.askyesno('删除公式','删除所选公式记录？PDF 原文将保留。',parent=self):return
        self.active_formula=None
        if i is not None:
            self.select_review(i)
            if self.editing_formulas:self.delete_formula()
            else:
                self.skip_review()
                if not self.review_items:self.close_review()
        else:
            with self.db:
                self.db.execute('DELETE FROM formulas WHERE path=? AND page=? AND x0=? AND y0=? AND x1=? AND y1=?',(self.path,p,*box))
            self.update_formula_ui(p)

    def grab_corner(self,event):
        if self.box_mode.get() or not self.layer_visible or self.active_formula not in self.rects:return False
        x,y=self.canvas.canvasx(event.x),self.canvas.canvasy(event.y)
        for j,(a,b) in enumerate(getattr(self,'corners',())):
            if abs(x-a)<=5 and abs(y-b)<=5:
                self.anchor_drag=(self.active_formula,j,self.corners[3-j])
                self.start=None
                return True
        return False

    def adjust(self,event,finish=False):
        key,j,(a,b)=self.anchor_drag
        p,box,value,i=self.targets[key]
        x,y=self.canvas.canvasx(event.x),self.canvas.canvasy(event.y)
        x=min(a-7,x) if j<2 else max(a+7,x)
        y=min(b-7,y) if j%2==0 else max(b+7,y)
        l,t,r,d=min(x,a),min(y,b),max(x,a),max(y,b)
        self.rects[key]=(l,t,r,d)
        if not finish:
            self.draw_focus()
            return
        self.anchor_drag=None
        left,top=self.page_x(p),self.offsets[p]
        rect=pdf.Rect(l+2-left,t+2-top,r-2-left,d-2-top)/self.scale
        rect=(rect & self.doc[p].rect)*self.doc[p].derotation_matrix
        if not rect.is_empty:
            if i is not None:
                if self.editing_formulas:self.original_boxes.setdefault(id(self.review_items[i]),box)
                self.review_items[i][1]=rect
            else:
                with self.db:
                    self.db.execute('UPDATE formulas SET x0=?,y0=?,x1=?,y1=? WHERE path=? AND page=? AND x0=? AND y0=? AND x1=? AND y1=?',(*rect,self.path,p,*box))
                self.record_revision(p,rect,value)
                self.update_formula_ui(p)
            self.active_formula=p,tuple(rect)
        self.draw_formula_highlights()

