import re
import sqlite3
from statistics import median

import pymupdf as pdf


def single_word(text):
    candidate = text.strip(" \t\r\n.,:;!?()[]{}\"“”")
    return candidate.casefold() if re.fullmatch(r"[A-Za-z]+(?:[-'’][A-Za-z]+)*", candidate) else None


def lookup_word(database, word):
    if not database.is_file():
        return None
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as dictionary:
        row = dictionary.execute('SELECT phonetic, meaning FROM words WHERE word=?', (word,)).fetchone()
    if row:
        phonetic, meaning = row
        return word + (f'  /{phonetic}/' if phonetic else '') + '\n\n' + meaning


def complete_units(selection, context):
    complete = set()
    for text in context:
        paragraphs = re.split(r'\n\s*\n', normalize_sentence_math(text).strip())
        for index, paragraph in enumerate(paragraphs):
            for unit, _ in sentence_units(paragraph):
                if (re.search(r'[.!?]+[”"\])]?$', unit)
                        or (unit.endswith(':') and ends_complete_clause(unit[:-1]))
                        or (index < len(paragraphs) - 1 and ends_complete_clause(unit))):
                    complete.add(unit)
    picked = []
    for index, (unit, paragraph_start) in enumerate(sentence_units(selection)):
        # Delimited sentences can be complete even across layout boundaries.
        delimited = bool(re.search(r'[.!?][”"\])]?$', unit))
        starts_sentence = bool(re.match(r'["“(]*[A-Z]', unit))
        if (len(re.findall(r"[A-Za-z]+", re.sub(r"⟦[^⟧]*⟧", "", unit))) >= 6 or unit in complete or (delimited and starts_sentence and (index or ends_complete_clause(unit))) or (unit.endswith(':') and ends_complete_clause(unit[:-1]))
                or (ends_complete_clause(unit) and any(
                    sentence.startswith(unit + ' ⟦') or sentence.startswith(unit + ':')
                    for sentence in complete))):
            if len(re.findall(r'[A-Za-z]+', unit)) >= 2:
                picked.append((unit, paragraph_start))
    return picked


def ends_complete_clause(text):
    """Recognize a prose clause that ends at a layout boundary, such as a displayed equation."""
    words = re.findall(r"[A-Za-z]+(?:[-'][A-Za-z]+)*", text)
    if (len(words) < 5 or not words[0][0].isupper()
            or re.search(r'[,;:/(-]$', text)
            or (words[-1].casefold() in {
                'a', 'an', 'the', 'and', 'or', 'of', 'by', 'to', 'with', 'from', 'for', 'in',
                'on', 'at', 'that', 'as', 'is', 'are', 'be', 'can', 'which', 'its'} and not re.search(r'\b(?:calculated|expressed|written|defined|obtained|given|derived|represented|estimated|computed)\s+as$', text, re.I))):
        return False
    return bool(re.search(
        r'\b(?:is|are|was|were|has|have|had|can|could|may|might|will|would|should|must|does|do|did)\s+[a-z]'
        r'|\b(?:shows?|states?|gives?|provides?|describes?|illustrates?|reduces?|increases?|depends?|uses?)\s+[a-z]',
        text, re.IGNORECASE))


def join_page_text(parts):
    joined = []
    for text in parts:
        if not text:
            continue
        if joined and re.search(r'[A-Za-z]-$', joined[-1]) and re.match('[a-z]', text):
            joined[-1] = joined[-1][:-1] + text
        elif (joined and not re.search(r'[.!?:;][”"\])]*$', joined[-1])
              and not re.match(r'(?:[A-Z]+\.|\d+[.)]|[IVX]+\.)\s', text)):
            joined[-1] += ' ' + text
        else:
            joined.append(text)
    return '\n\n'.join(joined)


def normalize_sentence_math(text):
    # Mixed glyph runs can absorb the prose punctuation after a formula.
    return re.sub(r'⟦([^⟧]*?[^.\s])([.!?])⟧(?=\s|$)', r'⟦\1⟧\2', text)


def sentence_units(text):
    """Keep paragraph boundaries and avoid splitting common paper abbreviations."""
    for paragraph in re.split(r'\n\s*\n', normalize_sentence_math(text).strip()):
        start = 0
        for match in re.finditer(r'⟦[^⟧]*⟧|(?:[.!?]+(?:[”"\])])?|:)(?=\s|$)', paragraph):
            if match.group().startswith('⟦'):
                continue
            before = paragraph[start:match.end()]
            if match.group() == ':' and not ends_complete_clause(before.strip()[:-1]):
                continue
            if re.search(r'\b(?:Fig|Eq|Sec|Ref|Dr|et al|e\.g|i\.e|[A-Z])\.$', before):
                continue
            yield before.strip(), start == 0
            start = match.end()
        if remainder := paragraph[start:].strip():
            yield remainder, start == 0


