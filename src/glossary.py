"""Scoped abbreviations used by the reader's translation pipeline."""
import design_tokens as D
from dataclasses import asdict
import json
import multiprocessing
import re
import sqlite3
import subprocess
import threading
from pathlib import Path
from tkinter import ttk
import tkinter as tk

import pymupdf as pdf

from glossary_scan import ABBREVIATION, Candidate, Evidence, scan_in_process
from justified_text import JustifiedText
from math_text import FORMULA


GLOBAL = '全局'
DOCUMENT = '仅本文'


def prepare_glossary(db):
    db.execute('''CREATE TABLE IF NOT EXISTS glossary(
        scope TEXT NOT NULL, abbreviation TEXT NOT NULL, meaning TEXT NOT NULL,
        PRIMARY KEY(scope, abbreviation))''')
    db.execute('''CREATE TABLE IF NOT EXISTS glossary_scans(
        path TEXT PRIMARY KEY, size INTEGER NOT NULL, modified INTEGER NOT NULL, result TEXT NOT NULL)''')


def file_version(path):
    stat = Path(path).stat()
    return stat.st_size, stat.st_mtime_ns


def effective_glossary(db, path):
    return dict(db.execute('SELECT abbreviation,meaning FROM glossary WHERE scope IN (?,?) ORDER BY scope',
                           ('', path or '')))


def term_pattern(terms):
    alternatives = '|'.join(map(re.escape, sorted(terms, key=len, reverse=True)))
    return rf'(?<![A-Za-z0-9_])(?:{alternatives})(?![A-Za-z0-9_])'


def sentence_terms(text, terms):
    if not terms:
        return {}
    used = set(re.findall(term_pattern(terms), FORMULA.sub(' ', text)))
    return {term: terms[term] for term in sorted(used)}


def cache_source(text, terms):
    if not terms:
        return text
    return '\0术语' + json.dumps([terms, text], ensure_ascii=False, sort_keys=True)


