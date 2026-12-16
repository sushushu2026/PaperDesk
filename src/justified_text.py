"""Justify wrapped Tk text without adding whitespace to the document."""

import tkinter as tk
from unicodedata import category, east_asian_width


class JustifiedText(tk.Text):
    def __init__(self, parent, **options):
        super().__init__(parent, **options)
        self._spacing_job = None
        self._spacing_reset = False
        self._spacers = set()
        self._spacing_images = {width: tk.PhotoImage(master=self, width=width, height=1) for width in (1, 2)}
        self.tag_configure('justify-cjk', wrap='char')
        self.tag_configure('justify-inspected')
        self.bind('<<Modified>>', self._text_changed, add='+')
        self.bind('<Configure>', lambda event: self.schedule_justify(reset=True), add='+')
        self.bind('<Map>', lambda event: self.schedule_justify(), add='+')
        self.bind('<KeyPress>', self._before_key, add='+')
        for action in ('<<Paste>>', '<<Cut>>', '<<Clear>>'):
            self.bind(action, self._before_edit, add='+')

    def destroy(self):
        if self._spacing_job is not None:
            self.after_cancel(self._spacing_job)
        super().destroy()

    def schedule_justify(self, reset=False):
        self._spacing_reset |= reset
        if self._spacing_job is None:
            self._spacing_job = self.after(45, self._justify_visible)

    def _text_changed(self, event):
        if self.edit_modified():
            self.edit_modified(False)
            self.schedule_justify(reset=True)

    def _before_key(self, event):
        if (event.keysym in ('BackSpace', 'Delete', 'Return', 'KP_Enter')
                or (event.char and event.char.isprintable() and not event.state & 4)):
            self._before_edit(event)

    def _before_edit(self, event):
        if self._spacers and self.cget('state') != 'disabled':
            self._clear_spacing()
            self.schedule_justify()

    def _clear_spacing(self):
        if not self._spacers:
            return
        active = self._spacers.intersection(self.image_names())
        disabled = self.cget('state') == 'disabled'
        if disabled:
            self.configure(state='normal')
        if active:
            indices = [index for name in active for index in (name, f'{name}+1c')]
            self.tk.call(self._w, 'delete', *indices)
            self.edit_modified(False)
        if disabled:
            self.configure(state='disabled')
        self._spacers.clear()

    def _justify_visible(self):
        self._spacing_job = None
        if not self.winfo_viewable():
            return
        if self._spacing_reset:
            self._spacing_reset = False
            self._clear_spacing()
            self.tag_remove('justify-cjk', '1.0', 'end')
            self.tag_remove('justify-inspected', '1.0', 'end')
        width = self.winfo_width() - 2 * sum(self.winfo_pixels(self.cget(option))
                                             for option in ('padx', 'borderwidth', 'highlightthickness'))
        if width < 24:
            return
        self._configure_visible_wrap()
        plan = []
        index = self.index('@0,0 display linestart')
        while self.compare(index, '<', 'end-1c'):
            line = self.dlineinfo(index)
            if line is None:
                break
            end = self.index(f'{index} +1 display lines display linestart')
            if self.compare(end, '<=', index):
                break
            extra = width - line[2]
            if extra > 1 and self.compare(end, '<=', f'{index} lineend'):
                gaps = self._line_gaps(index, end)
                if gaps:
                    base, remainder = divmod(extra, len(gaps))
                    plan.extend((gap, base + (i < remainder)) for i, gap in enumerate(gaps))
            index = end
        for index, pixels in reversed(plan):
            if pixels:
                image_width = 1 if pixels % 2 else 2
                name = self.image_create(index, image=self._spacing_images[image_width], name='justify',
                                         padx=(pixels - image_width)//2, align='center')
                self._spacers.add(name)

    def _configure_visible_wrap(self):
        start = self.index('@0,0 linestart')
        last = self.index(f'@0,{self.winfo_height()-1} lineend')
        while self.compare(start, '<=', last):
            end = self.index(f'{start}+1l linestart')
            if self.compare(end, '<=', start):
                break
            if 'justify-inspected' not in self.tag_names(start):
                self.tag_add('justify-inspected', start, end)
                if any(east_asian_width(char) in ('W', 'F') and not char.isspace()
                       for char in self.get(start, end)):
                    self.tag_add('justify-cjk', start, end)
            start = end

    def _line_gaps(self, start, end):
        glyphs = []
        for kind, value, index in self.dump(start, end, text=True, image=True):
            if kind == 'image':
                if value in self._spacers:
                    return []
                glyphs.append(('\ufffc', index))
            else:
                offset = 0
                for char in value:
                    glyphs.append((char, f'{index}+{offset}c'))
                    offset += 1 if ord(char) < 0x10000 else 2
        while glyphs and glyphs[-1][0].isspace():
            glyphs.pop()
        gaps = []
        for (left, _), (right, index) in zip(glyphs, glyphs[1:]):
            if right == ' ' and not left.isspace():
                gaps.append(index)
            elif (not left.isspace() and not right.isspace()
                  and category(left) not in ('Ps', 'Pi') and category(right) not in ('Pe', 'Pf', 'Po')
                  and any(east_asian_width(char) in ('W', 'F') for char in (left, right))):
                gaps.append(index)
        return gaps
