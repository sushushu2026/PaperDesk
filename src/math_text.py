"""Keep LaTeX attached to the inline pictures shown in Tk text fields."""
import json
import os
import re
import subprocess
import threading
import tkinter as tk
from collections import OrderedDict

import pymupdf
from PIL import Image, ImageDraw, ImageFont, ImageTk
from justified_text import JustifiedText


FORMULA = re.compile(r'⟦([^⟧]+)⟧')


class MathRenderer:
    def __init__(self, root, package):
        self.root = root
        self.package = package
        self.waiting = {}
        self.cache = OrderedDict()
        self.timer = None
        self.running = False

    def request(self, latex, color, callback):
        key = latex, color
        if key in self.cache:
            self.cache.move_to_end(key)
            callback(self.cache[key])
            return
        self.waiting.setdefault(key, []).append(callback)
        if self.timer is None and not self.running:
            self.timer = self.root.after(35, self.render)

    def render(self):
        self.timer = None
        requests, self.waiting = self.waiting, {}
        self.running = True

        def run():
            rendered = [None] * len(requests)
            pending = list(requests)
            try:
                result = subprocess.run([str(self.package / 'node-runtime' / 'node.exe'),
                                         str(self.package / 'math_svg.cjs')],
                                        input=json.dumps(pending), text=True, encoding='utf-8',
                                        capture_output=True, timeout=25, check=True,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                svgs = json.loads(result.stdout)
                if len(svgs) == len(pending):
                    rendered = [('svg', svg) if svg else None for svg in svgs]
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
            missing = [index for index, data in enumerate(rendered) if not data]
            try:
                if not missing:
                    self.root.background_updates.put((self.finished,(requests,rendered)))
                    return
                env = dict(os.environ, PYTHONPATH=str(self.package / 'math-deps'), PYTHONIOENCODING='utf-8')
                result = subprocess.run([str(self.package / 'ocr-runtime' / 'python.exe'),
                                         str(self.package / 'math_worker.py')],
                                        input=json.dumps([pending[index] for index in missing]), text=True, encoding='utf-8',
                                        capture_output=True, env=env, timeout=60, check=True,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                for index, data in zip(missing, json.loads(result.stdout)):
                    if data:
                        rendered[index] = ('png', data)
            except (OSError, subprocess.SubprocessError, ValueError):
                pass
            try:
                self.root.background_updates.put((self.finished,(requests,rendered)))
            except (RuntimeError, tk.TclError):
                pass

        threading.Thread(target=run, daemon=True).start()

    def finished(self, requests, rendered):
        for key, data in zip(requests, rendered):
            image = None
            if data:
                kind, value = data
                try:
                    if kind == 'svg':
                        with pymupdf.open('svg', value.encode('utf-8')) as svg:
                            value = svg[0].get_pixmap(alpha=True).tobytes('png')
                    image = tk.PhotoImage(master=self.root, data=value)
                except (RuntimeError, ValueError, tk.TclError):
                    pass
            if image is None:
                expression, color = key
                fallback = expression[:120]
                try:
                    font = ImageFont.truetype('cambria.ttc', 15)
                except OSError:
                    font = ImageFont.load_default()
                picture = Image.new('RGBA', (max(24, min(850, int(font.getlength(fallback))+3)), 21))
                ImageDraw.Draw(picture).text((1, 0), fallback, fill=color, font=font)
                image = ImageTk.PhotoImage(picture, master=self.root)
            self.cache[key] = image
            for callback in requests[key]:
                callback(image)
        while len(self.cache) > 512:
            self.cache.popitem(last=False)
        self.running = False
        if self.waiting:
            self.timer = self.root.after(35, self.render)


class FormulaText(JustifiedText):
    def __init__(self, parent, renderer, **options):
        super().__init__(parent, **options)
        self.renderer = renderer
        self.slots = {}
        self.next_slot = 0
        self.placeholder = tk.PhotoImage(master=self, width=14, height=14)
        for sequence in ('<<Copy>>', '<Control-c>', '<Control-Insert>'):
            self.bind(sequence, self.copy_selection)

    def append_markup(self, value):
        position = 0
        for match in FORMULA.finditer(value):
            self.insert('end', value[position:match.start()])
            name = f'formula-{self.next_slot}'
            self.next_slot += 1
            self.image_create('end', image=self.placeholder, name=name, align='center', padx=1, pady=1)
            self.slots[name] = (match[1], self.placeholder)
            self.render_slot(name)
            position = match.end()
        self.insert('end', value[position:])

    def delete(self, index1, index2=None):
        super().delete(index1, index2)
        self.drop_removed_slots()

    def drop_removed_slots(self):
        active = set(self.image_names())
        for name in self.slots.keys() - active:
            del self.slots[name]

    def recolor(self):
        self.drop_removed_slots()
        for name in self.slots:
            self.render_slot(name)

    def render_slot(self, name):
        latex = self.slots[name][0]
        color = self.cget('foreground')

        def set_image(image):
            if not self.winfo_exists() or name not in self.slots or self.cget('foreground') != color:
                return
            try:
                self.image_configure(name, image=image)
            except tk.TclError:
                return
            self.slots[name] = latex, image
            self.schedule_justify(reset=True)

        self.renderer.request(latex,color,set_image)

    def markup(self, start='1.0', end='end-1c', clipboard=False):
        left, right = (r'\(', r'\)') if clipboard else ('⟦', '⟧')
        return ''.join(value if kind == 'text' else left+self.slots[value][0]+right
                       for kind,value,_ in self.dump(start, end, text=True, image=True)
                       if kind == 'text' or value in self.slots)

    def copy_selection(self, event=None):
        if self.tag_ranges('sel'):
            value = self.markup('sel.first', 'sel.last', clipboard=True)
            self.clipboard_clear()
            self.clipboard_append(value)
        return 'break'
