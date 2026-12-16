"""Page raster cache and smooth input. Only the Tk thread owns canvas objects."""
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
import math
import time
import tkinter as tk

import pymupdf
from PIL import Image, ImageFilter, ImageTk
import design_tokens as D


@lru_cache(maxsize=1)
def night_filter():
    # Reverse lightness for neutral paper and ink, retain the hue of diagrams.
    def map_rgb(r, g, b):
        low, high = min(r,g,b), max(r,g,b)
        mid = (low+high)/2
        saturation = min(1., (high-low)*2.5)
        light = (1-mid)*(1-saturation) + (.33+.43*mid)*saturation
        return tuple(max(0., min(1., (base+light*(ink-base))/255+(v-mid)*.88))
                     for v,base,ink in zip((r,g,b),D.NIGHT_PAPER,D.NIGHT_INK))
    return ImageFilter.Color3DLUT.generate(17, map_rgb)


def raster(page, scale, dark):
    pix = page.get_pixmap(matrix=pymupdf.Matrix(scale,scale), alpha=False)
    image = Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
    return image.filter(night_filter()) if dark else image


def raster_worker(path, index, scale, dark):
    # PyMuPDF must not share a document across threads. Reopen for this job
    # and close promptly so the user can replace or move the PDF.
    with pymupdf.open(path) as doc:
        return raster(doc[index],scale,dark)