def formula_regions(page, region):
    """Find line-sized image groups while keeping nearby prose out of the crop."""
    words = [pdf.Rect(*item[:4]) for item in page.get_text('words')
             if re.fullmatch(r"[A-Za-z]{2,}(?:[-'][A-Za-z]+)*[.,;:]?", item[4])]
    line_height = median([box.height for box in words]) if words else 12
    candidates = []
    for item in page.get_image_info():
        box = pdf.Rect(item['bbox'])
        if not region.contains((box.tl + box.br) / 2) or box.height > line_height * 2.2:
            continue
        if box.width > region.width * 1.25 or box.is_empty:
            continue
        if any((word & box).get_area() > box.get_area() * .55 for word in words):
            continue
        candidates.append(box)
    groups = []
    for box in sorted(candidates, key=lambda item: item.x0):
        previous = next((item for item in reversed(groups)
                         if abs((item.y0 + item.y1 - box.y0 - box.y1) / 2) < line_height * .55
                         and box.x0 - item.x1 <= 4
                         and not any((pdf.Rect(item.x1, min(item.y0, box.y0), box.x0, max(item.y1, box.y1)) & w).get_area() > 2 for w in words)), None)
        if previous is None:
            groups.append(box)
        else:
            previous.include_rect(box)
    return sorted(merge_fractions(page, groups, words), key=lambda box: (box.y0, box.x0))


def merge_fractions(page, groups, words):
    """Keep a fraction's top, bar and bottom together for OCR."""
    if len(groups) < 2:
        return groups
    groups = list(groups)
    for drawing in page.get_drawings():
        bar = drawing['rect']
        if bar.width < 7 or bar.height > 1.1:
            continue

        def aligned(box):
            overlap = min(bar.x1, box.x1)-max(bar.x0, box.x0)
            return overlap >= .55*min(bar.width,box.width)

        top = [box for box in groups if -.7 <= bar.y0-box.y1 <= 6 and aligned(box)]
        bottom = [box for box in groups if -.7 <= box.y0-bar.y1 <= 6 and aligned(box)]
        if not top or not bottom:
            continue
        consumed = [*top, *bottom]
        combined = pdf.Rect(bar)
        for box in consumed:
            combined |= box
        # Include immediately adjacent symbols, such as the equality and left-hand term.
        for box in sorted(groups, key=lambda item: item.x1, reverse=True):
            if box in consumed or not (-.8 <= combined.x0-box.x1 <= 8):
                continue
            if not (box.y0-.7 <= bar.y0 <= box.y1+.7):
                continue
            between = pdf.Rect(box.x1, box.y0, combined.x0, box.y1)
            if any((between & word).get_area() > 1 for word in words):
                continue
            consumed.append(box)
            combined |= box
        groups = [box for box in groups if box not in consumed] + [combined]
    return groups


def inline_formula_regions(page):
    """Find candidates with the same page geometry for batch and selection OCR."""
    area = page.rect * page.derotation_matrix
    candidates = [box for box in formula_regions(page, area)
                  if box.height >= 2 and box.width <= min(area.width * .5, max(100, box.height * 24))]
    candidates.extend(box for box in scanned_subscript_regions(page, area)
                      if not any(box.intersects(image) for image in candidates))
    return sorted(candidates, key=lambda box: (box.y0, box.x0))


def scanned_subscript_regions(page, region):
    """Locate assignment variables whose scan overlay substituted a comma for a subscript."""
    area = page.rect * page.derotation_matrix
    if not any((pdf.Rect(image['bbox']) & area).get_area() >= .75*area.get_area()
               for image in page.get_image_info()):
        return []
    if not any(item[0]=='ignore-text' for item in page.get_bboxlog()):
        return []
    boxes = []
    for block in page.get_text('rawdict', flags=pdf.TEXTFLAGS_RAWDICT & ~pdf.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block['lines']:
            chars = [char for span in line['spans'] for char in span['chars']]
            source = ''.join(char['c'] for char in chars)
            for match in re.finditer(r'(?<![A-Za-z])([A-Z]{1,3},)(?=\s*=)', source):
                box = pdf.Rect()
                for char in chars[match.start():match.end()]:
                    box |= pdf.Rect(char['bbox'])
                if region.contains((box.tl+box.br)/2):
                    boxes.append(box + (-.4,-1,.35,2.7))
    return boxes
