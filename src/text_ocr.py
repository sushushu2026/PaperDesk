import base64
import json
import os
import subprocess
import tempfile
from pathlib import Path
from statistics import median
import re


def recognize_text(package, image, gutter=None):
    worker = (package / 'text_ocr.ps1').read_text(encoding='utf-8-sig')
    command = base64.b64encode(worker.encode('utf-16-le')).decode('ascii')
    with tempfile.TemporaryDirectory(prefix='moye-text-') as directory:
        crop = Path(directory) / 'selection.png'
        result = Path(directory) / 'result.json'
        crop.write_bytes(image)
        env = dict(os.environ, MOYE_OCR_IMAGE=str(crop), MOYE_OCR_RESULT=str(result))
        process = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', command],
                                 env=env, capture_output=True, timeout=60,
                                 creationflags=subprocess.CREATE_NO_WINDOW)
        if process.returncode or not result.is_file():
            raise RuntimeError('Windows 文字识别未完成，请检查系统是否安装了 OCR 语言包。')
        return ocr_paragraphs(json.loads(result.read_text(encoding='utf-8')), gutter)


def ocr_paragraphs(lines, gutter=None):
    rows = []
    for line in lines:
        if line:
            words = sorted(line, key=lambda word: word['x'])
            height = max(1, median(word['h'] for word in words))
            spans = [[]]
            for word in words:
                if spans[-1]:
                    previous_end = spans[-1][-1]['x'] + spans[-1][-1]['w']
                    if (word['x']-previous_end > 2.2*height
                            or (gutter is not None and previous_end <= gutter <= word['x']
                                and word['x']-previous_end > height*.30)):
                        spans.append([])
                spans[-1].append(word)
            for span in spans:
                text = ' '.join(word['text'] for word in span).strip()
                if text:
                    rows.append((min(word['y'] for word in span), span[0]['x'],
                                 max(word['x']+word['w'] for word in span), height, text))
    if not rows:
        return ''
    height = max(1, median(row[3] for row in rows))
    center = gutter if gutter is not None else (min(row[1] for row in rows) + max(row[2] for row in rows)) / 2
    left = [row for row in rows if row[2] < center-height*.35]
    right = [row for row in rows if row[1] > center+height*.35]
    if left and right and (gutter is not None or (
            len(left)>=2 and len(right)>=2 and len(left)+len(right)>=len(rows)*.8
            and abs(min(row[0] for row in left)-min(row[0] for row in right)) < height*4)):
        spanning = [row for row in rows if row not in left and row not in right]
        ordered = []
        for heading in sorted(spanning):
            for group in (left, right):
                ordered.extend(wrap_rows([row for row in group if row[0] < heading[0]], height))
                group[:] = [row for row in group if row[0] >= heading[0]]
            ordered.append(heading[-1])
        return '\n\n'.join(ordered + wrap_rows(left, height) + wrap_rows(right, height))
    return '\n\n'.join(wrap_rows(rows, height))


def wrap_rows(rows, height):
    if not rows:
        return []
    rows.sort(key=lambda row: (row[0], row[1]))
    gaps = [b[0]-a[0] for a,b in zip(rows, rows[1:]) if height*.55 < b[0]-a[0] < height*2.1]
    leading = median(gaps) if gaps else height*1.3
    left = min(row[1] for row in rows)
    right = max(row[2] for row in rows)
    paragraphs = []
    paragraph = ''
    previous = None
    for top, start, end, _, text in rows:
        if previous:
            prior_top, prior_start, prior_end, _, prior_text = previous
            gap = top-prior_top
            indent = start-left > height*.75 and start-prior_start > height*.6
            short = prior_end < right-max(height*2.7,(right-left)*.22)
            if gap > leading*1.55 or (prior_text.endswith(('.', '!', '?', ':')) and (indent or short)):
                paragraphs.append(paragraph)
                paragraph = ''
        if re.search(r'[A-Za-z]{2}-$',paragraph) and re.match(r'[a-z]',text):
            paragraph = paragraph[:-1]+text
        else:
            paragraph = (paragraph+' '+text).strip()
        previous = top,start,end,height,text
    return [part for part in [*paragraphs,paragraph] if part]
