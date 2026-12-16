from bisect import bisect_right
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from queue import Empty, Queue
import re
import os
import sqlite3
import subprocess
import sys
import threading
import time
import tempfile
import shutil
if getattr(sys, 'frozen', False):
    sys.path.insert(0, os.path.join(os.path.dirname(sys.executable), 'deps'))
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk

import pymupdf
from PIL import Image, ImageTk


from pathlib import Path

PACKAGE = Path(sys.executable if getattr(sys, "frozen", False) else __file__).parent

from page_text import (column_gutter, line_bounds, ordered_lines, page_body, paragraph_text, readable_math,
                       reading_lines, rebuild_page, select, select_across)
from display_formulas import DisplayFormula, formula_targets, selection_formula_targets, with_equation_number
from reading_tools import (complete_units, join_page_text, lookup_word, single_word, sentence_units)
from library_store import Library
from duplicate_papers import find_duplicates
from sentence_selection import fragments_between, selection_fragment
from desk_widgets import DEFAULT_ACCENT, install_shapes, palette, primary_colors, readable
from justified_text import JustifiedText
from math_text import FormulaText, MathRenderer, FORMULA
from glossary import (GlossaryWindow, cache_source, effective_glossary,
                      prepare_glossary, sentence_terms, term_pattern)
from text_ocr import recognize_text

PROVIDERS = {"memory": "MyMemory", "libre": "LibreTranslate", "baidu": "百度", "youdao": "有道", "aliyun": "阿里云通用", "baiduLlm": "百度大模型", "baiduLlmApi": "百度大模型 · API Key",
             "aliyunPro": "阿里云专业", "youdaoPro": "有道子曰 Pro", "youdaoLite": "有道子曰 Lite",
             "qwen-mt-plus": "Qwen-MT Plus", "qwen-mt-flash": "Qwen-MT Flash", "qwen-mt-lite": "Qwen-MT Lite"}
NOTE_CITATION = re.compile(r'【批注 #(\d+) · 第 \d+ 页】')


def formula_tokens_match(source, result):
    return sorted(FORMULA.findall(source)) == sorted(FORMULA.findall(result))


from tkinter import font
from ui_helpers import Shell, Feedback, tip
from ui_icons import icon
import design_tokens as D