class Viewport:
    def init_viewport(self):
        saved = self.db.execute("SELECT value FROM reader_settings WHERE key='night-paper'").fetchone()
        self.night_enabled = tk.BooleanVar(value=not saved or saved[0]!='0')
        self.night = self.appearance.get()=='dark' and self.night_enabled.get()
        self.page_nodes = {}
        self.page_keys = {}
        self.rasters = OrderedDict()
        self.raster_bytes = 0
        self.worker = self.future = self.poll_job = self.refine_job = None
        self.zoom_job = self.wheel_job = self.slider_job = None
        self.zoom_factor = 1.
        self.scroll_targets = {}
        self.wheel_goal = None
        self.generation = 0
        self.exact = set()
        self.nearby = []

    def cancel_timer(self, name):
        job = getattr(self,name)
        if job:
            self.after_cancel(job)
            setattr(self,name,None)

    def reset_viewport(self):
        self.zooming=False
        for name in ('zoom_end','zoom_job','wheel_job','slider_job','viewport_job','refine_job'):
            self.cancel_timer(name)
        self.generation += 1
        self.zoom_factor = 1.
        self.scroll_targets.clear()
        self.wheel_goal = None
        self.rasters.clear()
        self.raster_bytes = 0
        self.exact.clear()
        self.page_keys.clear()
        self.page_nodes.clear()
        self.nearby.clear()

    def close_viewport(self):
        self.reset_viewport()
        self.cancel_timer('poll_job')
        if self.worker:
            self.worker.shutdown(wait=False,cancel_futures=True)

    def set_night_paper(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reader_settings VALUES('night-paper',?)",
                            (str(int(self.night_enabled.get())),))
        self.sync_paper()

    def sync_paper(self):
        dark = self.appearance.get()=='dark' and self.night_enabled.get()
        self.selection_color = D.SOFT if dark else self.day_selection
        if self.night != dark:
            self.night = dark
            self.page_keys.clear()
            if self.doc and self.offsets:
                self.render_visible()
                self.draw_text_selection()
                self.draw_multi_selection()

    def layout_pages(self):
        height = 0
        self.offsets = []
        self.page_widths = []
        for w,h in self.page_sizes:
            self.offsets.append(height)
            height += round(h*self.scale)+D.PAGE_GAP
            self.page_widths.append(w*self.scale)
        self.canvas_size = max(max(self.page_widths)+2,self.canvas.winfo_width()),height
        self.canvas.configure(scrollregion=(0,0,*self.canvas_size),yscrollincrement=1,xscrollincrement=1)

    def cache_page(self,key,image):
        if key in self.rasters:
            self.rasters.move_to_end(key)
            return self.rasters[key]
        cost=image.width*image.height*8
        while self.rasters and self.raster_bytes+cost>D.PAGE_CACHE_BYTES:
            _,(_,_,old_cost)=self.rasters.popitem(last=False)
            self.raster_bytes-=old_cost
        entry=(image,ImageTk.PhotoImage(image,master=self.canvas),cost)
        self.rasters[key]=entry
        self.raster_bytes+=cost
        return entry

    def current_key(self,index):
        return index,round(self.scale,7),self.night

    def assign_photo(self,index,photo):
        tag=f'page-{index}'
        x,y=self.page_x(index),self.offsets[index]
        node=self.page_nodes.get(index)
        if node is None:
            node=self.canvas.create_image(x,y,image=photo,anchor='nw',tags=(tag,'paper-image'))
            self.page_nodes[index]=node
            self.canvas.tag_lower(node)
        else:
            self.canvas.coords(node,x,y)
            self.canvas.itemconfigure(node,image=photo)
        self.page_images[index]=photo

    def show_raster(self,index):
        key=self.current_key(index)
        if self.page_keys.get(index)==key:
            return False
        old=self.page_keys.get(index)
        if key in self.rasters:
            self.rasters.move_to_end(key)
            photo=self.rasters[key][1]
            self.exact.add(index)
        elif key+('preview',) in self.rasters:
            self.exact.discard(index)
            self.rasters.move_to_end(key+('preview',))
            photo=self.rasters[key+('preview',)][1]
        elif old is None and not self.page_images and not self.rasters:
            image=raster(self.doc[index],self.scale,self.night)
            photo=self.cache_page(key,image)[1]
            self.exact.add(index)
        else:
            self.exact.discard(index)
            source=next((entry[0] for k,entry in reversed(self.rasters.items())
                         if len(k)==3 and k[0]==index and k[2]==self.night),None)
            if source is None:
                small=min(self.scale,420/self.page_sizes[index][0])
                source=raster(self.doc[index],small,self.night)
                self.cache_page((index,round(small,7),self.night),source)
            dims=tuple(max(1,math.ceil(d*self.scale)) for d in self.page_sizes[index])
            preview=source.resize(dims,Image.Resampling.NEAREST)
            photo=self.cache_page(key+('preview',),preview)[1]
        self.assign_photo(index,photo)
        self.page_keys[index]=key
        if old is None or old[1]!=key[1]:
            tag=f'page-{index}'
            self.canvas.delete('shade-'+tag)
            self.shadow(self.page_x(index),self.offsets[index],photo.width(),photo.height(),tag)
            self.draw_annotation_icons(index)
        return True

    def visible_pages(self,first,last):
        # Do not materialize off-screen pages on the input path.
        visible=list(range(first,last+1))
        wanted=set(visible)
        self.nearby=[i for i in (last+1, first-1) if 0<=i<len(self.page_sizes)]
        changed=False
        for i in self.page_images.keys()-wanted:
            self.canvas.delete(f'page-{i}')
            self.page_keys.pop(i,None)
            self.page_nodes.pop(i,None)
            self.exact.discard(i)
            del self.page_images[i]
            changed=True
        for i in visible:
            changed=self.show_raster(i) or changed
        if changed:
            self.request_refine()
        return changed

    def request_refine(self):
        self.cancel_timer('refine_job')
        self.refine_job=self.after(60 if self.zooming else 10,self.refine_pages)

    def refine_pages(self):
        self.refine_job=None
        if self.zooming or self.future or not self.doc:return
        index=self.page_at(self.canvas.canvasy(0))
        pending=self.page_images.keys()-self.exact
        if pending:
            i=min(pending,key=lambda k:(abs(index-k),-k))
        else:
            # Preload only if the visible rasters will fit alongside them.
            area=sum(self.page_sizes[j][0]*self.page_sizes[j][1]
                     for j in list(self.page_images)+self.nearby)
            if area*self.scale**2*8>D.PAGE_CACHE_BYTES:return
            i=next((j for j in self.nearby if self.current_key(j) not in self.rasters),None)
            if i is None:return
        key=self.current_key(i)
        if key in self.rasters:
            self.assign_photo(i,self.rasters[key][1])
            self.exact.add(i)
            self.request_refine()
            return
        try:
            if not self.worker:
                self.worker=ProcessPoolExecutor(max_workers=1)
            self.future=self.worker.submit(raster_worker,self.path,i,self.scale,self.night)
        except (OSError,RuntimeError):
            self.nearby.clear()
            self.finish_raster(key,self.generation,None)
            return
        self.poll_job=self.after(15,self.poll_raster,key,self.generation)

    def poll_raster(self,key,generation):
        if not self.future.done():
            self.poll_job=self.after(15,self.poll_raster,key,generation)
            return
        future,self.future=self.future,None
        self.poll_job=None
        try:
            image=future.result()
        except Exception:
            self.nearby.clear()
            image=None
        self.finish_raster(key,generation,image)

    def finish_raster(self,key,generation,image):
        i=key[0]
        if generation==self.generation and self.page_keys.get(i)==key and i not in self.exact:
            if image is None:
                image=raster(self.doc[i],self.scale,self.night)
            self.assign_photo(i,self.cache_page(key,image)[1])
            self.exact.add(i)
        elif (image is not None and generation==self.generation and i in self.nearby
              and self.current_key(i)==key and not self.zooming):
            self.cache_page(key,image)
        self.request_refine()

    def slider(self,axis,*args):
        self.stop_wheel()
        if args[0]!='moveto':
            self.scroll_targets.pop(axis,None)
            getattr(self.canvas,axis+'view')(*args)
            return
        self.scroll_targets[axis]=float(args[1])
        if not self.slider_job:self.slider_job=self.after(8,self.move_slider)

    def move_slider(self):
        self.slider_job=None
        for axis,frac in self.scroll_targets.items():
            getattr(self.canvas,axis+'view_moveto')(frac)
        self.scroll_targets.clear()
        self.render_visible()

    def stop_wheel(self):
        self.cancel_timer('wheel_job')
        self.wheel_goal=None

    def wheel_scroll(self,event):
        if not self.offsets:return 'break'
        current=self.canvas.canvasy(0)
        end=max(0,self.canvas_size[1]-self.canvas.winfo_height())
        start=self.wheel_goal if self.wheel_goal is not None else current
        self.wheel_goal=max(0,min(end,start-event.delta*110/120))
        if not self.wheel_job:
            self.wheel_last=time.perf_counter()-.009
            self.wheel_frame()
        return 'break'

    def wheel_frame(self):
        self.wheel_job=None
        now=time.perf_counter()
        y=self.canvas.canvasy(0)
        remain=self.wheel_goal-y
        fraction=1-math.exp(-(now-self.wheel_last)/.029)
        self.wheel_last=now
        stop=abs(remain)<2 or abs(remain*fraction)<.55
        self.canvas.yview_moveto((self.wheel_goal if stop else y+remain*fraction)/self.canvas_size[1])
        if (self.page_at(self.canvas.canvasy(0)) not in self.page_images or
                self.page_at(self.canvas.canvasy(self.canvas.winfo_height())) not in self.page_images):
            self.render_visible()
        if stop:self.wheel_goal=None
        else:self.wheel_job=self.after(10,self.wheel_frame)

    def wheel_zoom(self,event):
        if self.doc and event.delta and self.start is None:
            self.stop_wheel()
            self.zoom_point=(event.x,event.y)
            self.zoom_factor=max(.5,min(3.,self.scale*self.zoom_factor*1.12**(event.delta/120)))/self.scale
            if not self.zoom_job:self.zoom_job=self.after(12,self.apply_wheel_zoom)
        return 'break'

    def apply_wheel_zoom(self):
        self.zoom_job=None
        factor,self.zoom_factor=self.zoom_factor,1.
        if abs(factor-1)>1e-8:self.zoom(factor,self.zoom_point)
        else:self.request_refine()

    def finish_zoom(self):
        self.zoom_end=None
        self.zooming=False
        self.page_scroll_x(*self.canvas.xview())
        self.render_visible()
        self.request_refine()

    zooming=False
    zoom_end=None

    def zoom(self,factor,point=None):
        if not self.doc or not self.offsets or self.start is not None or self.anchor_drag:return
        c=self.canvas
        x,y=point or (c.winfo_width()//2,c.winfo_height()//2)
        old=self.scale
        scale=max(.5,min(3.,old*factor))
        if math.isclose(old,scale):return
        self.stop_wheel()
        page=self.page_at(c.canvasy(y))
        v=(c.canvasy(y)-self.offsets[page])/old
        u=(c.canvasx(x)-self.page_x(page))/old
        self.scale=scale
        self.zooming=True
        self.cancel_timer('zoom_end')
        self.layout_pages()
        width,height=self.canvas_size
        c.xview_moveto(max(0,self.page_x(page)+u*scale-x)/width)
        c.yview_moveto(max(0,self.offsets[page]+v*scale-y)/height)
        self.hide_annotation_tip()
        self.hover_formula=None
        self.render_visible()
        self.zoom_end=self.after(55,self.finish_zoom)

