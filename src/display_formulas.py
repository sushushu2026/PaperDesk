"""Find numbered display equations using both PDF text and rendered geometry."""
from dataclasses import dataclass
from functools import lru_cache
import re

import pymupdf as pdf

from page_text import column_gutter, reading_lines
from reading_tools import inline_formula_regions


@dataclass
class DisplayFormula:
    crop: pdf.Rect
    region: pdf.Rect
    number: str


def numbered_formulas(page):
    lines = [(pdf.Rect(line['bbox']), ''.join(span['text'] for span in line['spans']).strip())
             for block in page.get_text('dict', flags=pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES)['blocks']
             for line in block['lines']]
    numbers = [(box, match[1]) for box,text in lines
               if (match := re.fullmatch(r'\(\s*(\d{1,4}[a-z]?)\s*\)',text,flags=re.I))]
    if not numbers:
        return []
    area = page.rect * page.derotation_matrix
    gutter = column_gutter(page, reading_lines(page))
    ink = [pdf.Rect(bounds) for kind,bounds,*_ in page.get_bboxlog()
           if kind in ('fill-text','ignore-text','fill-image','fill-imgmask','fill-path','stroke-path')]
    ink.extend(box for box, _ in lines)
    results = []
    for marker, number in numbers:
        side = area
        if gutter is not None:
            side = pdf.Rect(area.x0, area.y0, gutter, area.y1) if marker.x1<gutter else (
                pdf.Rect(gutter, area.y0, area.x1, area.y1))
        prose = [box for box,text in lines if side.x0 <= box.x0 < box.x1 <= side.x1+2
                 and len(re.findall('[A-Za-z]{3,}',text))>=3]
        if not prose:
            continue
        edge = max(box.x1 for box in prose)
        if marker.x0 < side.x0+side.width*.54 or abs(edge-marker.x1)>max(14,side.width*.10):
            continue
        above = max((box.y1 for box in prose if box.y1 <= marker.y0+1), default=area.y0)
        below = min((box.y0 for box in prose if box.y0 >= marker.y1-1), default=area.y1)
        y0 = max(above+.6, marker.y0-70)
        y1 = min(below-.6, marker.y1+37)
        for other,_ in numbers:
            if other!=marker and abs(other.x1-marker.x1)<18:
                if other.y1<=marker.y0:
                    y0=max(y0,other.y1+1)
                elif other.y0>=marker.y1:
                    y1=min(y1,other.y0-1)
        envelope = pdf.Rect(side.x0,y0,marker.x0-1,y1)
        if not envelope.is_valid or envelope.is_empty:
            continue
        detected = pdf.Rect()
        for box in ink:
            if (not box.is_empty and box.height < 34 and box.width < envelope.width
                    and envelope.contains((box.tl+box.br)/2)):
                detected |= box & envelope
        if detected.width < 18 or detected.height < 4:
            continue
        crop = (detected + (-1.5,-1.8,1.5,1.8)) & envelope
        results.append(DisplayFormula(crop,crop | marker,number))
    return sorted(results,key=lambda item:(item.region.x0>=gutter if gutter else False,item.region.y0))


def selected_displays(displays, selection):
    return [item for item in displays
            if item.crop.intersects(selection)
            and ((item.crop & selection).get_area() >= .46*item.crop.get_area()
                 or selection.contains((item.region.br.x-2,(item.region.y0+item.region.y1)/2)))]


def formula_is_saved(box, saved):
    return any((box & previous).get_area() >= .8 * box.get_area() for previous in saved)


def formula_targets(page, selection=None, saved=(), manual=False, kind=None):
    displays = numbered_formulas(page)
    selected = displays if selection is None else selected_displays(displays, selection)
    if manual:
        return selected or ([selection] if selection is not None and not selection.is_empty else [])

    result = [] if kind == "inline" else [item for item in selected if not formula_is_saved(item.region, saved)]
    if kind != "numbered":
        result.extend(box for box in inline_formula_regions(page)
                      if (selection is None or selection.contains((box.tl + box.br) / 2))
                      and not any(box.intersects(item.region) for item in displays)
                      and not formula_is_saved(box, saved))
    return result


@lru_cache(maxsize=32)
def page_formula_targets(path, file_version, index):
    with pdf.open(path) as document:
        return formula_targets(document[index])


def selection_formula_targets(path, file_version, regions):
    """Run in the PDF worker process, caching the expensive page analysis."""
    found = {}
    for index, selection, saved in regions:
        targets = page_formula_targets(path, file_version, index)
        displays = selected_displays([item for item in targets if isinstance(item, DisplayFormula)], selection)
        candidates = [item for item in displays if not formula_is_saved(item.region, saved)]
        candidates.extend(box for box in targets if isinstance(box, pdf.Rect)
                          and selection.contains((box.tl + box.br) / 2) and not formula_is_saved(box, saved))
        if candidates:
            found[index] = candidates
    return found


def with_equation_number(text, target):
    value = text.strip()
    if value and isinstance(target, DisplayFormula):
        value = re.sub(r'\\tag\{[^}]*\}\s*$', '', value).rstrip()
        return value + r'\tag{' + target.number + '}'
    return value