from formula_layer import Layer
from panels import Panels, Cards
from viewport import Viewport
from updates import Updating, data_home
from build_info import VERSION
class Reader(Updating,Viewport,Panels,Layer,Shell,tk.Tk):
    def __init__(self):
        super().__init__()
        self.math_renderer = MathRenderer(self, PACKAGE)
        self.text_ocr_busy = False
        self.annotation_yview = None
        self.annotation_timer = None
        self.annotation_hover = None
        self.box_kind = 'formula'
        self.title(f'PaperDesk · 文献阅读器 v{VERSION}')
        icon = PACKAGE / 'PaperDesk.ico'
        if icon.is_file():
            self.iconbitmap(default=str(icon))
            self.iconbitmap(str(icon))
            if sys.platform == "win32":
                self.bind('<Map>', lambda event: self.after_idle(self.set_native_icon, icon)
                          if event.widget is self else None, add='+')
        self.geometry('1420x870')
        self.minsize(850, 520)
        self.icons={}
        self.full_title=''
        self.label_font=font.Font(self,font=D.BODY)
        self.package=PACKAGE
        self.home=data_dir=data_home(PACKAGE)
        os.makedirs(data_dir, exist_ok=True)
        self.init_revisions(data_dir)
        self.db = sqlite3.connect(os.path.join(data_dir, 'library.sqlite3'))
        self.db.executescript('''CREATE TABLE IF NOT EXISTS papers(path TEXT PRIMARY KEY, note TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS marks(id INTEGER PRIMARY KEY, path TEXT, page INTEGER, x0 REAL, y0 REAL, x1 REAL, y1 REAL, text TEXT, comment TEXT);
            CREATE TABLE IF NOT EXISTS highlights(id INTEGER PRIMARY KEY, path TEXT NOT NULL, boxes TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS highlights_path ON highlights(path);
            CREATE TABLE IF NOT EXISTS mark_number(id INTEGER PRIMARY KEY CHECK(id=1), last_mark INTEGER NOT NULL);
            INSERT OR IGNORE INTO mark_number SELECT 1, COALESCE(MAX(id),0) FROM marks;''')
        self.db.execute('CREATE TABLE IF NOT EXISTS formulas(path TEXT, page INTEGER, x0 REAL, y0 REAL, x1 REAL, y1 REAL, latex TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS translations(provider TEXT, source TEXT, result TEXT, PRIMARY KEY(provider, source))')
        prepare_glossary(self.db)
        self.db.execute("""CREATE TABLE IF NOT EXISTS selection_history(
            path TEXT PRIMARY KEY, current_source TEXT NOT NULL, current_result TEXT NOT NULL,
            previous_source TEXT NOT NULL, previous_result TEXT NOT NULL)""")
        self.store = Library(self.db)
        self.db.execute('CREATE TABLE IF NOT EXISTS reader_settings(key TEXT PRIMARY KEY, value TEXT)')
        setting = self.db.execute("SELECT value FROM reader_settings WHERE key='theme'").fetchone()
        self.appearance = tk.StringVar(value=setting[0] if setting else 'light')
        setting = self.db.execute("SELECT value FROM reader_settings WHERE key='theme-accent'").fetchone()
        self.theme_accent = setting[0] if setting and re.fullmatch(r'#[0-9a-fA-F]{6}', setting[0]) else DEFAULT_ACCENT
        order = self.db.execute("SELECT value FROM reader_settings WHERE key='library-order'").fetchone()
        self.library_order = tk.StringVar(value=order[0] if order else 'name')
        follow = self.db.execute("SELECT value FROM reader_settings WHERE key='follow-translation'").fetchone()
        self.follow_enabled = tk.BooleanVar(value=bool(follow and follow[0] == '1'))
        self.library_drag = None
        self.duplicate_busy = False
        self.multi_fragments = {}
        self.base_fragment = None
        self.selection_boxes = []
        self.follow_position = None
        self.follow_drag = None
        self.ctrl_drag = False
        self.pending_translation = None
        self.translation_selection = None
        self.translation_matches_selection = False
        self.selection_revision = 0
        self.glossary_revision = 0
        self.selection_translation_settings = None
        self.saved_result = ""
        self.translation_timer = None
        self.selection_context = []
        self.selection_regions = {}
        self.selection_cross_page = False
        self.selection_style = tk.StringVar(value='underline')
        setting = self.db.execute("SELECT value FROM reader_settings WHERE key='selection-style'").fetchone()
        if setting and setting[0] == 'highlight':
            self.selection_style.set('highlight')
        self.highlight_cache = OrderedDict()
        self.selection_photos = {'selection': [], 'multi-selection': [], 'saved-highlight': []}
        self.saved_highlights = {}
        self.preview_boxes = None
        self.formulas_to_detect = {}
        self.formula_request = None
        self.formula_future = None
        self.formula_pool = None
        self.review_items = []
        self.review_index = None
        self.review_path = None
        self.glossary_window = None
        self.editing_formulas = False
        self.formulas_by_page = {}
        self.mark_editor_target = None
        self.mark_editor_initial = ''
        self.provider = 'memory'
        self.provider_requests = Queue()
        self.background_updates = Queue()
        self.doc = None
        self.path = None
        self.page = 0
        self.scale = 1.5
        self.start = None
        self.offsets = []
        self.page_images = {}
        self.init_viewport()
        self.page_lines = {}
        self.page_layouts = {}
        self.viewport_job = None
        self.drag_scroll_job = None
        self.drag_preview_job = None
        self.translation_busy = False
        self.selected = ''
        self.configure_style()
        self.build()
        self.protocol('WM_DELETE_WINDOW',self.request_close)
        self.configure_style()
        self.library_items = {}
        self.refresh_library()
        threading.Thread(target=self.read_provider_requests, daemon=True).start()
        self.background_job = self.after(20, self.apply_background_updates)
        self.after_idle(self.refresh_provider)
        self.after_idle(self.update_startup)

    def request_close(self):
        if self.review_items and not messagebox.askyesno('公式尚未保存','放弃当前公式校对并退出？',parent=self):
            return
        if self.may_discard_mark_draft():
            self.destroy()

    def destroy(self):
        if not self.flush_note():return
        self.close_viewport()
        self.stop_marquee()
        self.revision_store.close()
        self.provider_requests.put(None)
        self.after_cancel(self.background_job)
        if self.glossary_window is not None:
            self.glossary_window.cancel_scan()
        if self.formula_pool is not None:
            self.formula_pool.shutdown(wait=False, cancel_futures=True)
        super().destroy()
        if self.doc is not None:
            self.doc.close()
        self.db.close()

    def apply_background_updates(self):
        self.background_job = self.after(20, self.apply_background_updates)
        for _ in range(32):
            try:
                callback, args = self.background_updates.get_nowait()
            except Empty:
                break
            callback(*args)

    def set_native_icon(self, path):
        """Use the packaged icon on the decorated Windows wrapper at both sizes."""
        import ctypes
        from ctypes import wintypes

        windows = ctypes.WinDLL('user32')
        windows.LoadImageW.argtypes = (wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT)
        windows.LoadImageW.restype = wintypes.HANDLE
        windows.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        windows.SendMessageW.restype = wintypes.LPARAM
        wrapper = int(self.wm_frame(), 0)
        for kind, width, height in ((0, 49, 50), (1, 11, 12)):
            icon = windows.LoadImageW(None, str(path), 1, windows.GetSystemMetrics(width),
                                      windows.GetSystemMetrics(height), 0x10)
            if icon:
                windows.SendMessageW(wrapper, 0x80, kind, icon)

    def configure_style(self):
        dark = self.appearance.get() == 'dark'
        paper, surface, field, ink, muted, border, accent, hover = palette(dark, self.theme_accent)
        _, primary_ink = primary_colors(accent, dark)
        self.day_selection = readable(self.theme_accent, (D.WHITE,), D.BLACK, 3.4)
        self.selection_color = self.day_selection
        self.t=D.theme(dark)
        self.accent=accent
        canvas = self.t.canvas
        self.configure(bg=paper)
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('.', background=paper, foreground=ink, bordercolor=border,
                        lightcolor=paper, darkcolor=paper, focuscolor=border, font=D.BODY)
        style.configure('TButton', width=0, padding=(D.PAD, D.TIGHT), background=paper, foreground=ink, bordercolor=border)
        style.map('TButton', background=[('active', paper), ('pressed', paper)])
        style.configure('Accent.TButton', background=paper, foreground=primary_ink,
                        bordercolor=accent, font=D.BOLD)
        style.map('Accent.TButton', background=[('active', paper)],
                  foreground=[('active', primary_ink), ('pressed', primary_ink), ('disabled', primary_ink)])
        style.configure('TLabel', background=paper, foreground=ink)
        style.configure('Section.TLabel', foreground=accent, font=D.HEAD)
        style.configure('Toolbar.TMenubutton', width=0, padding=(D.INSET, D.TIGHT), background=paper, borderwidth=0, relief='flat')
        style.configure('Muted.TLabel', foreground=muted)
        style.configure('TNotebook', borderwidth=0, background=paper, lightcolor=paper, darkcolor=paper, bordercolor=paper, tabmargins=(0, 0, 0, 0))
        style.configure('TNotebook.Tab', padding=(D.MEDIUM, D.XS), background=paper, foreground=muted, borderwidth=0)
        style.map('TNotebook.Tab', background=[('selected', surface)], foreground=[('selected', ink)])
        style.configure('Treeview', fieldbackground=surface, background=surface, foreground=ink, rowheight=25, borderwidth=0, relief='flat', lightcolor=surface, darkcolor=surface, bordercolor=surface)
        style.map('Treeview', background=[('selected', hover)], foreground=[('selected', ink)])
        if hasattr(self, 'library'):
            self.library.tag_configure('drop-ready', background=hover)
        style.configure('TCombobox', fieldbackground=surface, selectbackground=surface, selectforeground=ink,
                        bordercolor=surface, lightcolor=surface, darkcolor=surface, arrowcolor=ink)
        style.configure('TCheckbutton', indicatorbackground=surface, indicatorforeground=ink)
        style.map('TCheckbutton', indicatorbackground=[('selected', accent), ('!selected', surface)],
                  indicatorforeground=[('selected', paper), ('!selected', ink)])
        style.configure('Follow.TFrame', background=paper, bordercolor=border, lightcolor=border, darkcolor=border)
        style.map('TCombobox', fieldbackground=[('readonly', surface)], foreground=[('readonly', ink)])
        style.configure('TEntry', fieldbackground=field, insertcolor=ink,
                        selectbackground=hover, selectforeground=ink)
        for option, value in (('background', surface), ('foreground', ink),
                              ('selectBackground', hover), ('selectForeground', ink)):
            self.option_add(f'*TCombobox*Listbox.{option}', value)
        style.configure('Horizontal.TProgressbar', background=accent, troughcolor=border, thickness=10)
        install_shapes(self, style, dark, surface, field, accent, hover)
        self.stop_marquee()
        self.chrome(style)
        if hasattr(self, 'library_marker'):
            self.library_marker.configure(bg=accent)
        for widget in self.all_widgets(self):
            if isinstance(widget, tk.Text):
                widget.configure(bg=field, fg=ink, insertbackground=ink, selectbackground=hover, selectforeground=ink)
                if isinstance(widget, FormulaText):
                    widget.recolor()
            elif isinstance(widget, tk.Listbox):
                widget.configure(bg=surface, fg=ink, selectbackground=hover, selectforeground=ink)
            elif isinstance(widget, tk.Menu):
                widget.configure(bg=surface, fg=ink, activebackground=hover, activeforeground=ink)
            elif isinstance(widget, ttk.Combobox):
                popup = f'{widget}.popdown.f.l'
                if self.tk.call('winfo', 'exists', popup):
                    self.tk.call(popup, 'configure', '-background', surface, '-foreground', ink,
                                 '-selectbackground', hover, '-selectforeground', ink)
            elif isinstance(widget, tk.Canvas):
                widget.configure(bg=canvas if widget is getattr(self,'canvas',None) else paper)
        if hasattr(self, 'canvas'):
            self.sync_paper()
            self.top_rule.configure(bg=self.t.border)
            self.mode_style()
            citation_ink = readable(self.theme_accent, (field,), ink, 5.5)
            self.note.tag_configure('citation', foreground=citation_ink, underline=True,
                                    font=D.BOLD)
            self.preview.tag_configure('citation', foreground=citation_ink, font=D.BOLD)
            for field in (self.note,self.preview):
                field.tag_configure('block',lmargin1=D.GUTTER,lmargin2=D.GUTTER,background=self.t.selected,spacing1=D.TIGHT,spacing3=D.TIGHT)
                field.schedule_justify(reset=True)
            self.annotations.schedule()
            self.equations.schedule()
            for item in self.canvas.find_withtag('selection') + self.canvas.find_withtag('multi-selection'):
                kind = self.canvas.type(item)
                if kind in ('line', 'rectangle'):
                    self.canvas.itemconfigure(item, **{('fill' if kind == 'line' else 'outline'): self.selection_color})

    def all_widgets(self, parent):
        for child in parent.winfo_children():
            yield child
            yield from self.all_widgets(child)

    def change_theme(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reader_settings VALUES('theme',?)", (self.appearance.get(),))
        self.configure_style()

    def choose_theme_color(self):
        _, color = colorchooser.askcolor(color=self.theme_accent, title='自定义主题色', parent=self)
        if color:
            self.set_theme_color(color)

    def set_theme_color(self, color):
        self.theme_accent = color.lower()
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reader_settings VALUES('theme-accent',?)",
                            (self.theme_accent,))
        self.configure_style()

    def change_selection_style(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reader_settings VALUES('selection-style',?)",
                            (self.selection_style.get(),))
        self.draw_text_selection()
        self.draw_multi_selection()

    def build(self):
        bar = ttk.Frame(self, padding=(D.CONTROL, D.INSET))
        bar.pack(fill='x')
        self.top_rule=tk.Frame(self,height=1,bg=self.t.border)
        self.top_rule.pack(fill='x')
        self.icon_buttons={}
        self.switches={}
        for side,align in [('L','left'),('R','right')]:
            btn=ttk.Button(bar,style='Ghost.TButton',command=lambda key=side:self.toggle(key))
            btn.pack(side=align)
            self.switches[side]=btn
            tip(btn,lambda e,b=btn:b.hint)
        ttk.Label(bar, text='PaperDesk', style='Section.TLabel', font=D.BRAND).pack(side='left', padx=(D.TIGHT, D.GUTTER))
        file_menu = tk.Menu(bar, tearoff=False)
        for label, action in [('添加文献', self.add), ('另存修复版', self.save_as), ('带备份替换', self.replace_pdf)]:
            file_menu.add_command(label=label, command=action)
        files = ttk.Menubutton(bar, text='文件', menu=file_menu, style='Toolbar.TMenubutton')
        files.pack(side='left')
        theme_menu = tk.Menu(bar, tearoff=False)
        for mode, label in [('light', '浅色'), ('dark', '深色')]:
            theme_menu.add_radiobutton(label=label, variable=self.appearance, value=mode, command=self.change_theme)
        theme_menu.add_separator()
        theme_menu.add_checkbutton(label='深色模式下调暗 PDF',variable=self.night_enabled,command=self.set_night_paper)
        theme_menu.add_command(label='自定义主题色…', command=self.choose_theme_color)
        theme_menu.add_command(label='恢复默认蓝色', command=lambda: self.set_theme_color(DEFAULT_ACCENT))
        theme_menu.add_separator()
        selection_menu = tk.Menu(theme_menu, tearoff=False)
        for mode, label in [('underline', '下划线'), ('highlight', '淡黄色高亮')]:
            selection_menu.add_radiobutton(label=label, variable=self.selection_style, value=mode,
                                           command=self.change_selection_style)
        theme_menu.add_cascade(label='划线显示', menu=selection_menu)
        ttk.Menubutton(bar, text='外观', menu=theme_menu, style='Toolbar.TMenubutton').pack(side='left', padx=D.XS)
        settings = tk.Menu(bar, tearoff=False)
        settings.add_command(label='检查更新…',command=lambda:self.check_update(True))
        settings.add_separator()
        engines = tk.Menu(settings, tearoff=False)
        self.provider_label = tk.StringVar(value=PROVIDERS['memory'])
        for label in PROVIDERS.values():
            engines.add_radiobutton(label=label, value=label, variable=self.provider_label,
                                    command=self.choose_provider)
        settings.add_cascade(label='翻译引擎', menu=engines)
        settings.add_command(label='查看共享额度', command=self.show_quota)
        settings.add_command(label='翻译服务设置', command=self.translation_settings)
        ttk.Menubutton(bar, text='设置', menu=settings, style='Toolbar.TMenubutton').pack(side='left', padx=(0, D.XS))
        ttk.Button(bar, text='术语库', style='Ghost.TButton', command=self.open_glossary).pack(side='left', padx=D.HAIRLINE)
        for btn in bar.winfo_children():
            if isinstance(btn,ttk.Menubutton):
                btn.configure(compound='right')
                self.icon_buttons[btn]='down'
        ttk.Separator(bar,orient='vertical').pack(side='left',fill='y',padx=D.PAD,pady=D.XS)
        self.document_title=ttk.Label(bar,width=1,style='Muted.TLabel')
        self.document_title.pack(side='left',fill='x',expand=True,padx=D.GAP)
        self.document_title.bind('<Configure>',self.fit_title)
        tip(self.document_title,lambda e:self.full_title)
        footer=ttk.Frame(self,padding=(D.SECTION,D.XS))
        self.status=Feedback(footer,style='Muted.TLabel')
        self.status.pack(fill='x')
        self.body = ttk.Panedwindow(self, orient='horizontal')
        self.body.pack(fill='both', expand=True, padx=D.PAD)
        left = ttk.Frame(self.body, padding=(D.TIGHT, D.GAP, D.XS, D.XS))
        center = ttk.Frame(self.body, padding=(D.TIGHT, 0))
        right = ttk.Frame(self.body, padding=(D.COMPACT, D.TIGHT, D.TIGHT, D.TIGHT))
        self.sides={'L':left,'R':right}
        self.widths={'L':200,'R':380}
        self.status.config(text='添加 PDF 开始阅读')
        self.body.add(left, weight=0)
        self.body.add(center, weight=6)
        self.body.add(right, weight=4)
        self.after_idle(self.place_main_panes)
        ttk.Label(left, text='文献库', style='Section.TLabel').pack(anchor='w', pady=(0, D.GAP))
        library_tools = ttk.Frame(left)
        library_tools.pack(fill='x', pady=(0, D.PAD))
        ttk.Button(library_tools, text='PDF',compound='left',image=icon(self,'add',D.WHITE,gap=D.GAP), command=self.add, style='Accent.TButton').pack(side='left')
        library_menu = tk.Menu(library_tools, tearoff=False)
        self.library_actions(library_menu)
        order_menu = tk.Menu(library_menu, tearoff=False)
        for choice, caption in [('name','名称升序'), ('name-desc','名称降序'), ('recent','最近添加'), ('manual','手动顺序')]:
            order_menu.add_radiobutton(label=caption, value=choice, variable=self.library_order, command=self.change_library_order)
        library_menu.add_cascade(label='排序', menu=order_menu)
        organize=ttk.Menubutton(library_tools,text='整理',menu=library_menu,style='Organize.TMenubutton',compound='right')
        organize.pack(side='left',padx=D.GAP)
        self.icon_buttons[organize]='down'
        tree_area = ttk.Frame(left)
        tree_area.pack(fill='both', expand=True)
        self.library = ttk.Treeview(tree_area, show='tree', selectmode='browse', height=14)
        self.library.column('#0', width=176, minwidth=72)
        self.library.bind('<Enter>',self.library_hover)
        self.library.bind('<Motion>',self.library_hover)
        self.library.bind('<Leave>',self.library_hover)
        tree_scroll = ttk.Scrollbar(tree_area, orient='vertical', command=self.library.yview)
        self.library.configure(yscrollcommand=lambda first, last:
                               self.place_scrollbar(tree_scroll, self.library, first, last))
        self.library.pack(side='left', fill='both', expand=True)
        self.stripe=tk.Frame(self.library)
        self.library.bind('<Configure>',self.resize_library)
        for seq in ('<ButtonPress>', '<MouseWheel>', '<Unmap>'):
            self.library.bind(seq,lambda e:self.stop_marquee(),'+')
        tip(self.library,lambda e:self.names.get(self.library.identify_row(e.y),('',))[0],delay=2400)
        self.library.bind('<Double-Button-1>', self.open_selected)
        self.library.bind('<Return>', self.open_selected)
        self.library.bind('<Button-3>', self.library_context)
        self.library_popup = tk.Menu(self.library, tearoff=False)
        self.library_marker = tk.Frame(self.library, height=2)
        self.library_drop_row = None
        self.library.bind('<ButtonPress-1>', self.start_library_drag)
        self.library.bind('<B1-Motion>', self.move_library_drag)
        self.library.bind('<ButtonRelease-1>', self.drop_library_drag)
        navigation = ttk.Frame(center)
        navigation.pack(side='bottom', fill='x', pady=(D.XS, D.MICRO))
        page_tools = ttk.Frame(navigation)
        ocr_tools = ttk.Frame(navigation)
        navigation.columnconfigure(0, weight=1)
        page_tools.grid(row=0, column=0, sticky='w')
        ocr_tools.grid(row=0, column=1, sticky='e')
        def tool(name,title,command):
            btn=ttk.Button(page_tools,style='Ghost.TButton',command=command)
            btn.pack(side='left')
            self.icon_buttons[btn]=name
            tip(btn,title)
        tool('left','上一页',lambda:self.turn(-1))
        self.page_status=ttk.Label(page_tools,font=D.NUM)
        self.page_status.configure(cursor='hand2')
        self.page_status.bind('<Button-1>',self.goto_input)
        tip(self.page_status,'输入页码，回车跳转')
        self.page_status.pack(side='left')
        tool('right','下一页',lambda:self.turn(1))
        ttk.Separator(page_tools,orient='vertical').pack(side='left',fill='y',padx=D.TIGHT,pady=D.COMPACT)
        tool('minus','缩小',lambda:self.zoom(1/1.12))
        self.zoom_label=ttk.Label(page_tools,font=D.NUM,width=5,anchor='center')
        self.zoom_label.pack(side='left')
        tool('add','放大',lambda:self.zoom(1.12))
        self.modes={}
        for kind,label,cmd in [('text','框选文字',self.start_text_box),('formula','框选公式',self.start_formula)]:
            button=ttk.Button(ocr_tools,text=label,style='Toggle.TButton',command=cmd)
            button.pack(side='left')
            self.modes[kind]=button
        ttk.Separator(ocr_tools,orient='vertical').pack(side='left',fill='y',padx=D.XS,pady=D.XS)
        ttk.Button(ocr_tools, text='全文行内公式', style='Secondary.TButton',
                   command=lambda: self.recognize_formulas(kind='inline')).pack(side='left', padx=D.MICRO)
        ttk.Button(ocr_tools, text='全文编号公式', style='Secondary.TButton',
                   command=lambda: self.recognize_formulas(kind='numbered')).pack(side='left', padx=D.MICRO)

        def fit_toolbar(event):
            narrow=event.width<self.px(395)
            for btn,full,short in zip([b for b in ocr_tools.winfo_children() if isinstance(b,ttk.Button)],
                    ('框选文字','框选公式','全文行内公式','全文编号公式'),('文字','公式','全文行内','全文编号')):
                label=short if narrow else full
                if btn.cget('text')!=label:btn.configure(text=label)
            compact = event.width < page_tools.winfo_reqwidth()+ocr_tools.winfo_reqwidth()+8
            position = ocr_tools.grid_info()
            row = 1 if compact else 0
            if int(position.get('row', 0)) != row:
                ocr_tools.grid(row=row, column=0 if compact else 1,
                               columnspan=2 if compact else 1, sticky='e', pady=(D.TIGHT,0) if compact else 0)

        navigation.bind('<Configure>', fit_toolbar)
        self.ocr_panel = ttk.Frame(center, padding=(D.MICRO, D.XS))
        self.ocr_label = ttk.Label(self.ocr_panel, text='', style='Section.TLabel')
        self.ocr_label.pack(side='left', padx=(0,D.GAP))
        self.ocr_progress = ttk.Progressbar(self.ocr_panel, mode='determinate')
        self.ocr_progress.pack(side='left', fill='x', expand=True, padx=D.XS)
        ttk.Button(self.ocr_panel, text='停止', command=self.cancel_ocr).pack(side='right', padx=(D.GAP,0))
        self.canvas = tk.Canvas(center, bg=self.t.canvas, highlightthickness=0)
        vs = ttk.Scrollbar(center, orient='vertical', command=lambda *args:self.slider('y',*args))
        hs = ttk.Scrollbar(center, orient='horizontal', command=lambda *args:self.slider('x',*args))
        self.canvas.configure(yscrollcommand=lambda first, last: self.scroll_changed(vs, first, last), xscrollcommand=self.page_scroll_x)
        self.page_vertical = vs
        self.page_horizontal = hs
        self.canvas.pack(fill='both', expand=True)
        self.box_mode = tk.BooleanVar(value=False)
        self.init_layer(ocr_tools)
        self.rects={}
        self.canvas.bind('<ButtonPress-1>', self.down)
        self.canvas.bind('<B1-Motion>', self.drag)
        self.canvas.bind('<ButtonRelease-1>', self.up)
        self.canvas.bind('<Control-ButtonPress-1>', self.start_ctrl_drag)
        self.canvas.bind('<<Copy>>', self.copy_page_selection)
        self.canvas.bind('<MouseWheel>', self.wheel_scroll)
        self.canvas.bind('<Control-MouseWheel>', self.wheel_zoom)
        self.canvas.bind('<ButtonPress-2>', lambda e: self.canvas.scan_mark(e.x, e.y))
        self.canvas.bind('<B2-Motion>', lambda e: self.canvas.scan_dragto(e.x, e.y, gain=1))
        self.canvas.bind('<Motion>', self.annotation_motion)
        self.canvas.bind('<Leave>', self.hide_annotation_tip)
        self.canvas.bind('<Button-3>', self.annotation_context)
        self.annotation_menu = tk.Menu(self.canvas, tearoff=False)
        self.canvas.bind('<Configure>', self.resize_canvas)
        self.bind('<Escape>', self.clear_selection)
        self.bind('<Control-o>', lambda event: self.add())
        self.bind('<Control-m>', lambda event: self.mark())

        panels = ttk.Notebook(right)
        self.panels = panels
        panels.pack(fill='both', expand=True)
        translation = ttk.Frame(panels, padding=(D.XS, D.INSET, D.TIGHT, D.TIGHT))
        notes = ttk.Frame(panels, padding=(D.XS, D.INSET, D.TIGHT, D.TIGHT))
        self.notes_panel = notes
        panels.add(translation, text='翻译')
        panels.add(notes, text='笔记 / 批注')
        options = ttk.Frame(translation)
        options.pack(fill='x', pady=(0, D.COMPACT))
        self.follow_button = ttk.Button(options, width=10, style='Secondary.TButton', command=self.switch_follow)
        self.follow_button.pack(side='left')
        self.update_follow_button()
        reset_follow = ttk.Button(options, text='重置小窗', style='Secondary.TButton', command=self.reset_follow_position)
        reset_follow.pack(side='left', padx=(D.XS, 0))
        self.quota_label = ttk.Label(options, text='读取额度…', style='Muted.TLabel', anchor='e',
                                     justify='right', cursor='hand2')
        self.quota_label.pack(side='right', fill='x', expand=True, padx=(D.GAP, 0))
        self.quota_label.bind('<Button-1>', lambda event: self.show_quota())
        options.bind('<Configure>', lambda event: self.quota_label.config(
            wraplength=max(36, event.width - self.follow_button.winfo_reqwidth() - reset_follow.winfo_reqwidth() - 10)))
        self.formula_prompt = ttk.Button(translation, text='', command=self.detect_selected_formulas)
        panes = ttk.Panedwindow(translation, orient='vertical')
        self.translation_actions = panes
        panes.pack(fill='both', expand=True)
        current = ttk.Frame(panes)
        panes.add(current, weight=2)
        current_columns = ttk.Panedwindow(current, orient='horizontal')
        current_columns.pack(fill='both', expand=True)
        source = ttk.Frame(current_columns, padding=(0, D.MICRO, 0, D.MICRO))
        target = ttk.Frame(current_columns, padding=(D.MICRO, D.MICRO, 0, 0))
        current_columns.add(source, weight=1)
        current_columns.add(target, weight=1)
        source_header = ttk.Frame(source)
        source_header.pack(fill='x', pady=(0, D.TIGHT))
        ttk.Label(source_header, text='本次 · 选区原文', style='Section.TLabel').pack(side='left')
        ttk.Button(source_header, text='复制', command=self.copy, style='Secondary.TButton').pack(side='right')
        self.extract = self.text_panel(source, 7, math=True)
        target_header = ttk.Frame(target)
        target_header.pack(fill='x', pady=(0, D.TIGHT))
        ttk.Label(target_header, text='本次 · 译文', style='Section.TLabel').pack(side='left')
        ttk.Button(target_header, text='英译中', command=lambda: self.translate(manual=True), style='Accent.TButton').pack(side='right')
        self.auto_translate = tk.BooleanVar(value=True)
        ttk.Checkbutton(target_header, text='自动', variable=self.auto_translate).pack(side='right', padx=D.XS)
        self.translation = self.text_panel(target, 7, math=True)
        self.history_comparison = ttk.Frame(panes, padding=(0, D.MICRO, 0, 0))
        header = ttk.Frame(self.history_comparison)
        header.pack(fill='x')
        ttk.Label(header, text='上次选区与译文', style='Section.TLabel').pack(side='left')
        history_columns = ttk.Panedwindow(self.history_comparison, orient='horizontal')
        history_columns.pack(fill='both', expand=True)
        previous_source = ttk.Frame(history_columns)
        previous_result = ttk.Frame(history_columns, padding=(D.MICRO, 0, 0, 0))
        history_columns.add(previous_source, weight=1)
        history_columns.add(previous_result, weight=1)
        ttk.Label(previous_source, text='选区原文', style='Muted.TLabel').pack(anchor='w')
        ttk.Label(previous_result, text='译文', style='Muted.TLabel').pack(anchor='w')
        self.previous_extract = self.text_panel(previous_source, 5, math=True)
        self.previous_translation = self.text_panel(previous_result, 5, math=True)
        self.follow_panel = ttk.Frame(self, style='Follow.TFrame', relief='solid', borderwidth=1, padding=D.COMPACT)
        follow_header = ttk.Frame(self.follow_panel)
        follow_header.pack(fill='x')
        grip = ttk.Label(follow_header, text='跟随译文', style='Section.TLabel', cursor='fleur')
        grip.pack(side='left', expand=True, fill='x')
        grip.bind('<ButtonPress-1>', self.start_follow_drag)
        grip.bind('<B1-Motion>', self.move_follow)
        ttk.Button(follow_header, text='关闭', style='Secondary.TButton', command=self.disable_follow).pack(side='right')
        self.follow_translation = self.text_panel(self.follow_panel, 5, math=True)
        self.follow_translation.configure(state='disabled')
        note_panes = ttk.Panedwindow(notes, orient='vertical')
        note_panes.pack(fill='both', expand=True)
        note_area = ttk.Frame(note_panes)
        mark_area = ttk.Frame(note_panes)
        note_panes.add(note_area, weight=1)
        note_panes.add(mark_area, weight=2)
        note_header = ttk.Frame(note_area)
        note_header.pack(fill='x', pady=(0, D.TIGHT))
        ttk.Label(note_header, text='阅读笔记', style='Section.TLabel').pack(side='left')
        self.setup_notes(note_panes,note_header,note_area)
        mark_header = ttk.Frame(mark_area)
        mark_header.pack(fill='x', pady=(D.INSET, D.XS))
        ttk.Label(mark_header, text='批注', style='Section.TLabel').pack(side='left')
        add_mark=ttk.Button(mark_header,text='添加',compound='left',command=self.mark,style='Secondary.TButton')
        add_mark.pack(side='right')
        self.icon_buttons[add_mark]='add'
        self.annotations=Cards(mark_area,self)
        self.mark_editor = ttk.Frame(mark_area, padding=(0, D.COMPACT, 0, 0))
        self.mark_editor_source = self.text_panel(self.mark_editor, 2, math=True, expand=False)
        self.mark_editor_source.configure(state='disabled')
        mark_actions = ttk.Frame(self.mark_editor)
        mark_actions.pack(side='bottom', fill='x', pady=(D.TIGHT, 0))
        ttk.Button(mark_actions, text='保存批注', style='Accent.TButton', command=self.save_mark).pack(side='left')
        ttk.Button(mark_actions, text='收起', command=self.close_mark_editor).pack(side='right')
        self.mark_comment = self.text_panel(self.mark_editor, 4)
        self.mark_comment.bind('<Control-Return>', self.save_mark)
        formulas = ttk.Frame(panels, padding=(D.XS, D.INSET, D.TIGHT, D.TIGHT))
        panels.add(formulas, text='公式')
        self.formula_panel = formulas
        panels.bind('<<NotebookTabChanged>>', lambda event: self.draw_formula_highlights())
        self.review_area = ttk.Frame(formulas)
        self.review_status = ttk.Label(self.review_area, text='', style='Section.TLabel')
        self.review_status.pack(fill='x')
        self.review_list = tk.Listbox(self.review_area, height=4, width=18, exportselection=False)
        self.review_list.pack(fill='x')
        self.review_list.bind('<<ListboxSelect>>', self.load_review)
        self.review_value = tk.StringVar()
        self.review_value.trace_add('write', self.review_changed)
        self.review_preview = ttk.Label(self.review_area, font=D.MATH_FONT, wraplength=210)
        self.review_preview.pack(fill='x', pady=D.XS)
        self.review_area.bind('<Configure>', lambda event: self.review_preview.config(wraplength=max(120, event.width-8)))
        self.review_entry = ttk.Entry(self.review_area, textvariable=self.review_value, width=16)
        self.review_entry.pack(fill='x')
        review_actions = ttk.Frame(self.review_area)
        review_actions.pack(fill='x', pady=D.COMPACT)
        ttk.Button(review_actions, text='保存', command=self.save_review, style='Accent.TButton').pack(side='left')
        self.review_secondary = ttk.Button(review_actions, text='跳过', command=self.skip_review)
        self.review_secondary.pack(side='left', padx=D.TIGHT)
        ttk.Button(review_actions, text='退出', command=self.close_review).pack(side='right')
        edits_header = ttk.Frame(formulas)
        self.edits_header = edits_header
        edits_header.pack(fill='x', pady=(D.PAD, D.XS))
        self.setup_formulas(edits_header,formulas)
        self.ocr_busy = False

    def place_main_panes(self):
        width = self.body.winfo_width()
        if width < 500:
            self.after(50, self.place_main_panes)
            return
        if len(self.body.panes())!=3:return
        self.body.sashpos(0, max(150, min(200, round(width*.14))))
        self.body.sashpos(1, round(width*.68))

    def text_panel(self, parent, rows, math=False, expand=True):
        host = ttk.Frame(parent)
        host.pack(fill='both' if expand else 'x', expand=expand)
        factory = (lambda **options: FormulaText(host, self.math_renderer, **options)) if math else (
            lambda **options: JustifiedText(host, **options))
        field = factory(height=rows, width=18, relief='flat', borderwidth=0,
                        highlightthickness=0, wrap='word', padx=D.INSET, pady=D.GAP,
                        font=D.BODY, spacing2=D.TIGHT)
        scrollbar = ttk.Scrollbar(host, orient='vertical', command=field.yview)
        def scroll_changed(first, last):
            self.place_scrollbar(scrollbar, field, first, last)
            if hasattr(field,'bars'):self.after_idle(self.quote_bars,field)
            field.schedule_justify()

        field.configure(yscrollcommand=scroll_changed)
        field.pack(side='left', fill='both', expand=True)
        return field

    def page_scroll_x(self, first, last):
        bar = self.page_horizontal
        bar.set(first, last)
        if self.zooming:
            self.schedule_render()
            return
        if float(last) - float(first) >= .9999:
            if bar.winfo_manager():
                bar.pack_forget()
        elif not bar.winfo_manager():
            bar.pack(side='bottom', fill='x', before=self.canvas)
        self.schedule_render()

    def place_scrollbar(self, bar, viewport, first, last):
        bar.set(first, last)
        if viewport is self.library:
            view=(first,last)
            if view != getattr(self,'library_view',None):
                self.stop_marquee()
                self.hover_row=None
                self.library_view=view
            self.fit_library()
        if float(last) - float(first) >= .9999:
            if bar.winfo_manager():
                bar.pack_forget()
        elif not bar.winfo_manager():
            bar.pack(side='right', fill='y', before=viewport)

    def start_formula(self):
        if self.doc and not self.ocr_busy:
            self.box_kind = 'formula'
            self.box_mode.set(True)
            self.canvas.configure(cursor='crosshair')
            self.status.configure(text='框住整条公式，松开即识别。Esc 取消。')

    def start_text_box(self):
        if self.doc and not self.text_ocr_busy:
            self.box_kind = 'text'
            self.box_mode.set(True)
            self.canvas.configure(cursor='crosshair')
            self.status.config(text='框住要识别的文字，松开即开始 OCR。Esc 取消。')

    def text_box_ocr(self):
        if self.text_ocr_busy or self.rect.is_empty:
            return
        current = self.doc[self.page]
        region = (self.rect & current.rect) * current.derotation_matrix
        if region.is_empty:
            return
        scale = min(4, 3750/max(region.width,region.height))
        pixmap = current.get_pixmap(matrix=pymupdf.Matrix(scale,scale), clip=region)
        image = pixmap.tobytes('png')
        gutter = column_gutter(current,self.get_lines(self.page))
        crop_gutter = gutter*scale-pixmap.x if gutter is not None and region.x0<gutter<region.x1 else None
        path = self.path
        page_index = self.page
        selection = pymupdf.Rect(self.rect)
        self.text_ocr_busy = True
        self.selection_context = []
        self.hide_formula_prompt()
        self.status.config(text='正在识别框选文字…')
        def run():
            try:
                self.after(0, self.text_ocr_finished, path, page_index, selection,
                           recognize_text(PACKAGE, image, crop_gutter))
            except Exception as error:
                self.after(0, self.text_ocr_finished, path, page_index, selection, '', str(error))
        threading.Thread(target=run, daemon=True).start()

    def text_ocr_finished(self, path, page_index, selection, text, error=None):
        self.text_ocr_busy = False
        if self.path != path or self.selected:
            return
        if error or not text:
            self.status.config(text=error or '框内没有识别到文字')
            return
        self.multi_fragments.clear()
        self.selection_page = page_index
        self.rect = selection
        self.selection_regions = {page_index: selection}
        self.selection_boxes = [(page_index, selection)]
        self.base_fragment = None
        self.selection_cross_page = False
        self.selected = text
        self.selection_context = [text]
        self.status.config(text='框内文字已识别')
        self.schedule_translation()

    def finish_formula_mode(self):
        if self.box_mode.get():
            self.box_mode.set(False)
            self.start = None
            self.cancel_drag_preview()
            self.canvas.configure(cursor='')
            self.status.configure(text='')

    def bridge(self, *args, value=None):
        result = subprocess.run([str(PACKAGE / 'translate.exe'), *args], input=value, capture_output=True,
                                encoding='utf-8', timeout=120, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or '翻译桥接未能启动。')
        return result.stdout.strip()

    def show_quota(self):
        self.provider_requests.put((('--quota',), None))

    def show_quota_result(self, result, error):
        if error:
            messagebox.showerror('读取额度失败', error, parent=self)
        else:
            messagebox.showinfo('RevisionDesk 共享额度', result, parent=self)

    def refresh_provider(self, *args, on_ready=None):
        self.provider_requests.put((args, on_ready))

    def read_provider_requests(self):
        while (request := self.provider_requests.get()) is not None:
            args, on_ready = request
            if args == ('--quota',):
                try:
                    result = self.bridge(*args)
                    self.background_updates.put((self.show_quota_result, (result, '')))
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    self.background_updates.put((self.show_quota_result, ('', str(error))))
                continue
            try:
                code, quota = self.bridge(*(args or ('--state',))).split('\t', 1)
                if code not in PROVIDERS:
                    raise ValueError('未知的翻译服务')
                self.background_updates.put((self.show_provider_state, (code, quota, '', bool(args), on_ready)))
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                self.background_updates.put((self.show_provider_state, (None, '', str(error), bool(args), on_ready)))

    def show_provider_state(self, code, quota, error, show_error, on_ready):
        if code is not None:
            self.provider = code
            self.provider_label.set(PROVIDERS[code])
            self.quota_label.config(text=quota)
        else:
            self.provider_label.set(PROVIDERS.get(self.provider, ''))
            self.quota_label.config(text='额度读取失败')
            if show_error:
                messagebox.showerror('翻译设置失败', error, parent=self)
        if on_ready:
            on_ready()

    def choose_provider(self, event=None):
        code = next(code for code, label in PROVIDERS.items() if label == self.provider_label.get())
        self.refresh_provider('--set-provider', code)

    def open_glossary(self):
        if self.glossary_window is None or not self.glossary_window.winfo_exists():
            self.glossary_window = GlossaryWindow(self, PACKAGE / 'dictionary.sqlite3')
        else:
            self.glossary_window.use_document(self.path)
            self.glossary_window.deiconify()
            self.glossary_window.lift()

    def translation_settings(self):
        window = tk.Toplevel(self)
        window.title('翻译服务设置')
        window.transient(self)
        window.grab_set()
        frame = ttk.Frame(window, padding=D.GUTTER)
        frame.pack(fill='both', expand=True)
        frame.columnconfigure(1, weight=1)
        ttk.Label(frame, text='翻译服务').grid(row=0, column=0, sticky='w', padx=(0,D.PAD))
        choice = ttk.Combobox(frame, state='readonly', values=list(PROVIDERS.values()), width=26)
        choice.set(PROVIDERS.get(self.provider, 'MyMemory'))
        choice.grid(row=0, column=1, sticky='ew')
        options = ttk.Frame(frame)
        options.grid(row=1, column=0, columnspan=2, sticky='ew', pady=D.PAD)
        options.columnconfigure(1, weight=1)
        entries = {}

        def selected():
            return next(key for key, label in PROVIDERS.items() if label == choice.get())

        def load(event=None):
            for widget in options.winfo_children():
                widget.destroy()
            entries.clear()
            provider = selected()
            try:
                current = json.loads(self.bridge('--settings', provider))
            except Exception as error:
                messagebox.showerror('读取设置失败', str(error), parent=window)
                return
            fields = []
            if provider in ('baidu','youdao','aliyun','baiduLlm','aliyunPro','youdaoPro','youdaoLite'):
                fields.extend((('id','账号 ID',current.get('id','')), ('secret','密钥（留空保留）','')))
            if provider == 'baiduLlmApi' or provider.startswith('qwen-'):
                fields.append(('secret','API Key（留空保留）',''))
            if provider.startswith('qwen-'):
                fields.append(('endpoint','百炼地域地址',current.get('endpoint') or 'https://dashscope.aliyuncs.com'))
            if provider in ('libre','aliyun','aliyunPro'):
                fields.append(('endpoint','服务地址',current.get('endpoint','') or (
                    'https://mt.aliyuncs.com' if provider in ('aliyun','aliyunPro') else '')))
            if provider == 'libre':
                fields.append(('secret','API 密钥（可选）',''))
            if provider == 'youdao':
                fields.append(('trial','体验金（元）',current.get('trial','') or '50'))
            for row, (key, label, value) in enumerate(fields):
                ttk.Label(options, text=label).grid(row=row, column=0, sticky='w', pady=D.XS, padx=(0,D.CONTROL))
                box = ttk.Entry(options, width=35, show='*' if key=='secret' else '')
                box.insert(0, value)
                box.grid(row=row, column=1, sticky='ew', pady=D.XS)
                entries[key] = box
            if provider == 'aliyunPro':
                scenes = {'商品标题':'title', '商品描述':'description', '商品沟通':'communication',
                          '医疗':'medical', '社交':'social', '金融':'finance'}
                ttk.Label(options, text='专业领域').grid(row=len(fields), column=0, sticky='w', pady=D.XS)
                scene = ttk.Combobox(options, state='readonly', values=list(scenes))
                scene.set(next((label for label, key in scenes.items() if key == current.get('scene')), ''))
                scene.grid(row=len(fields), column=1, sticky='ew', pady=D.XS)
                entries['scene'] = scene
                self.translation_scenes = scenes
            if provider == 'baidu':
                row = len(fields)
                ttk.Label(options, text='额度档位').grid(row=row, column=0, sticky='w', pady=D.XS)
                tier = ttk.Combobox(options, state='readonly', values=('标准', '高级', '尊享'))
                tier.current(int(current.get('tier') or 0))
                tier.grid(row=row, column=1, sticky='ew', pady=D.XS)
                entries['tier'] = tier

        def save():
            values = {key: widget.get() for key,widget in entries.items()}
            if 'tier' in entries:
                values['tier'] = str(entries['tier'].current())
            if 'scene' in entries:
                values['scene'] = self.translation_scenes.get(values['scene'], '')
            for key in ('endpoint','secret','id','tier','trial','scene'):
                values.setdefault(key,'')
            try:
                self.bridge('--save-settings', selected(), value=json.dumps(values))
            except Exception as error:
                messagebox.showerror('无法保存', str(error), parent=window)
                return
            self.refresh_provider()
            window.destroy()

        ttk.Label(frame, text='配置和本地额度按 Windows 用户保存，同机 RevisionDesk 可共用。',
                  style='Muted.TLabel').grid(row=2, column=0, columnspan=2, sticky='w', pady=(0,D.PAD))
        ttk.Button(frame, text='保存设置', style='Accent.TButton', command=save).grid(row=3, column=1, sticky='e')
        choice.bind('<<ComboboxSelected>>', load)
        load()

    def library_actions(self, menu, kind=None):
        if kind is not None:
            if kind == 'paper':
                menu.add_command(label='打开文献', command=self.open_selected)
                menu.add_command(label='加入其他文件夹', command=lambda: self.move_library_item(link=True))
                menu.add_command(label='打开磁盘位置', command=self.reveal_paper)
            if kind == 'folder':
                menu.add_command(label='重命名文件夹', command=self.rename_folder)
            if kind in ('folder','empty'):
                menu.add_command(label='添加 PDF', command=self.add)
                menu.add_command(label='新建文件夹', command=self.new_folder)
                menu.add_command(label='导入磁盘文件夹', command=self.import_folder)
            menu.add_command(label='查找重复文献', command=self.scan_duplicates)
            if kind != 'empty':
                menu.add_command(label='移到文件夹', command=self.move_library_item)
                menu.add_command(label='从文献库移除', command=self.remove_library_item)
            return
        for label, action in [('新建文件夹', self.new_folder), ('导入磁盘文件夹', self.import_folder), ('新建顶层文件夹', lambda: self.new_folder(root=True)),
                              ('重命名分组', self.rename_folder), ('查找重复文献', self.scan_duplicates),
                              ('移到文件夹', self.move_library_item), ('打开磁盘位置', self.reveal_paper),
                              ('从文献库移除', self.remove_library_item)]:
            menu.add_command(label=label, command=action)

    def library_context(self, event):
        item = self.library.identify_row(event.y)
        if item:
            self.library.selection_set(item)
        else:
            self.library.selection_remove(*self.library.selection())
        kind = self.library_items[item][0] if item else 'empty'
        menu = self.library_popup
        menu.delete(0,'end')
        self.library_actions(menu, kind)
        try:
            menu.tk_popup(event.x_root,event.y_root)
        finally:
            menu.grab_release()
        return 'break'

    def library_selected(self):
        selected = self.library.selection()
        return self.library_items.get(selected[0]) if selected else None

    def selected_folder(self):
        selected = self.library_selected()
        if selected:
            return selected[1] if selected[0] == 'folder' else selected[2]
        return 0

    def refresh_library(self, desired=None):
        self.stop_marquee()
        self.hover_row=None
        desired = desired or self.library_selected()
        expanded = {node for node in self.library_items if self.library.exists(node) and self.library.item(node, 'open')}
        self.library.delete(*self.library.get_children())
        self.library_items = {}

        entries = self.store.entries(self.library_order.get())
        wanted = None
        serial = 0

        self.names={}
        self.row_styles={}
        def insert(parent, node,level=0):
            nonlocal serial
            for kind, value, name, _, _ in entries.get(parent, ()):
                serial += 1
                key = f'folder-{value}' if kind == 'folder' else f'paper-{serial}'
                child = self.library.insert(node, 'end', iid=key, text=name, open=key in expanded)
                self.names[child]=(name,level)
                self.library_items[child] = kind, value, parent
                if kind == 'folder':
                    insert(value, child,level+1)

        insert(0, '')
        self.fit_library()
        for node, value in self.library_items.items():
            if desired and value[:len(desired)] == desired:
                wanted = node
                break
        if wanted:
            self.library.selection_set(wanted)
            self.library.see(wanted)

    def resize_library(self,event):
        if getattr(self,'tree_width',None)!=event.width:
            self.tree_width=event.width
            self.stop_marquee()
            self.fit_library()
            row=getattr(self,'hover_row',None)
            if row:
                self.after_idle(lambda: self.start_marquee(row) if row==self.hover_row and
                                self.library.exists(row) and not self.marquee_job else None)
            return
        self.fit_library()

    def library_hover(self,event):
        tree=self.library
        prev=getattr(self,'hover_row',None)
        row=tree.identify_row(event.y) if event.type!=tk.EventType.Leave else ''
        if prev==row:
            if row and not self.marquee_job and not self.marquee_state:
                self.start_marquee(row)
            return
        if prev and tree.exists(prev):
            tree.item(prev,tags=tuple(t for t in tree.item(prev,'tags') if t!='over'))
        self.stop_marquee()
        self.hover_row=row
        if row:self.start_marquee(row)
        if row and not tree.item(row,'tags'):tree.item(row,tags=('over',))

    def change_library_order(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reader_settings VALUES('library-order',?)", (self.library_order.get(),))
        self.refresh_library()

    def start_library_drag(self, event):
        self.stop_marquee()
        row = self.library.identify_row(event.y)
        element = self.library.identify_element(event.x, event.y)
        self.library_drag = (row, event.y) if row and 'indicator' not in element.lower() else None

    def library_drop_target(self, event):
        if not self.library_drag:
            return None
        source, origin = self.library_drag
        target = self.library.identify_row(event.y)
        if abs(event.y-origin) < 5 or not target or source == target:
            return None
        x, y, width, height = self.library.bbox(target)
        mode = 'after' if event.y >= y+height/2 else 'before'
        if self.library_items[target][0]=='folder' and y+height*.28 < event.y < y+height*.72:
            mode = 'inside'
        parent = target if mode=='inside' else self.library.parent(target)
        ancestor = parent
        while ancestor:
            if ancestor == source:
                return None
            ancestor = self.library.parent(ancestor)
        return source, target, parent, mode, (x,y,width,height)

    def clear_library_marker(self):
        self.library_marker.place_forget()
        if self.library_drop_row and self.library.exists(self.library_drop_row):
            row = self.library_drop_row
            self.library.item(row,tags=tuple(tag for tag in self.library.item(row,'tags') if tag!='drop-ready'))
        self.library_drop_row = None

    def move_library_drag(self, event):
        self.clear_library_marker()
        if self.library_drag and (event.y < 15 or event.y > self.library.winfo_height()-15):
            self.library.yview_scroll(-1 if event.y < 15 else 1, 'units')
        if drop := self.library_drop_target(event):
            _, target, _, mode, (x,y,width,height) = drop
            if mode == 'inside':
                self.library.item(target, tags=(*self.library.item(target,'tags'),'drop-ready'))
                self.library_drop_row = target
            else:
                self.library_marker.place(x=x+4,y=y+height-1 if mode=='after' else y,
                                          width=max(1,width-8),height=2)
                self.library_marker.lift()

    def drop_library_drag(self, event):
        drop = self.library_drop_target(event)
        self.library_drag = None
        self.clear_library_marker()
        if not drop:
            return
        source,target,parent,mode,_ = drop
        old_parent = self.library.parent(source)
        desired = self.library_items[source]
        if old_parent != parent:
            destination = self.library_items[parent][1] if parent else 0
            try:
                self.store.move(*desired[:2], destination, source=desired[2])
            except (ValueError, sqlite3.IntegrityError) as error:
                self.status.config(text='无法移动 · '+str(error))
                return
        if self.library_order.get() != 'manual':
            for folder_id, entries in self.store.entries(self.library_order.get()).items():
                self.store.set_order(((row[0], row[1]) for row in entries), folder_id)
        folder_id = self.library_items[parent][1] if parent else 0
        order = list(self.library.get_children(parent))
        equivalent = next((item for item in order if item != source and
                           self.library_items[item][:2]==desired[:2]), None)
        if source in order:
            order.remove(source)
        if equivalent == target:
            pass
        else:
            if equivalent:
                order.remove(equivalent)
            if mode == 'inside':
                order.append(source)
                self.library.item(parent,open=True)
            else:
                order.insert(order.index(target)+int(mode=='after'),source)
        self.store.set_order((self.library_items[item][:2] for item in order),folder_id)
        desired = (*desired[:2],folder_id)
        self.library_order.set('manual')
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reader_settings VALUES('library-order','manual')")
        self.refresh_library(desired)
        self.status.config(text='已移动到目标文件夹' if old_parent!=parent else '手动顺序已保存')

    def add(self):
        paths = filedialog.askopenfilenames(filetypes=[('PDF 文件', '*.pdf')], parent=self)
        if paths:
            self.store.add(paths, self.selected_folder())
            self.refresh_library()
            self.status.config(text=f'已添加 {len(paths)} 份 PDF')

    def import_folder(self):
        selected = filedialog.askdirectory(title='选择要导入的磁盘文件夹', parent=self)
        if not selected:
            return
        directory = Path(selected)
        paths = [path for path in directory.rglob('*') if path.is_file() and path.suffix.lower() == '.pdf']
        if not paths:
            self.status.config(text='该目录及子目录没有 PDF')
            return
        parent = self.selected_folder()
        folder = next((key for key, owner, name in self.store.folders() if owner == parent and name.casefold() == directory.name.casefold()), None)
        if folder is None:
            folder = self.store.create_folder(parent, directory.name or str(directory))
        self.store.add(paths, folder)
        self.refresh_library(('folder', folder))
        self.status.config(text=f'已导入 {len(paths)} 份 PDF')

    def new_folder(self, root=False):
        name = simpledialog.askstring('新建文件夹', '文件夹名称', parent=self)
        if name and name.strip():
            try:
                folder = self.store.create_folder(0 if root else self.selected_folder(), name.strip())
                self.refresh_library(('folder', folder))
            except sqlite3.IntegrityError:
                self.status.config(text='此位置已有同名文件夹')

    def rename_folder(self):
        selected = self.library_selected()
        if not selected or selected[0] != 'folder':
            return
        key = selected[1]
        name = next(name for folder, _, name in self.store.folders() if folder == key)
        updated = simpledialog.askstring('重命名文件夹', '新的名称', initialvalue=name, parent=self)
        if updated and updated.strip():
            try:
                self.store.rename(key, updated.strip())
                self.refresh_library(selected)
            except sqlite3.IntegrityError:
                self.status.config(text='此位置已有同名文件夹')

    def move_library_item(self, link=False):
        selected = self.library_selected()
        if not selected or (link and selected[0]!='paper'):
            return
        rows = {key: (parent, name) for key, parent, name in self.store.folders()}
        def label(key):
            if key == 0:
                return '文献库'
            parent, name = rows[key]
            return label(parent) + ' / ' + name
        targets = {label(key): key for key in (0, *rows)}
        window = tk.Toplevel(self)
        window.title('加入其他文件夹' if link else '移到文件夹')
        window.transient(self)
        window.grab_set()
        body = ttk.Frame(window, padding=D.GUTTER)
        body.pack(fill='both', expand=True)
        choice = ttk.Combobox(body, values=tuple(targets), state='readonly', width=40)
        choice.pack(fill='x')
        choice.current(0)
        def apply():
            try:
                destination = targets[choice.get()]
                if link:
                    self.store.link(selected[1],destination)
                else:
                    self.store.move(*selected[:2],destination,source=selected[2])
            except (ValueError, sqlite3.IntegrityError) as error:
                messagebox.showerror('无法移动', str(error), parent=window)
                return
            window.destroy()
            self.refresh_library((*selected[:2],destination))
        ttk.Button(body, text='加入' if link else '移动', style='Accent.TButton', command=apply).pack(anchor='e', pady=(D.PAD, 0))

    def reveal_paper(self):
        selected = self.library_selected()
        if selected and selected[0] == 'paper':
            parent = Path(selected[1]).parent
            if parent.is_dir():
                os.startfile(parent)
            else:
                self.status.config(text='PDF 所在目录已不存在')

    def remove_library_item(self):
        selected = self.library_selected()
        if not selected:
            return
        kind, value, folder = selected
        if kind == 'paper':
            if messagebox.askyesno('移除文献条目', '只移除当前分组中的条目？磁盘文件、笔记和其他分组中的条目会保留。', parent=self):
                self.store.remove(kind,value,folder)
                self.refresh_library()
            return
        window = tk.Toplevel(self)
        window.title('移除文件夹')
        window.transient(self)
        window.grab_set()
        body = ttk.Frame(window,padding=D.LARGE)
        body.pack(fill='both',expand=True)
        option = tk.BooleanVar(value=False)
        ttk.Radiobutton(body,text='仅移除分组，将文献和子文件夹移到上一级',
                        variable=option,value=False).pack(anchor='w',pady=D.XS)
        ttk.Radiobutton(body,text='移除分组、子文件夹及其中的文献条目',
                        variable=option,value=True).pack(anchor='w',pady=D.XS)
        ttk.Label(body,text='磁盘上的 PDF 和其他分组中的条目会保留。',style='Muted.TLabel').pack(anchor='w',pady=D.INSET)
        def remove():
            try:
                self.store.remove(kind,value,include_contents=option.get())
            except sqlite3.IntegrityError:
                messagebox.showerror('无法移除', '上一级有同名文件夹，请先移动或重命名。',parent=window)
                return
            window.destroy()
            self.refresh_library()
        controls = ttk.Frame(body)
        controls.pack(fill='x',pady=(D.GAP,0))
        ttk.Button(controls,text='移除',command=remove,style='Accent.TButton').pack(side='right')
        ttk.Button(controls,text='取消',command=window.destroy).pack(side='right',padx=D.COMPACT)

    def scan_duplicates(self):
        if self.duplicate_busy:
            return
        paths = {path for path,_ in self.store.papers()}
        if len(paths)<2:
            self.status.config(text='至少需要两份不同路径的 PDF 才能查重。')
            return
        self.duplicate_busy = True
        self.status.config(text=f'正在比对 {len(paths)} 份 PDF 的内容…')
        def run():
            try:
                groups, unreadable = find_duplicates(paths)
            except Exception as error:
                self.after(0,self.duplicate_failed,str(error))
                return
            self.after(0,self.show_duplicates,groups,unreadable)
        threading.Thread(target=run,daemon=True).start()

    def duplicate_failed(self, error):
        self.duplicate_busy = False
        self.status.config(text='查重失败 · '+error)

    def show_duplicates(self, groups, unreadable):
        self.duplicate_busy = False
        active = {path for path,_ in self.store.papers()}
        groups = [[path for path in group if path in active] for group in groups]
        groups = [group for group in groups if len(group)>1]
        suffix = f'，跳过 {unreadable} 份无法读取的 PDF' if unreadable else ''
        self.status.config(text=f'找到 {len(groups)} 组重复文献'+suffix)
        if not groups:
            messagebox.showinfo('文献查重','未找到内容相同的 PDF'+suffix+'。',parent=self)
            return
        window=tk.Toplevel(self)
        window.title('重复文献')
        window.transient(self)
        window.geometry('870x370')
        body=ttk.Frame(window,padding=D.SECTION)
        body.pack(fill='both',expand=True)
        ttk.Label(body,text='选择重复组，再选择要保留的路径。其他路径只从文献库移除。',style='Muted.TLabel').pack(anchor='w')
        choose=ttk.Combobox(body,state='readonly')
        choose.pack(fill='x',pady=D.INSET)
        candidates=tk.Listbox(body,selectmode='browse',exportselection=False,relief='flat')
        candidates.pack(fill='both',expand=True)
        index=0

        def display(event=None):
            nonlocal index
            if event:
                index=choose.current()
            choose.configure(values=[f'第 {num+1} 组 · {len(group)} 个路径' for num,group in enumerate(groups)])
            choose.current(index)
            candidates.delete(0,'end')
            for path in groups[index]:
                candidates.insert('end',path)
            candidates.selection_set(0)

        def confirm():
            selected=candidates.curselection()
            if not selected:
                return
            group=groups[index]
            keep=group[selected[0]]
            if not messagebox.askyesno('保留该路径',f'保留 {Path(keep).name} 并移除该组其余路径的文献库条目？',parent=window):
                return
            self.store.consolidate(keep,group)
            del groups[index]
            self.refresh_library(('paper',keep))
            if groups:
                choose.current(min(index,len(groups)-1))
                display(True)
            else:
                window.destroy()
            self.status.config(text='已将同组的文件夹引用合并到保留路径。')

        ttk.Button(body,text='保留所选路径',style='Accent.TButton',command=confirm).pack(anchor='e',pady=D.INSET)
        choose.bind('<<ComboboxSelected>>',display)
        display()

    def open_selected(self, event=None):
        selected = self.library_selected()
        if not selected or selected[0] != 'paper':
            return
        path = selected[1]
        if path == self.path:
            return
        if not self.flush_note():return
        if not self.may_discard_mark_draft():
            return
        try:
            doc = pymupdf.open(path)
            if doc.needs_pass:
                raise ValueError('此文件需要密码。')
            if self.doc:
                self.doc.close()
            self.hide_mark_editor()
            self.doc, self.path, self.page = doc, path, 0
            self.page_lines.clear()
            self.page_layouts.clear()
            self.hide_annotation_tip()
            if self.translation_timer is not None:
                self.after_cancel(self.translation_timer)
                self.translation_timer = None
            self.pending_translation = None
            self.restore_selection_history()
            self.scale = max(.5, min(3, (self.canvas.winfo_width() - 12) / doc[0].rect.width))
            self.multi_fragments.clear()
            self.base_fragment = None
            self.selection_boxes = []
            self.follow_panel.place_forget()
            self.full_title=Path(path).name
            self.fit_title()
            self.fit_library()
            self.status.config(text='')
            self.annotations.expanded.clear()
            if self.previewing:self.preview_note()
            self.close_review()
            self.hide_formula_prompt()
            self.selection_context = []
            self.selection_regions = {}
            self.note.delete('1.0', 'end')
            self.note.append_markup(self.db.execute('SELECT note FROM papers WHERE path=?', (path,)).fetchone()[0] or '')
            self.style_note_citations()
            self.note_baseline=self.note.markup()
            self.note_status.config(text='已保存')
            self.saved_highlights = {
                highlight_id: [(page, pymupdf.Rect(*coordinates)) for page, *coordinates in json.loads(boxes)]
                for highlight_id, boxes in self.db.execute('SELECT id,boxes FROM highlights WHERE path=? ORDER BY id',
                                                            (path,))}
            self.show_page()
            if self.glossary_window is not None and self.glossary_window.winfo_exists():
                self.glossary_window.use_document(path)
        except Exception as exc:
            messagebox.showerror('打开失败', str(exc))

    def show_page(self):
        if not self.doc:
            return
        self.anchor_drag=None
        self.start = None
        self.cancel_drag_preview()
        self.rect = pymupdf.Rect()
        self.selected = ''
        self.base_fragment = None
        self.selection_boxes = []
        self.selection_regions = {}
        self.selection_context = []
        self.selection_cross_page = False
        self.hide_formula_prompt()
        self.hide_annotation_tip()
        self.canvas.delete('all')
        for photos in self.selection_photos.values():
            photos.clear()
        self.page_images.clear()
        self.reset_viewport()
        self.page_sizes = [(page.rect.width,page.rect.height) for page in self.doc]
        self.layout_pages()
        self.canvas.yview_moveto(self.offsets[self.page] / self.canvas_size[1])
        self.refresh_marks()
        self.refresh_formulas()
        if self.multi_fragments:
            self.update_multi_text(schedule=False)
        self.render_visible()

    def scroll_changed(self, scrollbar, first, last):
        self.place_scrollbar(scrollbar, self.canvas, first, last)
        view = (float(first), float(last))
        if view != self.annotation_yview:
            self.annotation_yview = view
            self.hide_annotation_tip()
        self.schedule_render()

    def schedule_render(self):
        if self.offsets and self.viewport_job is None:
            self.viewport_job = self.after_idle(self.render_visible)

    def page_x(self, index):
        return max(0, (self.canvas_size[0] - self.page_widths[index]) / 2)

    def resize_canvas(self, event):
        if not self.offsets:
            return
        if getattr(self, 'pending_resize', None):
            self.after_cancel(self.pending_resize)
        self.pending_resize = self.after_idle(self.apply_canvas_size)

    def apply_canvas_size(self):
        self.pending_resize = None
        if not self.offsets:
            return
        width = max(self.canvas.winfo_width(), max(self.page_widths) + 2)
        if width == self.canvas_size[0]:
            self.schedule_render()
            return
        delta = (width - self.canvas_size[0]) / 2
        self.canvas_size = width, self.canvas_size[1]
        self.canvas.configure(scrollregion=(0, 0, *self.canvas_size))
        for index in self.page_images:
            self.canvas.move(f'page-{index}', delta, 0)
        self.draw_formula_highlights()
        self.canvas.move('selection', delta, 0)
        self.canvas.move('multi-selection', delta, 0)
        self.canvas.move('saved-highlight', delta, 0)
        self.schedule_render()

    def page_at(self, position):
        return max(0, bisect_right(self.offsets, position) - 1)

    def render_visible(self):
        self.cancel_timer("viewport_job")
        if not self.doc or not self.offsets:
            return
        top = self.canvas.canvasy(0)
        bottom = self.canvas.canvasy(self.canvas.winfo_height())
        first, last = self.page_at(top), self.page_at(bottom)
        pages_changed = self.visible_pages(first,last)
        if pages_changed:
            self.draw_saved_highlights()
            self.draw_formula_highlights()
            self.draw_multi_selection()
            if self.start is not None and not self.box_mode.get() and self.preview_boxes is not None:
                self.paint_drag_preview()
            else:
                self.draw_text_selection()
        self.position_follow()
        self.canvas.tag_raise('annotation-icon')
        self.canvas.tag_raise('annotation-tooltip')
        if self.start is None and not self.box_mode.get() and first != self.page:
            self.page = first
            self.follow_page()
        self.page_status.config(text=f'{first + 1} / {len(self.doc)}')
        self.place_float()
        self.zoom_label.config(text=f'{round(self.scale*100)}%')

    def marks_for(self, page_index):
        return self.db.execute('SELECT id,x0,y0,x1,y1,comment FROM marks WHERE path=? AND page=?',
                               (self.path, page_index)).fetchall()

    def draw_annotation_icons(self, page_index):
        self.canvas.delete(f'annotation-page-{page_index}')
        if page_index not in self.page_images:
            return
        x = self.page_x(page_index)
        y = self.offsets[page_index]
        occupied = set()
        for mark_id, x0, y0, _, _, _ in self.marks_for(page_index):
            left = x+max(1,x0*self.scale-13)
            top = y+y0*self.scale+2
            spot = round(left/10),round(top/10)
            while spot in occupied:
                top += 10
                spot = round(left/10),round(top/10)
            occupied.add(spot)
            tags = (f'page-{page_index}', f'annotation-page-{page_index}',
                    'annotation-icon', f'annotation-{mark_id}')
            self.canvas.create_polygon(left,top,left+9,top,left+9,top+7,left+5,top+7,
                                       left+3,top+10,left+3,top+7,left,top+7,
                                       fill=D.MARK,outline=D.EDGE,width=1,tags=tags)

    def annotation_at(self, event):
        x,y = self.canvas.canvasx(event.x),self.canvas.canvasy(event.y)
        for item in reversed(self.canvas.find_overlapping(x-3,y-3,x+3,y+3)):
            for tag in self.canvas.gettags(item):
                if tag.startswith('annotation-') and tag[11:].isdigit():
                    return int(tag[11:])
        return None

    def hide_annotation_tip(self, event=None):
        if self.annotation_timer is not None:
            self.after_cancel(self.annotation_timer)
            self.annotation_timer = None
        self.canvas.delete("annotation-tooltip")
        self.annotation_hover = None

    def annotation_motion(self, event):
        mark_id = self.annotation_at(event) if self.start is None else None
        if mark_id == self.annotation_hover:
            return
        self.hide_annotation_tip()
        if mark_id is not None:
            self.annotation_hover = mark_id
            self.annotation_timer = self.after(300,self.show_annotation_tip,mark_id,event.x_root,event.y_root)

    def show_annotation_tip(self, mark_id, x, y):
        self.annotation_timer = None
        row = self.db.execute('SELECT comment FROM marks WHERE id=? AND path=?',(mark_id,self.path)).fetchone()
        if not row or self.annotation_hover!=mark_id:
            return
        canvas = self.canvas
        left, top = canvas.canvasx(0), canvas.canvasy(0)
        width, height = canvas.winfo_width(), canvas.winfo_height()
        x = canvas.canvasx(x - canvas.winfo_rootx())
        y = canvas.canvasy(y - canvas.winfo_rooty())
        wrap = max(50, min(330, width - 24))
        x = max(left + 10, min(x + 13, left + width - wrap - 12))
        tag = 'annotation-tooltip'
        label = canvas.create_text(x, y + 16, anchor='nw', text=row[0], width=wrap,
                                   fill=D.POP_INK, font=D.BODY, tags=tag)
        x0, y0, x1, y1 = canvas.bbox(label)
        if y1 + 6 > top + height:
            shift = max(top + 6, y - (y1 - y0) - 9) - y0
            canvas.move(label, 0, shift)
            x0, y0, x1, y1 = canvas.bbox(label)
        background = canvas.create_rectangle(x0-7, y0-5, x1+7, y1+5,
                                             fill=D.POP, outline=D.POP_EDGE, tags=tag)
        canvas.tag_lower(background, label)

    def annotation_context(self,event):
        self.hide_annotation_tip()
        mark_id = self.annotation_at(event)
        menu = self.annotation_menu
        menu.delete(0,'end')
        if mark_id is not None:
            menu.add_command(label='编辑批注', command=lambda: self.edit_mark(mark_id, focus=True))
            menu.add_command(label='引用到笔记', command=lambda: self.quote_mark(mark_id))
            menu.add_command(label='删除批注',command=lambda: self.remove_mark(mark_id))
        if self.doc:
            x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
            page = self.page_at(y)
            position = (x-self.page_x(page))/self.scale, (y-self.offsets[page])/self.scale
            highlight_id = self.highlight_at(page, position)
            if highlight_id is not None:
                menu.add_command(label='取消高亮', command=lambda: self.remove_highlight(highlight_id))
            region = self.selection_regions.get(page)
            if mark_id is None and self.selected and region and region.contains(position):
                menu.add_command(label='复制所选正文', command=self.copy_page_selection)
                menu.add_command(label='添加批注',command=self.mark)
                if highlight_id is None:
                    menu.add_command(label='高亮', command=self.add_highlight)
        if menu.index('end') is not None:
            try:
                menu.tk_popup(event.x_root,event.y_root)
            finally:
                menu.grab_release()
        return 'break'

    def refresh_marks(self, selected_id=None):
        self.mark_rows = self.db.execute(
            'SELECT id,page,x0,y0,x1,y1,comment,text FROM marks WHERE path=? ORDER BY page,y0', (self.path,)).fetchall()
        self.annotations.selected=selected_id
        self.annotations.follow=selected_id is not None
        self.annotations.schedule()

    def jump(self, page, y):
        self.stop_wheel()
        self.canvas.yview_moveto(max(0, self.offsets[page] + y*self.scale - 80) / self.canvas_size[1])

    def edit_mark(self, mark_id, focus=False):
        row = next((row for row in self.mark_rows if row[0] == mark_id), None)
        if row is None:
            return
        _, page, x0, y0, x1, y1, comment, excerpt = row
        if self.mark_editor_target is None or self.mark_editor_target[0] != mark_id:
            if not self.may_discard_mark_draft():
                self.refresh_marks(self.mark_editor_target[0])
                return
            self.show_mark_editor(mark_id, page, pymupdf.Rect(x0, y0, x1, y1), excerpt, comment)
        self.panels.select(self.notes_panel)
        self.refresh_marks(mark_id)
        self.jump(page, y0)
        if focus:
            self.mark_comment.focus_set()

    def refresh_formulas(self):
        self.formulas_by_page = {}
        rows = self.db.execute(
            'SELECT page,x0,y0,x1,y1,latex FROM formulas WHERE path=? ORDER BY page,y0,x0', (self.path,)).fetchall()
        for page, x0, y0, x1, y1, value in rows:
            self.formulas_by_page.setdefault(page, []).append((pymupdf.Rect(x0, y0, x1, y1), value))
        self.refresh_counts()

    def selected_formula_pages(self):
        return sorted(self.equations.expanded.intersection(self.formulas_by_page))

    def select_all_formula_pages(self,event=None):
        self.equations.expanded=set(self.formulas_by_page)
        self.equations.schedule()
        return 'break'

    def edit_formula(self, event=None):
        if self.review_items or self.ocr_busy:
            return
        pages = self.selected_formula_pages()
        if pages:
            self.open_review(self.path, [(page, box, value) for page in pages
                                         for box, value in self.formulas_by_page[page]], editing=True)
            visible_page = self.page_at(self.canvas.canvasy(0))
            if visible_page not in pages:
                self.jump(pages[0], self.formulas_by_page[pages[0]][0][0].y0)

    def delete_formula(self):
        if self.editing_formulas and self.review_index is not None:
            page, box, _ = self.review_items[self.review_index]
            box=self.original_boxes.get(id(self.review_items[self.review_index]),box)
            with self.db:
                self.db.execute('DELETE FROM formulas WHERE path=? AND page=? AND x0=? AND y0=? AND x1=? AND y1=?',
                                (self.path, page, *box))
            self.skip_review()
            if not self.review_items:
                self.close_review()
            self.update_formula_ui(page)
            self.status.config(text='已撤销该公式修订')

    def update_formula_ui(self, *pages):
        for page in pages:
            self.page_lines.pop(page, None)
            self.page_layouts.pop(page, None)
        self.refresh_formulas()
        self.draw_formula_highlights()
        self.schedule_render()

    def turn(self, delta):
        self.stop_wheel()
        if self.doc and self.offsets:
            first = self.page_at(self.canvas.canvasy(0))
            page = max(0, min(len(self.doc) - 1, first + delta))
            self.canvas.yview_moveto(self.offsets[page] / self.canvas_size[1])

    def down(self, event):
        self.stop_wheel()
        if not self.doc:
            return
        if self.grab_corner(event):return
        self.canvas.focus_set()
        self.hide_annotation_tip()
        self.ctrl_drag = False
        self.press_point = (event.x, event.y)
        self.start = (self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))

    def clear_selection(self, event=None):
        self.active_formula=self.hover_formula=self.anchor_drag=None
        self.draw_focus()
        self.finish_formula_mode()
        self.start = None
        self.ctrl_drag = False
        self.cancel_drag_preview()
        self.clear_selection_overlay('selection')
        self.cancel_translation_timer()
        self.base_fragment = None
        self.selection_boxes = []
        self.selection_regions = {}
        self.selection_context = []
        self.selected = ''
        self.translation_selection = None
        self.translation_matches_selection = False
        self.hide_formula_prompt()
        self.follow_panel.place_forget()
        if self.multi_fragments:
            self.multi_fragments.clear()
            self.update_multi_text()
        return 'break'

    def start_ctrl_drag(self, event):
        if not self.doc or self.box_mode.get():
            return 'break'
        self.canvas.focus_set()
        self.ctrl_drag = True
        self.press_point = (event.x, event.y)
        self.start = (self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))
        return 'break'

    def commit_ctrl_drag(self, event):
        def endpoint(x, y):
            page = self.page_at(y)
            return page, ((x-self.page_x(page))/self.scale, (y-self.offsets[page])/self.scale)

        end = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        additions = dict(fragments_between(self.doc, self.get_lines, endpoint(*self.start), endpoint(*end)))
        self.start = None
        self.ctrl_drag = False
        self.clear_selection_overlay('selection')
        changed = False
        if additions and self.base_fragment:
            boxes, text = self.base_fragment
            fragment = selection_fragment(self.doc, self.get_lines, boxes, text)
            if fragment:
                key, locations = fragment
                self.multi_fragments.setdefault(key, locations)
                changed = True
            self.base_fragment = None
        for key, locations in additions.items():
            incoming = {(page, *box) for page, box in locations}
            previous = [(other, {(page,*box) for page,box in boxes})
                        for other, boxes in self.multi_fragments.items()]
            if any(incoming <= coverage for _, coverage in previous):
                continue
            for other, coverage in previous:
                if coverage <= incoming:
                    del self.multi_fragments[other]
            self.multi_fragments[key] = locations
            changed = True
        if changed:
            self.update_multi_text()
        else:
            self.draw_text_selection()
            if additions and self.selection_translation_settings != self.translation_settings_version():
                self.schedule_translation()
        if not additions:
            self.status.config(text='请划选正文中的单词或句子。')

    def update_multi_text(self, schedule=True):
        self.clear_selection_overlay('selection')
        keys = sorted(self.multi_fragments)
        parts = []
        previous = None
        for key in keys:
            page, row, _, side = key[:4]
            first = self.multi_fragments[key][0][1]
            if previous and (
                page != previous[4]
                or (side in (0,1) and previous[7] in (0,1) and side != previous[7])
                or (row == previous[5] and first.x0-self.multi_fragments[previous][-1][1].x1 < 14)
                or (side == previous[7] and row == previous[5]+1 and first.x0 < 85)
            ):
                parts[-1] = join_page_text((parts[-1], key[-1]))
            else:
                parts.append(key[-1])
            previous = key
        self.selected = '\n\n'.join(parts)
        self.selection_regions = {}
        self.selection_boxes = [location for locations in self.multi_fragments.values() for location in locations]
        for locations in self.multi_fragments.values():
            for page, box in locations:
                self.selection_regions.setdefault(page, pymupdf.Rect()).include_rect(box)
        self.selection_cross_page = len(self.selection_regions) > 1
        self.update_selection_context()
        if self.selection_regions:
            self.selection_page = min(self.selection_regions)
            self.rect = self.selection_regions[self.selection_page]
        else:
            self.rect = pymupdf.Rect()
        self.draw_multi_selection()
        self.status.config(text=f'已选 {len(keys)} 处' if keys else '已清除多选')
        if schedule:
            self.offer_formula_detection()
            self.schedule_translation()

    def draw_multi_selection(self):
        self.draw_selection_overlay('multi-selection', self.selection_boxes if self.multi_fragments else ())

    def draw_text_selection(self):
        if not self.box_mode.get() and self.base_fragment:
            self.draw_selection_overlay('selection', self.selection_boxes)

    def draw_saved_highlights(self):
        self.draw_selection_overlay('saved-highlight', (location for boxes in self.saved_highlights.values()
                                                        for location in boxes), highlight=True)
        if self.canvas.find_withtag('saved-highlight'):
            self.canvas.tag_raise('multi-selection')
            self.canvas.tag_raise('selection')
            self.canvas.tag_raise('annotation-icon')
            self.canvas.tag_raise('annotation-tooltip')

    def highlight_at(self, page, position):
        return next((key for key in reversed(self.saved_highlights)
                     if any(index == page and (box + (-1, -1, 1, 1)).contains(position)
                            for index, box in self.saved_highlights[key])), None)

    def add_highlight(self):
        if not self.path or not self.selected or not self.selection_boxes:
            return
        boxes = list(dict.fromkeys((page, *box) for page, box in self.selection_boxes))
        if any(set(boxes) == {(page, *box) for page, box in locations}
               for locations in self.saved_highlights.values()):
            self.status.config(text='这一选区已高亮')
            return
        try:
            with self.db:
                highlight_id = self.db.execute('INSERT INTO highlights(path,boxes) VALUES(?,?)',
                                               (self.path, json.dumps(boxes))).lastrowid
        except sqlite3.Error as error:
            self.status.config(text=f'高亮保存失败 · {error}')
            return
        self.saved_highlights[highlight_id] = [(page, pymupdf.Rect(*box)) for page, *box in boxes]
        self.draw_saved_highlights()
        self.status.config(text='高亮已保存')

    def remove_highlight(self, highlight_id):
        try:
            with self.db:
                self.db.execute('DELETE FROM highlights WHERE id=? AND path=?', (highlight_id, self.path))
        except sqlite3.Error as error:
            self.status.config(text=f'取消高亮失败 · {error}')
            return
        removed = self.saved_highlights.pop(highlight_id, ())
        if self.selection_style.get() == 'highlight' and self.selection_boxes:
            selected = {(page, *box) for page, box in self.selection_boxes}
            if any((page, *box) in selected for page, box in removed):
                self.clear_selection()
        self.draw_saved_highlights()
        self.status.config(text='已取消高亮')

    def clear_selection_overlay(self, tag):
        self.canvas.delete(tag)
        self.selection_photos[tag].clear()

    def draw_selection_overlay(self, tag, locations, highlight=None):
        self.clear_selection_overlay(tag)
        runs = {}
        for page, box in locations:
            if page in self.page_images:
                runs.setdefault(page, set()).add(tuple(box))
        if highlight is None:
            highlight = self.selection_style.get() == 'highlight'
        for page, boxes in runs.items():
            vertical = self.doc[page].rotation in (90, 270)
            axis = int(vertical)
            x, y = self.page_x(page), self.offsets[page]
            current = None
            for coordinates in sorted(boxes, key=lambda box: (box[3-axis], box[axis])):
                box = pymupdf.Rect(coordinates)
                if (current is not None and abs(current[3-axis] - box[3-axis]) <= .75
                        and abs(current[1-axis] - box[1-axis]) <= 1.5 and box[axis] <= current[axis+2] + 2
                        and current[axis] <= box[axis+2] + 2):
                    current |= box
                else:
                    if current is not None:
                        self.paint_selection_run(current, x, y, tag, highlight, vertical)
                    current = box
            if current is not None:
                self.paint_selection_run(current, x, y, tag, highlight, vertical)
        self.canvas.tag_raise('annotation-icon')
        self.canvas.tag_raise('annotation-tooltip')

    def paint_selection_run(self, box, x, y, tag, highlight, vertical):
        left, top = x + box.x0*self.scale, y + box.y0*self.scale
        right, bottom = x + box.x1*self.scale, y + box.y1*self.scale
        if highlight:
            size = (max(1, round(right)-round(left)), max(1, round(bottom)-round(top)))
            photo = self.highlight_cache.get(size)
            if photo is None:
                photo = ImageTk.PhotoImage(Image.new('RGBA', size, (255, 222, 87, 65)), master=self.canvas)
                self.highlight_cache[size] = photo
                if len(self.highlight_cache) > 128:
                    self.highlight_cache.popitem(last=False)
            else:
                self.highlight_cache.move_to_end(size)
            self.selection_photos[tag].append(photo)
            self.canvas.create_image(round(left), round(top), image=photo, anchor='nw', tags=tag)
        else:
            inset = max(1, self.scale * .85)
            start = (right-inset, top) if vertical else (left, bottom-inset)
            end = (right-inset, bottom) if vertical else (right, bottom-inset)
            self.canvas.create_line(*start, *end, fill=self.selection_color, width=1, tags=tag)

    def formula_rows(self, page_index=None):
        return self.db.execute(
            'SELECT x0,y0,x1,y1,latex FROM formulas WHERE path=? AND page=?',
            (self.path, self.page if page_index is None else page_index)).fetchall()

    def get_lines(self, index):
        if index not in self.page_lines:
            self.page_lines[index] = reading_lines(self.doc[index], self.formula_rows(index), mark_math=True)
        return self.page_lines[index]

    def get_layout(self, index):
        if index not in self.page_layouts:
            page, groups = self.doc[index], self.get_lines(index)
            body = ordered_lines(page_body(page, groups))
            bounds = line_bounds(line for lines in groups.values() for line in lines)
            self.page_layouts[index] = body, bounds
        return self.page_layouts[index]

    def drag(self, event):
        if self.anchor_drag:return self.adjust(event,False)
        if self.start is None or not self.doc:
            return
        self.drag_event = event
        if self.drag_preview_job is None:
            self.drag_preview_job = self.after(16, self.paint_drag_preview)
        if not self.box_mode.get() and self.drag_scroll_job is None:
            self.drag_scroll_job = self.after(60, self.scroll_selection)

    def cancel_drag_preview(self):
        for attribute in ('drag_preview_job', 'drag_scroll_job'):
            if (job := getattr(self, attribute)) is not None:
                self.after_cancel(job)
                setattr(self, attribute, None)
        self.preview_boxes = None

    def paint_drag_preview(self):
        if self.drag_preview_job is not None:
            self.after_cancel(self.drag_preview_job)
            self.drag_preview_job = None
        if self.start is not None:
            self.update_drag_selection(self.drag_event, preview=True)

    def update_drag_selection(self, event, preview=False):
        end = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        start_page = self.page_at(self.start[1])
        end_page = self.page_at(end[1])
        offset = self.offsets[start_page]
        if self.box_mode.get():
            self.clear_selection_overlay('selection')
            self.selection_page = start_page
            limit = offset + self.doc[start_page].rect.height * self.scale
            area = pymupdf.Rect(*self.start, end[0], min(limit, max(offset, end[1]))).normalize()
            self.rect = pymupdf.Rect((area.x0-self.page_x(start_page))/self.scale, (area.y0-offset)/self.scale,
                                     (area.x1-self.page_x(start_page))/self.scale, (area.y1-offset)/self.scale)
            self.canvas.create_rectangle(*area, outline=self.selection_color, width=2, tags='selection')
            self.selected = ''
            return
        first, last = sorted((self.start, end), key=lambda point: point[1])
        if start_page == end_page:
            first, last = self.start, end
        texts, locations, regions = [], [], {}
        first_page, last_page = sorted((start_page, end_page))
        indices = range(first_page, last_page + 1)
        if preview:
            indices = sorted(index for index in self.page_images if first_page <= index <= last_page)
        for index in indices:
            offset = self.offsets[index]
            page = self.doc[index]
            x = self.page_x(index)
            a = ((first[0]-x)/self.scale, (first[1]-offset)/self.scale)
            b = ((last[0]-x)/self.scale, (last[1]-offset)/self.scale)
            body, bounds = self.get_layout(index)
            if start_page == end_page:
                value, boxes = select(page, self.get_lines(index), a, b, bounds, with_text=not preview)
            else:
                value, boxes = select_across(page, body, a if index == first_page else None,
                                             b if index == last_page else None, bounds, with_text=not preview)
            if value:
                texts.append(value)
            locations.extend((index, box) for box in boxes)
            if boxes and not preview:
                region = pymupdf.Rect()
                for box in boxes:
                    region |= box
                regions[index] = region
        if preview:
            if locations != self.preview_boxes:
                self.preview_boxes = locations
                self.draw_selection_overlay('selection', locations)
            return
        self.selection_page = start_page
        self.selection_regions, self.selection_boxes = regions, locations
        self.selected = join_page_text(texts)
        self.rect = regions.get(start_page, pymupdf.Rect())
        self.selection_cross_page = start_page != end_page
        self.draw_selection_overlay('selection', locations)

    def scroll_selection(self):
        self.drag_scroll_job = None
        if self.start is None or self.box_mode.get():
            return
        event = self.drag_event
        height = self.canvas.winfo_height()
        direction = -1 if event.y < 24 else 1 if event.y > height - 24 else 0
        if direction:
            self.canvas.yview_scroll(direction * 35, 'units')
            self.drag(event)

    def up(self, event):
        if self.anchor_drag:return self.adjust(event,True)
        if not self.doc or self.start is None:
            return
        self.cancel_drag_preview()
        if abs(event.x-self.press_point[0]) + abs(event.y-self.press_point[1]) < 4:
            self.start = None
            self.ctrl_drag = False
            self.draw_text_selection()
            if not self.box_mode.get() and not self.pick_formula(event):
                mark_id = self.annotation_at(event)
                if mark_id is not None:
                    self.edit_mark(mark_id, focus=True)
            return
        if self.ctrl_drag:
            self.commit_ctrl_drag(event)
            return
        if not self.box_mode.get():
            self.multi_fragments.clear()
            self.clear_selection_overlay('multi-selection')
        self.finish_selection(event)

    def finish_selection(self, event):
        same_mode = self.base_fragment is not None
        previous = self.selection_boxes, self.selected
        self.update_drag_selection(event)
        self.start = None
        if self.box_mode.get():
            self.translation_selection = None
            self.translation_matches_selection = False
            self.follow_panel.place_forget()
            if self.rect.width >= 3 and self.rect.height >= 3:
                self.page = self.selection_page
                mode = self.box_kind
                self.finish_formula_mode()
                if mode == 'text':
                    self.text_box_ocr()
                else:
                    self.formula()
            return
        self.base_fragment = (self.selection_boxes, self.selected) if self.selection_boxes else None
        if same_mode and self.base_fragment == previous:
            self.position_follow()
            if (self.selection_translation_settings != self.translation_settings_version()
                    or not (self.saved_result or self.translation_busy or self.translation_timer)):
                self.schedule_translation()
            return
        self.update_selection_context()
        self.offer_formula_detection()
        self.schedule_translation()

    def render_previous_selection(self, source, result):
        shown = str(self.history_comparison) in self.translation_actions.panes()
        if source and not shown:
            self.translation_actions.add(self.history_comparison, weight=1)
        elif not source and shown:
            self.translation_actions.forget(self.history_comparison)
        for field, value in ((self.previous_extract, source), (self.previous_translation, result)):
            field.config(state='normal')
            field.delete('1.0', 'end')
            field.append_markup(value)
            field.config(state='disabled')

    def restore_selection_history(self):
        row = self.db.execute(
            'SELECT current_source,current_result,previous_source,previous_result FROM selection_history WHERE path=?',
            (self.path,)).fetchone()
        source, result, previous_source, previous_result = row or ('', '', '', '')
        self.selection_revision += 1
        self.translation_selection = None
        self.translation_matches_selection = False
        self.saved_result = result
        for field, value in ((self.extract, source), (self.translation, result)):
            field.delete('1.0', 'end')
            field.append_markup(value)
        self.render_previous_selection(previous_source, previous_result)

    def show_selection_text(self, text):
        text = text.strip()
        old = self.extract.markup().strip()
        if not text or old == text:
            return
        self.pending_translation = None
        self.selection_revision += 1
        if self.path:
            self.db.execute("""INSERT OR REPLACE INTO selection_history
                VALUES(?,?,?,?,?)""", (self.path, text, '', old, self.saved_result))
            self.db.commit()
        self.render_previous_selection(old, self.saved_result)
        self.saved_result = ''
        self.follow_panel.place_forget()
        self.translation.delete('1.0', 'end')
        self.extract.delete('1.0', 'end')
        self.extract.append_markup(text)

    def store_current_result(self, result):
        self.saved_result = result
        self.update_follow_result()
        if self.path:
            self.db.execute('UPDATE selection_history SET current_result=? WHERE path=?',
                            (result, self.path))
            self.db.commit()

    def update_follow_button(self):
        self.follow_button.config(text='跟随小窗 ✓' if self.follow_enabled.get() else '跟随小窗')

    def switch_follow(self):
        self.follow_enabled.set(not self.follow_enabled.get())
        self.toggle_follow()

    def toggle_follow(self):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO reader_settings VALUES('follow-translation', ?)",
                            ('1' if self.follow_enabled.get() else '0',))
        self.update_follow_result()
        self.update_follow_button()

    def disable_follow(self):
        self.follow_enabled.set(False)
        self.toggle_follow()

    def reset_follow_position(self):
        self.follow_position = None
        self.position_follow()

    def start_follow_drag(self, event):
        self.follow_drag = (event.x_root - self.follow_panel.winfo_rootx(),
                            event.y_root - self.follow_panel.winfo_rooty())

    def move_follow(self, event):
        if self.follow_drag:
            self.follow_position = (event.x_root-self.winfo_rootx()-self.follow_drag[0],
                                    event.y_root-self.winfo_rooty()-self.follow_drag[1])
            self.position_follow()

    def update_follow_result(self):
        field = self.follow_translation
        field.config(state='normal')
        field.delete('1.0', 'end')
        field.append_markup(self.saved_result if self.follow_enabled.get() else '')
        field.config(state='disabled')
        self.position_follow()

    def position_follow(self):
        panel = self.follow_panel
        if not (self.follow_enabled.get() and self.saved_result and self.translation_matches_selection
                and self.selection_regions and self.offsets):
            panel.place_forget()
            return
        canvas = self.canvas
        x = canvas.winfo_rootx() - self.winfo_rootx()
        y = canvas.winfo_rooty() - self.winfo_rooty()
        viewport = pymupdf.Rect(x, y, x+canvas.winfo_width(), y+canvas.winfo_height())
        visible = []
        for page, box in self.selection_regions.items():
            if page >= len(self.offsets):
                continue
            left = x + self.page_x(page) - canvas.canvasx(0)
            top = y + self.offsets[page] - canvas.canvasy(0)
            visible_box = pymupdf.Rect(left+box.x0*self.scale, top+box.y0*self.scale,
                                      left+box.x1*self.scale, top+box.y1*self.scale) & viewport
            if not visible_box.is_empty:
                visible.append(visible_box)
        if not visible:
            panel.place_forget()
            return
        anchor = visible[-1]
        width, height = min(340, self.winfo_width()//2), 168
        gap = 9
        candidates = [(anchor.x1+gap, anchor.y0), (anchor.x0-width-gap, anchor.y0),
                      (anchor.x0, anchor.y1+gap), (anchor.x0, anchor.y0-height-gap),
                      (viewport.x1+gap, anchor.y0)]
        if self.follow_position:
            candidates.insert(0, self.follow_position)
        for left, top in candidates:
            left = max(4, min(left, self.winfo_width()-width-4))
            top = max(4, min(top, self.winfo_height()-height-4))
            popup = pymupdf.Rect(left, top, left+width, top+height)
            if not any(popup.intersects(box) for box in visible):
                panel.place(x=round(left), y=round(top), width=width, height=height)
                panel.lift()
                return
        panel.place_forget()

    def translation_settings_version(self):
        return self.provider, self.glossary_revision, self.auto_translate.get()

    def schedule_translation(self):
        self.cancel_translation_timer()
        self.selection_translation_settings = self.translation_settings_version()
        value = self.selected.strip()
        self.translation_selection = value
        terms = effective_glossary(self.db, self.path)
        units = self.translation_units(value, terms)
        if not units and not self.standalone_term(value, terms) and len(single_word(value) or '') < 2:
            self.translation_matches_selection = False
            self.follow_panel.place_forget()
            if value:
                self.status.config(text='等待选中完整句子')
            return
        self.show_selection_text(value)
        self.translation_matches_selection = True
        if self.auto_translate.get():
            self.translation_timer = self.after(400, self.translate, False, value, units)
        else:
            self.position_follow()

    def cancel_translation_timer(self):
        if self.translation_timer is not None:
            self.after_cancel(self.translation_timer)
            self.translation_timer = None

    def update_selection_context(self):
        self.selection_context = []
        ordered_pages = []
        for page in self.selection_regions:
            groups = self.get_lines(page)
            ordered = ordered_lines(page_body(self.doc[page], groups) if self.selection_cross_page else groups)
            if ordered:
                ordered_pages.append(paragraph_text(ordered, ordered))
            for lines in groups.values():
                if lines:
                    self.selection_context.append(paragraph_text(lines, lines))
        if ordered_pages:
            self.selection_context.append(join_page_text(ordered_pages))

    def hide_formula_prompt(self):
        self.formula_prompt.pack_forget()
        self.formulas_to_detect = {}
        self.formula_request = None

    def offer_formula_detection(self):
        self.hide_formula_prompt()
        if not self.selection_regions or len(single_word(self.selected) or '') > 1:
            return
        try:
            stat = os.stat(self.path)
        except OSError:
            return
        regions = []
        for index, region in self.selection_regions.items():
            page = self.doc[index]
            original = region * page.derotation_matrix
            existing = [pymupdf.Rect(*row[:4]) for row in self.formula_rows(index)]
            regions.append((index, original, existing))
        self.formula_request = (self.path, (stat.st_size, stat.st_mtime_ns), regions)
        if self.formula_future is None:
            self.start_formula_detection()

    def start_formula_detection(self):
        if self.formula_request is None:
            return
        if self.formula_pool is None:
            self.formula_pool = ProcessPoolExecutor(max_workers=1)
        request = self.formula_request
        try:
            self.formula_future = self.formula_pool.submit(selection_formula_targets, *request)
        except RuntimeError:
            return
        self.after(50, self.poll_formula_detection, request)

    def poll_formula_detection(self, request):
        if not self.formula_future.done():
            self.after(50, self.poll_formula_detection, request)
            return
        future, self.formula_future = self.formula_future, None
        if self.formula_request is not request:
            self.start_formula_detection()
            return
        try:
            self.formulas_to_detect = future.result()
        except (OSError, RuntimeError, ValueError):
            return
        count = sum(map(len, self.formulas_to_detect.values()))
        if count:
            self.formula_prompt.config(text=f'发现 {count} 处公式候选 · 识别')
            self.formula_prompt.pack(fill='x', before=self.translation_actions, pady=(0,D.COMPACT))

    def detect_selected_formulas(self):
        if self.formulas_to_detect:
            targets = self.formulas_to_detect
            self.hide_formula_prompt()
            self.recognize_formulas(targets)

    def copy(self):
        if self.extract.tag_ranges('sel'):
            self.extract.copy_selection()
            return
        value = self.extract.markup(clipboard=True)
        if value:
            self.clipboard_clear()
            self.clipboard_append(value)

    def copy_page_selection(self, event=None):
        if self.selected:
            value = FORMULA.sub(lambda match: r'\(' + match[1] + r'\)', self.selected)
            self.clipboard_clear()
            self.clipboard_append(value)
        return 'break'

    def standalone_term(self, value, terms):
        return terms.get(value.strip(' \t\r\n.,:;!?()[]{}"“”'))

    def translation_units(self, value, terms, manual=False):
        units = [(source, paragraph_start) for source, paragraph_start in sentence_units(value)
                 if len(re.findall(r'[A-Za-z]+', FORMULA.sub('', source))) >= 2]
        if manual or not units:
            return units
        complete = {source for source, _ in complete_units(value, self.selection_context)}
        ready = []
        for source, paragraph_start in units:
            if source not in complete:
                if not self.cached_translation(self.provider, source, sentence_terms(source, terms)):
                    continue
            ready.append((source, paragraph_start))
        return ready

    def translate(self, manual=False, value=None, units=None):
        if manual:
            value = self.translation_selection
            if value is None:
                value = self.extract.markup().strip()
            terms = effective_glossary(self.db, self.path)
            units = self.translation_units(value, terms, manual=True)
            if not units and not self.standalone_term(value, terms) and len(single_word(value) or '') < 2:
                self.status.config(text='请选择要翻译的英文')
                return
            self.cancel_translation_timer()
            self.show_selection_text(value)
            self.translation_matches_selection = self.translation_selection is not None
        self.translation_timer = None
        self.run_translation(value, units, manual)

    def run_translation(self, value, units, manual=False):
        glossary = effective_glossary(self.db, self.path)
        if result := self.standalone_term(value, glossary):
            self.pending_translation = None
            self.translation.delete('1.0', 'end')
            self.translation.insert('1.0', result)
            self.store_current_result(result)
            self.status.config(text='已应用术语库')
            return
        if word := single_word(value):
            self.pending_translation = None
            self.translation.delete('1.0', 'end')
            definition = lookup_word(PACKAGE / 'dictionary.sqlite3', word)
            result = definition or f'{word} · 本地词典无释义'
            self.translation.insert('1.0', result)
            self.store_current_result(result)
            self.status.config(text='本地词典')
            return
        if not units:
            return
        if self.translation_busy:
            self.pending_translation = (self.selection_revision, value, units, manual)
            return
        self.translation_busy = True
        revision = self.selection_revision
        selection = self.translation_selection
        self.status.config(text='正在准备翻译…')
        self.refresh_provider(on_ready=lambda: self.translate_sentences(units, glossary, revision, selection, manual))

    def translate_sentences(self, units, glossary, revision, selection, manual=False):
        if revision != self.selection_revision or selection != self.translation_selection:
            self.translation_finished(revision, 0, '')
            return
        provider = self.provider
        terms = {sentence: sentence_terms(sentence, glossary) for sentence, _ in units}
        # Retry a partial translation by reusing only successful sentences.
        # A deliberate retranslation of a complete result must bypass the cache.
        retry_key = (self.path, provider, tuple(terms), self.glossary_revision)
        retry_only = getattr(self, 'failed_batch', None) == retry_key
        cached = {} if manual and not retry_only else {sentence: result for sentence, matches in terms.items()
                  if not (retry_only and sentence in self.failed_sentences) and (result := self.cached_translation(provider, sentence, matches))}
        self.translation.delete('1.0', 'end')
        self.status.config(text=f'正在翻译 · 已缓存 {len(cached)} 句')

        def run():
            failures = 0
            failed_sources=set()
            result_parts = []
            used_service = False
            try:
                for index, (sentence, paragraph_start) in enumerate(units):
                    if revision != self.selection_revision:
                        break
                    try:
                        if sentence not in cached:
                            used_service = True
                            result = self.translate_with_retry(sentence, provider, terms[sentence], revision)
                            if revision != self.selection_revision:
                                break
                            cached[sentence] = result
                            self.background_updates.put((self.cache_translation,
                                                         (provider, cache_source(sentence, terms[sentence]), result)))
                        text = cached[sentence]
                        if result_parts:
                            result_parts.append('\n\n' if paragraph_start else ' ')
                        result_parts.append(text)
                    except Exception as error:
                        failures += 1
                        text = f'【第 {index+1} 句未译，原文保留】{sentence}'
                        failed_sources.add(sentence)
                        last_error = str(error)
                    self.background_updates.put((self.add_translation, (text, index, paragraph_start, revision)))
            finally:
                self.background_updates.put((self.translation_finished, (revision, failures, ''.join(result_parts),
                                                                          used_service, retry_key,
                                                                          last_error if failures else '',failed_sources)))
        threading.Thread(target=run, daemon=True).start()

    def translate_with_retry(self, sentence, provider, terms, revision):
        for attempt, delay in enumerate((0, 0.45, 1.2)):
            if delay:
                time.sleep(delay)
            if revision != self.selection_revision:
                raise RuntimeError('选择已更改')
            try:
                return self.translate_paragraph(sentence, provider, terms)
            except (RuntimeError, subprocess.TimeoutExpired) as exc:
                transient = isinstance(exc, subprocess.TimeoutExpired) or (
                    provider in ('aliyun','aliyunPro') and re.search(r'\b10002\b', str(exc)))
                if not transient or attempt==2:
                    raise

    def cache_translation(self, provider, source, translated):
        self.db.execute('INSERT OR REPLACE INTO translations VALUES(?,?,?)', (provider, source, translated))
        self.db.commit()

    def cached_translation(self, provider, sentence, terms):
        row = self.db.execute('SELECT result FROM translations WHERE provider=? AND source=?',
                              (provider, cache_source(sentence, terms))).fetchone()
        if not row and not terms:
            old_to_latex = {readable_math(match[1]): match[1] for match in FORMULA.finditer(sentence)}
            if old_to_latex:
                legacy = FORMULA.sub(lambda match: '⟦'+readable_math(match[1])+'⟧', sentence)
                found = self.db.execute('SELECT result FROM translations WHERE provider=? AND source=?',
                                        (provider, legacy)).fetchone()
                if found and all(match[1] in old_to_latex for match in FORMULA.finditer(found[0])):
                    row = (FORMULA.sub(lambda match: '⟦'+old_to_latex[match[1]]+'⟧', found[0]),)
        return row[0] if row and row[0].strip() and '翻译失败：' not in row[0] and '阿里云翻译返回错误' not in row[0] and formula_tokens_match(sentence, row[0]) else ''

    def translation_finished(self, revision, failures, result, refresh_quota=False, retry_key=None, last_error="", failed_sources=None):
        self.translation_busy = False
        if refresh_quota:
            self.refresh_provider()
        if revision == self.selection_revision:
            self.failed_batch = retry_key if failures else None
            self.failed_sentences=failed_sources or set()
            self.store_current_result('' if failures else result)
        pending, self.pending_translation = self.pending_translation, None
        if pending and pending[0] == self.selection_revision and self.extract.markup().strip() == pending[1]:
            self.run_translation(*pending[1:])
        elif failures and revision == self.selection_revision:
            self.status.config(text=f'{failures} 句未译 · {last_error[:110]} · 点击英译中重试未译句')

    def translate_paragraph(self, paragraph, provider, terms):
        protected = {}

        def mask(match):
            if match[1] is None:
                token = f'ZXQTERM{len(protected):04d}QXZ'
                protected[token] = terms[match[0]]
            else:
                token = f'ZXQMATH{len(protected):04d}QXZ'
                protected[token] = match[0]
            return token

        pattern = FORMULA.pattern + ('|' + term_pattern(terms) if terms else '')
        tagged = re.sub(pattern, mask, paragraph)
        token_pattern = r'ZXQ(?:MATH|TERM)[0-9]+QXZ'
        if not re.sub(token_pattern, '', tagged).strip():
            return re.sub(token_pattern, lambda match: protected.get(match[0], match[0]), tagged)
        translated = self.bridge("--expect", provider, value=tagged)
        if provider in ('aliyun','aliyunPro') and '阿里云翻译返回错误' in translated:
            raise RuntimeError(translated[:130])
        if not translated.strip():
            raise ValueError("翻译服务返回空结果")
        for token in protected:
            count = len(re.findall(re.escape(token), translated, flags=re.IGNORECASE))
            if count != 1:
                part = '术语' if token.startswith('ZXQTERM') else '公式'
                raise ValueError(f'翻译服务改动了{part}占位符，可切换翻译服务重试。')
        return re.sub(token_pattern, lambda match: protected.get(match[0].upper(), match[0]),
                      translated, flags=re.IGNORECASE)

    def add_translation(self, text, index, paragraph_start, revision):
        if self.selection_revision != revision:
            return
        if index:
            self.translation.insert('end', '\n\n' if paragraph_start else ' ')
        self.translation.append_markup(text)
        self.status.config(text=f'已显示 {index+1} 句译文')

    def formula(self):
        if self.ocr_busy or not self.doc or self.rect.is_empty:
            return
        current = self.doc[self.page]
        rect = (self.rect & current.rect) * current.derotation_matrix
        self.recognize_formulas({self.page: formula_targets(current, rect, manual=True)})

    def recognize_formulas(self, targets=None, *, kind=None):
        if self.ocr_busy or not self.doc:
            return
        if self.review_items:
            self.status.config(text='请先保存或退出当前公式校对。')
            return
        self.finish_formula_mode()
        path = self.path
        saved = {}
        for page, x0, y0, x1, y1 in self.db.execute(
                'SELECT page,x0,y0,x1,y1 FROM formulas WHERE path=?', (path,)):
            saved.setdefault(page, []).append(pymupdf.Rect(x0,y0,x1,y1))
        stop = threading.Event()
        self.ocr_cancel = stop
        self.ocr_busy = True
        self.ocr_panel.pack(side='bottom', fill='x', before=self.canvas)
        task = {'inline': '定位行内公式', 'numbered': '定位编号公式'}.get(kind, '定位公式')
        self.set_ocr_progress(task, 0, len(self.doc) if targets is None else len(targets))

        def run():
            try:
                with tempfile.TemporaryDirectory(prefix='moye-crop-') as directory, pymupdf.open(path) as document:
                    files = []
                    regions = []
                    indices = range(len(document)) if targets is None else targets
                    for number, index in enumerate(indices, 1):
                        if stop.is_set():
                            break
                        page = document[index]
                        boxes = (formula_targets(page, saved=saved.get(index, ()), kind=kind)
                                 if targets is None else targets[index])
                        for box in boxes:
                            if stop.is_set():
                                break
                            sequence = len(regions)+1
                            crop = Path(directory) / f'formula-{sequence}.png'
                            output = Path(directory) / f'result-{sequence}.txt'
                            clip = box.crop if isinstance(box, DisplayFormula) else box
                            page.get_pixmap(matrix=pymupdf.Matrix(5, 5).prerotate(-page.rotation),
                                            clip=clip * page.rotation_matrix).save(crop)
                            files.extend((str(crop), str(output)))
                            regions.append((index, box, output))
                        self.after(0, self.set_ocr_progress, task, number, len(indices))
                    if stop.is_set() or not regions:
                        self.after(0, self.ocr_finished, path, [], stop.is_set(), kind)
                        return
                    manifest = Path(directory) / 'batch.json'
                    manifest.write_text(json.dumps(files), encoding='utf-8')
                    log = Path(directory) / 'ocr.log'
                    env = dict(os.environ, PYTHONPATH=str(PACKAGE/'deps'), PYTHONIOENCODING='utf-8')
                    self.after(0, self.set_ocr_progress, '识别公式', 0, len(regions))
                    with log.open('wb') as stream:
                        process = subprocess.Popen(
                            [str(PACKAGE/'ocr-runtime'/'python.exe'), str(PACKAGE/'formula_worker.py'),
                             str(PACKAGE/'model'), str(manifest)], env=env,
                            stdout=stream, stderr=stream, creationflags=subprocess.CREATE_NO_WINDOW)
                        completed = 0
                        deadline = time.monotonic() + max(150, 45+20*len(regions))
                        while process.poll() is None:
                            if stop.wait(.2):
                                process.kill()
                                process.wait()
                                break
                            next_count = completed
                            while next_count < len(regions) and regions[next_count][2].exists():
                                next_count += 1
                            if next_count != completed:
                                completed = next_count
                                self.after(0, self.set_ocr_progress, '识别公式', completed, len(regions))
                            if time.monotonic() > deadline:
                                process.kill()
                                process.wait()
                                raise TimeoutError('公式识别超时，请缩小识别范围。')
                    if process.returncode and not stop.is_set():
                        details = log.read_text(encoding='utf-8', errors='replace').strip()
                        raise RuntimeError(details.splitlines()[-1] if details else '识别进程未能启动。')
                    recognized = [(page, box.region if isinstance(box, DisplayFormula) else box,
                                   with_equation_number(output.read_text(encoding="utf-8"), box))
                                  for page, box, output in regions if output.exists()]
                self.after(0, self.ocr_finished, path, recognized, stop.is_set(), kind)
            except Exception as error:
                self.after(0, self.ocr_failed, str(error))
        threading.Thread(target=run, daemon=True).start()

    def set_ocr_progress(self, task, done, total):
        self.ocr_progress.config(maximum=max(1,total), value=done)
        self.ocr_label.config(text=f'{task}  {done}/{total}')

    def cancel_ocr(self):
        if self.ocr_busy:
            self.ocr_cancel.set()
            self.ocr_label.config(text='正在停止…')

    def ocr_failed(self, error):
        self.ocr_busy = False
        self.ocr_panel.pack_forget()
        self.status.config(text='识别失败 · ' + error)

    def ocr_finished(self, path, recognized, cancelled=False, kind=None):
        self.ocr_busy = False
        self.ocr_panel.pack_forget()
        if kind == 'inline' and recognized and not cancelled:
            saved, pages = self.save_formula_results(path, recognized)
            if self.path == path:
                if pages:
                    self.update_formula_ui(*pages)
                    if self.selection_regions:
                        self.offer_formula_detection()
                missing = len(recognized) - saved
                message = f'已应用 {saved} 条行内公式'
                if missing:
                    message += f' · {missing} 条未识别，可重试'
                self.status.config(text=message)
            return
        if self.path != path:
            return
        if recognized:
            self.open_review(path, recognized)
        elif cancelled:
            self.status.config(text='已停止识别。')
        else:
            name = {'inline': '行内公式', 'numbered': '编号公式'}.get(kind, '公式')
            self.status.config(text=f'没有发现新的{name}')

    def open_review(self, path, items, editing=False):
        self.close_review()
        self.initial_values={(p,tuple(b)):v for p,b,v in items}
        self.original_boxes={}
        self.review_path = path
        self.review_items = [[page, box, value] for page, box, value in items]
        self.editing_formulas = editing
        if editing:
            self.review_list.pack_forget()
            self.review_entry.state(['disabled'])
            self.review_secondary.config(text='撤销该修订', command=self.delete_formula, state='disabled')
            self.status.config(text='点击阅读区高亮的公式进行编辑')
        else:
            self.review_list.pack(fill='x', after=self.review_status)
            self.review_entry.state(['!disabled'])
            self.review_secondary.config(text='跳过', command=self.skip_review, state='normal')
            self.status.config(text=f'{len(items)} 处公式待校对，请打开「公式」侧栏。')
        if str(self.sides['R']) not in self.body.panes():self.toggle('R')
        self.layer_visible=True
        self.mode_style()
        self.review_area.pack(fill='x', before=self.edits_header)
        self.draw_formula_highlights()
        self.refresh_review()
        if editing:
            self.draw_formula_highlights()
        else:
            self.panels.tab(self.formula_panel, text=f'公式 {len(items)}')

    def refresh_review(self):
        if self.editing_formulas:
            self.review_status.config(text='点击阅读区高亮公式进行编辑')
            return
        self.review_list.delete(0, 'end')
        for page, _, value in self.review_items:
            self.review_list.insert('end', f'{page+1} 页 · {readable_math(value) or "待录入"}')
        self.review_status.config(text=f'待校对 {len(self.review_items)} 处' if self.review_items else '')

    def load_review(self, event=None):
        if self.review_list.curselection():
            self.review_index = self.review_list.curselection()[0]
            page, box, value = self.review_items[self.review_index]
            self.review_value.set(value)
            self.jump(page, box.y0)
            self.draw_formula_highlights()

    def review_changed(self, *_):
        if self.review_index is not None:
            current = self.review_value.get()
            self.review_items[self.review_index][2] = current
            self.review_preview.config(text=readable_math(current) or '录入 LaTeX 后预览')

    def skip_review(self):
        if self.review_index is not None:
            self.active_formula=None
            del self.review_items[self.review_index]
            self.review_index = None
            self.review_value.set('')
            self.review_preview.config(text='')
            self.refresh_review()
            self.draw_formula_highlights()
            if self.editing_formulas:
                self.review_secondary.state(['disabled'])
                self.review_entry.state(['disabled'])

    def save_review(self):
        if not self.review_items:
            return
        if self.editing_formulas:
            changed = set()
            with self.db:
                for item in self.review_items:
                    page,box,value=item
                    old=self.original_boxes.get(id(item),box)
                    value = value.strip()
                    if old==box and value==self.initial_values.get((page,tuple(old))):continue
                    if value and self.db.execute(
                            'UPDATE formulas SET latex=?,x0=?,y0=?,x1=?,y1=? WHERE path=? AND page=? AND x0=? AND y0=? AND x1=? AND y1=?',
                            (value,*box,self.review_path,page,*old)).rowcount:
                        changed.add(page)
        else:
            _, changed = self.save_formula_results(self.review_path, self.review_items)
        for item in self.review_items:
            p,b,v=item
            old=self.original_boxes.get(id(item),b)
            if v.strip() and (old!=b or v.strip()!=self.initial_values.get((p,tuple(old)))):
                self.record_revision(p,b,v.strip())
        self.close_review()
        if changed:
            self.update_formula_ui(*changed)
        self.status.config(text='公式修订已保存。')

    def save_formula_results(self, path, results):
        changed = set()
        count = 0
        with self.db:
            for page, rect, value in results:
                if not value.strip():
                    continue
                self.db.execute('DELETE FROM formulas WHERE path=? AND page=? AND x0>=? AND y0>=? AND x1<=? AND y1<=?',
                                (path, page, rect.x0-.6, rect.y0-.6, rect.x1+.6, rect.y1+.6))
                self.db.execute('INSERT INTO formulas VALUES(?,?,?,?,?,?,?)',
                                (path, page, *rect, value.strip()))
                changed.add(page)
                count += 1
        return count, changed

    def close_review(self):
        self.active_formula=self.hover_formula=self.anchor_drag=None
        self.review_index = None
        self.review_items = []
        self.review_path = None
        self.editing_formulas = False
        self.review_value.set('')
        self.review_preview.config(text='')
        self.review_area.pack_forget()
        self.equations.schedule()
        self.refresh_review()
        self.panels.tab(self.formula_panel, text='公式')
        self.draw_formula_highlights()

    def mark(self):
        if not self.doc or not self.selected or not getattr(self, 'selection_regions', None):
            return
        if self.may_discard_mark_draft():
            page = min(self.selection_regions)
            self.annotations.selected=None
            self.annotations.schedule()
            self.show_mark_editor(None, page, self.selection_regions[page], self.selected, '')
            self.panels.select(self.notes_panel)
            self.mark_comment.focus_set()

    def show_mark_editor(self, mark_id, page, box, excerpt, comment):
        self.mark_editor_target = (mark_id, page, box, excerpt)
        self.mark_editor_initial = comment or ''
        source = ' '.join((excerpt or '').split())
        source = source if len(source) <= 160 else source[:159] + '…'
        self.mark_editor_source.configure(state='normal')
        self.mark_editor_source.delete('1.0', 'end')
        self.mark_editor_source.append_markup(f'第 {page+1} 页 · {source}')
        self.mark_editor_source.configure(state='disabled')
        self.mark_comment.delete('1.0', 'end')
        self.mark_comment.insert('1.0', self.mark_editor_initial)
        self.mark_editor.pack(side='bottom',fill='x',before=self.annotations)

    def may_discard_mark_draft(self):
        if self.mark_editor_target and self.mark_comment.get('1.0', 'end-1c') != self.mark_editor_initial:
            return messagebox.askyesno('批注尚未保存', '放弃当前未保存的批注修改？', parent=self)
        return True

    def hide_mark_editor(self):
        self.mark_editor_target = None
        self.mark_editor.pack_forget()

    def close_mark_editor(self):
        if self.may_discard_mark_draft():
            self.hide_mark_editor()
            self.annotations.selected=None
            self.annotations.schedule()

    def save_mark(self, event=None):
        if not self.mark_editor_target:
            return 'break'
        comment = self.mark_comment.get('1.0', 'end-1c').strip()
        if not comment:
            self.status.config(text='请输入批注内容')
            return 'break'
        mark_id, page, box, excerpt = self.mark_editor_target
        with self.db:
            if mark_id is None:
                mark_id, = self.db.execute('''UPDATE mark_number SET last_mark=
                    MAX(last_mark, (SELECT COALESCE(MAX(id),0) FROM marks)) + 1 WHERE id=1
                    RETURNING last_mark''').fetchone()
                self.db.execute('INSERT INTO marks(id,path,page,x0,y0,x1,y1,text,comment) VALUES(?,?,?,?,?,?,?,?,?)',
                                (mark_id, self.path, page, *box, excerpt, comment))
            else:
                self.db.execute('UPDATE marks SET comment=? WHERE id=? AND path=?', (comment, mark_id, self.path))
        self.show_mark_editor(mark_id, page, box, excerpt, comment)
        self.hide_annotation_tip()
        self.draw_annotation_icons(page)
        self.refresh_marks(mark_id)
        self.status.config(text='批注已保存')
        return 'break'

    def remove_mark(self, mark_id):
        row = self.db.execute('SELECT page FROM marks WHERE id=? AND path=?',(mark_id,self.path)).fetchone()
        if row:
            if self.mark_editor_target and self.mark_editor_target[0] == mark_id:
                if not self.may_discard_mark_draft():
                    return
                self.hide_mark_editor()
            self.db.execute('DELETE FROM marks WHERE id=? AND path=?',(mark_id,self.path))
            self.db.commit()
            self.hide_annotation_tip()
            self.draw_annotation_icons(row[0])
            self.refresh_marks(self.mark_editor_target[0] if self.mark_editor_target else None)
            self.status.config(text='批注已删除。')

    def quote_mark(self, mark_id=None):
        if mark_id is None:mark_id=self.annotations.selected
        if self.previewing:self.preview_note()
        if self.last_split is not None:
            self.note_panes.sashpos(0,self.last_split)
            self.after_idle(self.place_grip)
            self.last_split=None
        row = self.db.execute('SELECT page, text, comment FROM marks WHERE id=? AND path=?',
                              (mark_id, self.path)).fetchone()
        if row:
            page, excerpt, comment = row
            self.panels.select(self.notes_panel)
            self.note.append_markup(('\n\n' if self.note.markup().strip() else '')
                                    + f'【批注 #{mark_id} · 第 {page+1} 页】\n{excerpt}\n批注：{comment}')
            self.style_note_citations()
            self.note.see('end')
            self.note.focus_set()
            self.note_change()

    def style_note_citations(self,field=None):
        field=field or self.note
        field.tag_remove('block','1.0','end')
        field.tag_remove('citation', '1.0', 'end')
        index = '1.0'
        while start := field.search('【批注 #', index, stopindex='end'):
            index = field.index(f'{start}+1c')
            if end := field.search('】', index, stopindex=f'{start} lineend'):
                end = field.index(f'{end}+1c')
                if NOTE_CITATION.fullmatch(field.get(start, end)):
                    field.tag_add('citation', start, end)
                    finish=field.search('批注：',end,stopindex='end')
                    field.tag_add('block',start,finish if finish else f'{end}+1line lineend')
                    index = end
        self.after_idle(self.quote_bars,field)
        field.schedule_justify(reset=True)

    def go_to_note_citation(self, event):
        field=getattr(event,'widget',self.note)
        location = field.index(f'@{event.x},{event.y}')
        bounds = field.tag_prevrange('citation', f'{location}+1c')
        if bounds and field.compare(location, '<', bounds[1]):
            match = NOTE_CITATION.fullmatch(field.get(*bounds))
            if match:
                mark_id = int(match[1])
                if any(row[0] == mark_id for row in self.mark_rows):
                    self.edit_mark(mark_id)
                else:
                    self.note_status.config(text='找不到这条批注，笔记中的引用内容仍保留。')
                return 'break'

    def save_note(self, event=None,auto=False):
        if not self.path:
            self.note_status.config(text='打开论文后可保存笔记。')
            return 'break'
        try:
            with self.db:
                self.db.execute('UPDATE papers SET note=? WHERE path=?',
                                (self.note.markup(), self.path))
        except sqlite3.Error as error:
            self.note_status.config(text=f'笔记保存失败 · {error}')
            return 'break'
        self.style_note_citations()
        self.note_baseline=self.note.markup()
        self.note_status.config(text='已保存' if auto else '笔记已保存')
        if not auto:self.status.config(text='笔记已保存')
        return 'break'

    def save_as(self):
        if not self.doc:
            return
        path = filedialog.asksaveasfilename(defaultextension='.pdf', filetypes=[('PDF 文件', '*.pdf')])
        if path:
            try:
                if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self.path)):
                    raise ValueError('请选择与当前打开的文件不同的路径。')
                self.export_pdf(path)
                messagebox.showinfo('已保存', '已另存 PDF。')
            except Exception as exc:
                messagebox.showerror('保存失败', str(exc))


    def export_pdf(self, path):
        with pymupdf.open(self.path) as output:
            rows = self.db.execute(
                'SELECT page,x0,y0,x1,y1,latex FROM formulas WHERE path=?', (self.path,))
            formulas = {}
            for page, *formula in rows:
                formulas.setdefault(page, []).append(formula)
            for page in output:
                rebuild_page(page, formulas.get(page.number, ()))
            output.save(path, garbage=4, deflate=True)

    def replace_pdf(self):
        if not self.doc or not messagebox.askyesno(
            '替换源文件', '将用修复版替换当前 PDF，并在同目录保留原件备份。继续吗？'):
            return
        source = self.path
        backup = source + '.original.pdf'
        if os.path.exists(backup):
            messagebox.showerror('无法替换', '同目录已有原件备份，请先转移备份文件。')
            return
        try:
            with tempfile.TemporaryDirectory(dir=os.path.dirname(source)) as directory:
                staged = os.path.join(directory, 'repaired.pdf')
                self.export_pdf(staged)
                with open(source, 'rb') as original, open(backup, 'xb') as archive:
                    shutil.copyfileobj(original, archive)
                self.doc.close()
                try:
                    os.replace(staged, source)
                finally:
                    self.doc = pymupdf.open(source)
                # The exported PDF already contains these recognized formulas.
                self.db.execute('DELETE FROM formulas WHERE path=?', (source,))
                self.db.commit()
                self.page_lines.clear()
                self.page_layouts.clear()
                self.show_page()
                messagebox.showinfo('替换完成', '原件备份已保存在同目录。')
        except Exception as error:
            messagebox.showerror('替换失败', str(error))


if __name__ == '__main__':
    multiprocessing.freeze_support()
    Reader().mainloop()