class GlossaryWindow(tk.Toplevel):
    def __init__(self, parent, dictionary):
        super().__init__(parent)
        self.reader = parent
        self.db = parent.db
        self.dictionary = dictionary
        self.path = None
        self.job = None
        self.scan_version = None
        self.definition_job = None
        self.definition_provider = None
        self.definition_translations = {}
        self.definition_errors = {}
        self.cell = None
        self.values = {}
        self.original = {}
        self.found = []
        self.candidate_rows = {}
        self.title('翻译术语库')
        self.geometry('730x480')
        self.minsize(500, 390)
        self.protocol('WM_DELETE_WINDOW', self.hide)
        self.bind('<Control-s>', self.save_entries)

        content = ttk.Frame(self, padding=D.CONTROL)
        content.pack(fill='both', expand=True)
        toolbar = ttk.Frame(content)
        toolbar.pack(fill='x')
        self.paper = ttk.Label(toolbar, style='Section.TLabel')
        self.paper.pack(side='left', fill='x', expand=True)
        self.scan_button = ttk.Button(toolbar, text='扫描本文', style='Accent.TButton', command=self.start_scan)
        self.scan_button.pack(side='right', padx=(D.GAP, 0))
        self.scan_status = ttk.Label(content, style='Muted.TLabel')
        self.scan_status.pack(fill='x', pady=(D.XS, D.GAP))
        self.message = ttk.Label(content, style='Muted.TLabel')
        self.message.pack(side='bottom', fill='x', pady=(D.COMPACT, 0))

        self.tabs = ttk.Notebook(content)
        self.tabs.pack(fill='both', expand=True)
        saved = ttk.Frame(self.tabs, padding=D.XS)
        pending = ttk.Frame(self.tabs, padding=D.XS)
        self.tabs.add(saved, text='已保存术语')
        self.tabs.add(pending, text='候选术语')
        self.saved_tab = saved
        self.pending_tab = pending

        actions = ttk.Frame(saved)
        actions.pack(side='bottom', fill='x', pady=(D.COMPACT, 0))
        for text, action in [('新建', self.new_entry), ('删除所选', self.delete_entries), ('取消修改', self.reload)]:
            ttk.Button(actions, text=text, command=action, style='Secondary.TButton').pack(side='left', padx=(0, D.XS))
        ttk.Button(actions, text='保存修改', command=self.save_entries, style='Accent.TButton').pack(side='right')
        ttk.Label(saved, text='单击范围可切换，支持多选。双击缩写或译法可编辑。',
                  style='Muted.TLabel').pack(side='bottom', anchor='w', pady=(D.XS, 0))
        self.entries = self.make_table(saved, [('scope', '范围', 90), ('term', '缩写', 110), ('meaning', '指定译法', 320)])
        self.entries.bind('<Button-1>', self.click_scope)
        self.entries.bind('<Double-Button-1>', self.open_cell)
        self.entries.bind('<Return>', self.open_selected_cell)
        self.entries.bind('<Control-a>', self.select_all)
        self.entries.bind('<MouseWheel>', lambda event: self.finish_cell())
        self.entries.bind('<Configure>', lambda event: self.place_cell())

        candidate_actions = ttk.Frame(pending)
        candidate_actions.pack(side='bottom', fill='x', pady=(D.XS, 0))
        ttk.Button(candidate_actions, text='定位原文', command=self.jump_to_evidence,
                   style='Secondary.TButton').pack(side='left')
        self.translate_definitions = ttk.Button(candidate_actions, text='一键翻译释义', command=self.start_definition_translation,
                                                style='Secondary.TButton')
        self.translate_definitions.pack(side='left', padx=D.XS)
        ttk.Button(candidate_actions, text='加入术语表', command=self.add_candidates,
                   style='Accent.TButton').pack(side='right')
        self.definition_status = ttk.Label(pending, style='Muted.TLabel')
        self.definition_status.pack(side='bottom', fill='x', pady=(D.TIGHT, 0))
        self.preview = JustifiedText(pending, height=4, wrap='word', relief='flat', padx=D.GAP, pady=D.XS,
                                    font=('Microsoft YaHei UI', 10), exportselection=False)
        self.preview.configure(yscrollcommand=lambda *_: self.preview.schedule_justify())
        style = ttk.Style(self)
        self.preview.config(bg=style.lookup('TEntry', 'fieldbackground'), fg=style.lookup('.', 'foreground'))
        self.preview.pack(side='bottom', fill='x', pady=(D.XS, 0))
        self.preview.config(state='disabled')
        self.candidates = self.make_table(pending, [('term', '缩写', 75), ('evidence', '文中释义', 225),
                                                    ('translation', '中文译法', 185), ('page', '页码', 54),
                                                    ('dictionary', '本地词典', 80)])
        self.candidates.bind('<<TreeviewSelect>>', self.show_evidence)
        self.candidates.bind('<Double-Button-1>', self.add_candidates)
        self.candidates.bind('<Return>', self.add_candidates)
        self.candidates.bind('<Control-a>', self.select_all)
        content.bind('<Configure>', self.wrap_status)
        self.use_document(parent.path)

    def wrap_status(self, event):
        for label in (self.scan_status, self.message):
            label.config(wraplength=max(300, event.width - 24))

    def make_table(self, parent, columns):
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True)
        table = ttk.Treeview(frame, columns=[column[0] for column in columns], show='headings',
                             selectmode='extended', height=8)
        for key, text, width in columns:
            table.heading(key, text=text)
            table.column(key, width=width, minwidth=45, stretch=key in ('meaning', 'evidence', 'translation'))
        def scroll(*args):
            self.finish_cell()
            table.yview(*args)

        ybar = ttk.Scrollbar(frame, orient='vertical', command=scroll)
        table.config(yscrollcommand=ybar.set)
        ybar.pack(side='right', fill='y')
        table.pack(side='left', fill='both', expand=True)
        return table

    def use_document(self, path):
        self.finish_cell()
        if path == self.path and self.paper.cget('text'):
            return True
        if self.values != self.original:
            self.message.config(text='请先保存或取消表格里的修改，再切换论文。')
            return False
        self.cancel_scan()
        if self.definition_job:
            self.definition_job.set()
            self.definition_job = None
        self.path = path
        self.scan_version = None
        self.paper.config(text=Path(path).stem[:42] if path else '全局术语库')
        self.scan_button.state(['!disabled'] if path else ['disabled'])
        self.scan_status.config(text='' if path else '打开论文后可扫描本文术语。')
        self.found = []
        self.definition_errors.clear()
        self.definition_status.config(text='')
        self.reload()
        if path:
            self.load_scan(select_candidates=False)
        return True

    def hide(self):
        self.finish_cell()
        self.withdraw()

    def reload(self):
        self.finish_cell()
        self.entries.delete(*self.entries.get_children())
        self.values.clear()
        rows = self.db.execute('''SELECT scope,abbreviation,meaning FROM glossary
            WHERE scope IN (?,?) ORDER BY abbreviation,scope''', ('', self.path or '')).fetchall()
        for row in rows:
            self.insert_row(row)
        self.original = self.values.copy()
        self.refresh_candidates()
        self.message.config(text='')

    def display_row(self, iid):
        scope, term, meaning = self.values[iid]
        label = (DOCUMENT if scope else GLOBAL) + (' ↔' if self.path else '')
        self.entries.item(iid, values=(label, term, meaning))

    def insert_row(self, row):
        iid = self.entries.insert('', 'end')
        self.values[iid] = row
        self.display_row(iid)
        return iid

    def select_all(self, event):
        event.widget.selection_set(event.widget.get_children())
        return 'break'

    def click_scope(self, event):
        iid = self.entries.identify_row(event.y)
        if (not self.path or not iid or event.state & 5
                or self.entries.identify_region(event.x, event.y) != 'cell'
                or self.entries.identify_column(event.x) != '#1'):
            return
        self.finish_cell()
        selected = self.entries.selection()
        if iid not in selected:
            selected = (iid,)
            self.entries.selection_set(iid)
        new_scope = '' if self.values[iid][0] else self.path
        for row in selected:
            _, abbreviation, meaning = self.values[row]
            self.values[row] = (new_scope, abbreviation, meaning)
            self.display_row(row)
        self.entries.focus(iid)
        self.message.config(text=f'已切换 {len(selected)} 行的范围，点击「保存修改」应用。')
        return 'break'

    def new_entry(self):
        self.finish_cell()
        selected = self.reader.selected.strip()
        abbreviation = selected if ABBREVIATION.fullmatch(selected) else ''
        iid = self.insert_row(('', abbreviation, ''))
        self.entries.selection_set(iid)
        self.begin_cell(iid, 2 if abbreviation else 1)

    def open_cell(self, event):
        iid = self.entries.identify_row(event.y)
        column = self.entries.identify_column(event.x)
        if iid and column in ('#2', '#3'):
            self.begin_cell(iid, int(column[1]) - 1)
            return 'break'

    def open_selected_cell(self, event):
        if iid := self.entries.focus():
            self.begin_cell(iid, 2)
        return 'break'

    def begin_cell(self, iid, column):
        self.finish_cell()
        self.entries.see(iid)
        self.entries.update_idletasks()
        entry = ttk.Entry(self.entries)
        entry.insert(0, self.values[iid][column])
        self.cell = (entry, iid, column)
        if self.place_cell():
            entry.focus_set()
            entry.selection_range(0, 'end')
            entry.bind('<FocusOut>', lambda event: self.finish_cell())
            entry.bind('<Escape>', lambda event: self.finish_cell(accept=False))
            entry.bind('<Return>', lambda event: self.finish_cell())
            entry.bind('<Tab>', lambda event: self.next_cell(iid, column))

    def place_cell(self):
        if not self.cell:
            return False
        entry, iid, column = self.cell
        box = self.entries.bbox(iid, f'#{column + 1}')
        if not box:
            self.finish_cell()
            return False
        x, y, width, height = box
        entry.place(x=x, y=y, width=width, height=height)
        return True

    def next_cell(self, iid, column):
        if column == 1:
            self.begin_cell(iid, 2)
        else:
            self.finish_cell()
            self.entries.focus_set()
        return 'break'

    def finish_cell(self, accept=True):
        if self.cell:
            entry, iid, column = self.cell
            self.cell = None
            if accept:
                values = list(self.values[iid])
                values[column] = entry.get().strip()
                self.values[iid] = tuple(values)
                self.display_row(iid)
            entry.destroy()

    def delete_entries(self):
        self.finish_cell()
        selected = self.entries.selection()
        if selected:
            for iid in selected:
                del self.values[iid]
            self.entries.delete(*selected)
            self.message.config(text=f'已移除 {len(selected)} 行，点击「保存修改」应用。')

    def save_entries(self, event=None):
        self.finish_cell()
        if self.original == self.values:
            self.message.config(text='术语库已是最新，没有待保存的修改。')
            return 'break'
        seen = set()
        for iid, (scope, abbreviation, meaning) in self.values.items():
            key = (scope, abbreviation)
            if (len(abbreviation) < 2 or not ABBREVIATION.fullmatch(abbreviation)
                    or not meaning or any(char in meaning for char in '⟦⟧')):
                self.entries.selection_set(iid)
                self.entries.see(iid)
                self.message.config(text='请补全选中行的大写缩写和有效译法。')
                return 'break'
            if key in seen:
                self.entries.selection_set(iid)
                self.entries.see(iid)
                self.message.config(text=f'{abbreviation} 在同一范围内重复，请合并或调整范围。')
                return 'break'
            seen.add(key)
        try:
            with self.db:
                self.db.executemany('DELETE FROM glossary WHERE scope=? AND abbreviation=?',
                                    (row[:2] for iid, row in self.original.items() if row != self.values.get(iid)))
                self.db.executemany('INSERT INTO glossary VALUES(?,?,?)',
                                    (row for iid, row in self.values.items() if row != self.original.get(iid)))
        except sqlite3.Error as error:
            self.message.config(text=f'保存失败 · {error}')
            return 'break'
        old_terms = {term for scope, term, _ in self.original.values() if scope == self.path}
        self.original = self.values.copy()
        self.reader.glossary_revision += 1
        new_terms = {term for scope, term, _ in self.original.values() if scope == self.path}
        self.message.config(text='术语库已保存，后续翻译会使用更新后的术语。')
        if old_terms != new_terms:
            self.refresh_candidates()
        return 'break'

    def load_scan(self, select_candidates=True):
        try:
            version = file_version(self.path)
        except OSError:
            return False
        if self.scan_version != (self.path, version):
            row = self.db.execute('SELECT result FROM glossary_scans WHERE path=? AND size=? AND modified=?',
                                  (self.path, *version)).fetchone()
            if row is None:
                return False
            items, _, _ = json.loads(row[0])
            self.found = [Candidate(item['abbreviation'], Evidence(**item['evidence']),
                                    item['occurrences'], item['dictionary_meaning']) for item in items]
            self.scan_version = (self.path, version)
            self.refresh_candidates()
        self.scan_status.config(text=f'已扫描全文 · 已显示缓存中的 {len(self.candidate_rows)} 条术语候选')
        if select_candidates and not self.cell and self.values == self.original:
            self.tabs.select(self.pending_tab)
        return True

    def start_scan(self):
        if not self.use_document(self.reader.path) or not self.path or self.job:
            return
        if self.load_scan():
            return
        path = self.path
        try:
            version = file_version(path)
        except OSError as error:
            self.scan_status.config(text=f'无法读取 PDF · {error}')
            return
        saved = {}
        rows = self.db.execute('SELECT page,x0,y0,x1,y1 FROM formulas WHERE path=?', (path,)).fetchall()
        for index, x0, y0, x1, y1 in rows:
            saved.setdefault(index, []).append(pdf.Rect(x0, y0, x1, y1))
        receiver, sender = multiprocessing.Pipe(duplex=False)
        process = multiprocessing.Process(target=scan_in_process, args=(path, self.dictionary, saved, sender), daemon=True)
        try:
            process.start()
        except (OSError, RuntimeError) as error:
            receiver.close()
            self.scan_status.config(text=f'全文扫描启动失败 · {error}')
            return
        finally:
            sender.close()
        job = self.job = (process, receiver)
        self.scan_button.state(['disabled'])
        self.scan_status.config(text='正在检查全文行内公式和编号公式…')
        self.after(80, self.poll_scan, job, path, version)

    def cancel_scan(self):
        if self.job:
            process, receiver = self.job
            self.job = None
            receiver.close()
            if process.is_alive():
                process.terminate()

    def poll_scan(self, job, path, version):
        if self.job is not job:
            return
        _, receiver = job
        try:
            while receiver.poll():
                kind, value = receiver.recv()
                if kind == 'progress':
                    self.scan_status.config(text=value)
                else:
                    self.finish_scan(path, version, kind, value)
                    return
        except (EOFError, OSError):
            self.finish_scan(path, version, 'error', '扫描进程意外退出，可重试。')
            return
        self.after(80, self.poll_scan, job, path, version)

    def finish_scan(self, path, version, kind, value):
        self.cancel_scan()
        self.scan_button.state(['!disabled'])
        if kind == 'error':
            self.scan_status.config(text=f'全文扫描失败 · {value}')
            return
        try:
            if file_version(path) != version:
                self.scan_status.config(text='PDF 在扫描期间发生了变化，请重新扫描。')
                return
            found, totals, processed = value
            serialized = json.dumps(([asdict(item) for item in found], totals, processed), ensure_ascii=False)
            with self.db:
                self.db.execute('INSERT OR REPLACE INTO glossary_scans VALUES(?,?,?,?)', (path, *version, serialized))
        except (OSError, sqlite3.Error) as error:
            self.scan_status.config(text=f'扫描结果保存失败 · {error}')
            return
        self.found = found
        self.scan_version = (path, version)
        self.refresh_candidates()
        self.report_scan(totals, processed)
        if not self.cell and self.values == self.original:
            self.tabs.select(self.pending_tab)

    def report_scan(self, totals, processed):
        report = (f'公式已处理 · 行内 {processed["inline"]}/{totals["inline"]}'
                  f' · 编号 {processed["numbered"]}/{totals["numbered"]}')
        if totals != processed:
            report += ' · 未处理区域已排除'
        self.scan_status.config(text=report + f' · {len(self.candidate_rows)} 条术语候选')

    def refresh_candidates(self):
        self.candidates.delete(*self.candidates.get_children())
        self.candidate_rows.clear()
        saved = {row[1] for row in self.original.values() if row[0] == self.path}
        for item in self.found:
            if item.abbreviation in saved:
                continue
            evidence = item.evidence
            iid = self.candidates.insert('', 'end', values=(item.abbreviation, evidence.expansion or '文中未找到展开式',
                                            '', evidence.page + 1, '有同名项' if item.dictionary_meaning else '未收录'))
            self.candidate_rows[iid] = item
        if not self.definition_job:
            self.load_definition_translations(self.reader.provider, self.definition_sources())
        self.update_definition_rows()
        self.show_evidence()

    def definition_sources(self):
        return tuple(dict.fromkeys(item.evidence.expansion for item in self.candidate_rows.values()
                                   if item.evidence.expansion))

    def load_definition_translations(self, provider, sources):
        if provider != self.definition_provider:
            self.definition_errors.clear()
        self.definition_provider = provider
        self.definition_translations = {}
        for source in sources:
            if translation := self.reader.cached_translation(provider, source, {}):
                self.definition_translations[source] = ' '.join(translation.split())

    def update_definition_rows(self, source=None):
        for iid, item in self.candidate_rows.items():
            expansion = item.evidence.expansion
            if source is None or expansion == source:
                value = self.definition_translations.get(expansion)
                if not value:
                    value = '翻译失败' if expansion in self.definition_errors else '待翻译' if expansion else '待确认'
                self.candidates.set(iid, 'translation', value)
        enabled = not self.definition_job and any(item.evidence.expansion for item in self.candidate_rows.values())
        self.translate_definitions.state(['!disabled'] if enabled else ['disabled'])

    def start_definition_translation(self):
        sources = self.definition_sources()
        if self.definition_job or not sources:
            return
        provider = self.reader.provider
        label = self.reader.provider_label.get()
        self.load_definition_translations(provider, sources)
        pending = [source for source in sources if source not in self.definition_translations]
        for source in pending:
            self.definition_errors.pop(source, None)
        if not pending:
            self.update_definition_rows()
            self.show_evidence()
            self.definition_status.config(text=f'{label} · 已显示 {len(sources)} 条缓存译法')
            return
        job = threading.Event()
        self.definition_job = job
        self.update_definition_rows()
        self.show_evidence()
        total = len(pending)
        self.definition_status.config(text=f'{label} · 正在翻译释义 0/{total}')

        def work():
            failures = 0
            for index, source in enumerate(pending, 1):
                if job.is_set():
                    return
                try:
                    result = self.reader.translate_paragraph(source, provider, {})
                    error = None
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                    result, error = '', str(exc)
                    failures += 1
                if job.is_set():
                    return
                self.reader.after(0, self.receive_definition_translation, job, provider, source, result, error)
                self.reader.after(0, self.definition_translation_progress, job, f'{label} · 正在翻译释义 {index}/{total}')
            message = f'{label} · 已显示 {len(sources)-failures} 条译法'
            if failures:
                message += f' · {failures} 条失败，可重试'
            self.reader.after(0, self.finish_definition_translation, job, message)
        threading.Thread(target=work, daemon=True).start()

    def receive_definition_translation(self, job, provider, source, result, error):
        if self.definition_job is not job:
            return
        if error is None:
            self.reader.cache_translation(provider, source, result)
            self.definition_translations[source] = ' '.join(result.split())
        else:
            self.definition_errors[source] = error
        self.update_definition_rows(source)
        selected = self.candidates.selection()
        if selected and self.candidate_rows[selected[0]].evidence.expansion == source:
            self.show_evidence()

    def definition_translation_progress(self, job, message):
        if self.definition_job is job:
            self.definition_status.config(text=message)

    def finish_definition_translation(self, job, message):
        if self.definition_job is job:
            self.definition_job = None
            self.update_definition_rows()
            self.definition_status.config(text=message)

    def show_evidence(self, event=None):
        selected = self.candidates.selection()
        self.preview.config(state='normal')
        self.preview.delete('1.0', 'end')
        if selected:
            item = self.candidate_rows[selected[0]]
            evidence = item.evidence
            self.preview.insert('end', f'正文 · 第 {evidence.page+1} 页 · {evidence.context}')
            if translation := self.definition_translations.get(evidence.expansion):
                self.preview.insert('end', '\n中文译法 · ' + translation)
            elif error := self.definition_errors.get(evidence.expansion):
                self.preview.insert('end', '\n释义翻译失败 · ' + error)
            if item.dictionary_meaning:
                self.preview.insert('end', '\n词典同名项 · ' + item.dictionary_meaning)
        self.preview.config(state='disabled')

    def jump_to_evidence(self):
        selected = self.candidates.selection()
        if not selected:
            return
        if self.reader.path != self.path:
            self.message.config(text='请先在阅读器中打开这篇论文。')
            return
        evidence = self.candidate_rows[selected[0]].evidence
        self.reader.jump(evidence.page, evidence.y)
        self.reader.lift()

    def add_candidates(self, event=None):
        self.finish_cell()
        existing = {row[1] for row in self.values.values() if row[0] == self.path}
        rows = []
        for iid in self.candidates.selection():
            item = self.candidate_rows[iid]
            if item.abbreviation not in existing:
                translation = self.definition_translations.get(item.evidence.expansion, '')
                rows.append(self.insert_row((self.path, item.abbreviation, translation)))
                existing.add(item.abbreviation)
        if rows:
            self.tabs.select(self.saved_tab)
            self.entries.selection_set(rows)
            self.begin_cell(rows[0], 2)
            self.message.config(text='确认或补充译法后，点击「保存修改」。')
        return 'break'


