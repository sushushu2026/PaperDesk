"""Coordinate-based selection and export for born-digital papers."""
from collections import defaultdict
from statistics import median
import re

import pymupdf as pdf


GREEK_GLYPHS = {'Delta': 'Δ', 'Delta1': 'Δ', 'Sigma': 'Σ', 'Sigma1': 'Σ',
                'alpha': 'α', 'beta': 'β', 'gamma': 'γ', 'delta': 'δ',
                'sigma': 'σ', 'omega': 'ω', 'mu': 'μ'}
LIGATURES = str.maketrans({'ﬀ': 'ff', 'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬃ': 'ffi', 'ﬄ': 'ffl'})


def missing_greek_mappings(page):
    """Recover control codes explicitly named by a Type 1 font's Encoding."""
    mappings = {}
    for xref, _, kind, font, *_ in page.get_fonts():
        if kind != 'Type1':
            continue
        source, encoding = page.parent.xref_get_key(xref, 'Encoding')
        if source == 'xref':
            encoding = page.parent.xref_object(int(encoding.split()[0]))
        differences = re.search(r'/Differences\s*\[([^]]+)\]', encoding)
        if not differences:
            continue
        code = 0
        for token in re.findall(r'/[\w.]+|\d+', differences[1]):
            if token[0] != '/':
                code = int(token)
                continue
            if 0 < code < 32 and token[1:] in GREEK_GLYPHS:
                mappings.setdefault(font.split('+')[-1], {})[chr(code)] = GREEK_GLYPHS[token[1:]]
            code += 1
    return mappings


def protect_delta_sigma(chars):
    result = []
    for box, value, baseline in chars:
        if value == 'Σ' and result and result[-1][1] == 'Δ' and box.x0 - result[-1][0].x1 < 3:
            prior, _, y = result.pop()
            result.append((prior | box, r'⟦\Delta\Sigma⟧', y))
        else:
            result.append((box, value, baseline))
    return result


def reading_lines(page, formulas=(), mark_math=False):
    lines = []
    mappings = missing_greek_mappings(page)
    for block in page.get_text("rawdict", flags=pdf.TEXTFLAGS_RAWDICT & ~pdf.TEXT_PRESERVE_IMAGES)["blocks"]:
        for line in block["lines"]:
            chars = [(pdf.Rect(c["bbox"]), mappings.get(span["font"], {}).get(c["c"], c["c"]), c["origin"][1], span["size"])
                     for span in line["spans"] for c in span["chars"]]
            if chars:
                lines.append(protect_delta_sigma(native_scripts(chars)) if mark_math else [char[:3] for char in chars])
    middle = (page.rect * page.derotation_matrix).width / 2
    def column(line):
        left, right = min(c[0].x0 for c in line), max(c[0].x1 for c in line)
        if left < middle - 20 and right > middle + 20:
            return -1
        return int((left + right) / 2 >= middle)
    groups = defaultdict(list)
    for line in lines:
        groups[column(line)].append(line)
    for side in (0, 1):
        merged = []
        for line in sorted(groups[side], key=lambda line: (line[0][2], line[0][0].x0)):
            neighbor = next((row for row in reversed(merged[-4:])
                             if abs(row[0][2] - line[0][2]) < 1.6
                             and max(c[0].x1 for c in row) <= line[0][0].x0 + 1), None)
            if neighbor is None:
                merged.append(line)
            else:
                neighbor.extend(line)
        groups[side] = merged
    for x0, y0, x1, y1, value in formulas:
        if mark_math:
            value = '⟦' + value + '⟧'
        box = pdf.Rect(x0, y0, x1, y1)
        side = int((x0 + x1) / 2 >= middle)
        if re.search(r'\\tag\{[^}]+\}(?:⟧)?$', value):
            for key, lines in groups.items():
                filtered = [[entry for entry in line
                             if not box.contains((entry[0].tl + entry[0].br) / 2)] for line in lines]
                groups[key] = [line for line in filtered if line]
            groups[side].append([(box, value, y1)])
            continue
        nearby = [line for line in groups[side] if abs(line[0][2] - y1) <= max(7, box.height)
                  and min(abs(c[0].x0 - x1) for c in line) < 65]
        if nearby:
            line = min(nearby, key=lambda line: abs(line[0][2] - y1)
                       + min(abs(c[0].x0 - x1) for c in line) / 20)
            baseline = line[0][2]
            line[:] = [entry for entry in line
                       if not box.contains((entry[0].tl + entry[0].br) / 2)]
            line.append((box, value, baseline))
            line.sort(key=lambda c: c[0].x0)
        else:
            groups[side].append([(box, value, y1)])
    for lines in groups.values():
        lines.sort(key=lambda line: (round(line[0][2], 1), line[0][0].x0))
    return groups


def native_scripts(chars):
    baseline = median(char[2] for char in chars)
    size = median(char[3] for char in chars)
    output = []
    pending = []
    kind = None
    for box, value, y, glyph_size in chars:
        offset = y-baseline
        script = ('_' if offset > 0 else '^') if (
            value.isalnum() and .09*size < abs(offset) < .70*size and glyph_size <= .91*size
        ) else None
        if script and output and (output[-1][1].isalnum() or pending) and (
                -(size*.5) <= box.x0-(pending[-1][0].x1 if pending else output[-1][0].x1) <= size*.29
                and (kind is None or kind==script)):
            pending.append((box,value))
            kind = script
            continue
        if pending:
            base, name, base_y = output.pop()
            expanded = pdf.Rect(base)
            for region, _ in pending:
                expanded |= region
            output.append((expanded, '⟦'+name+kind+'{'+''.join(token for _,token in pending)+'}⟧', base_y))
            pending = []
            kind = None
        output.append((box,value,y))
    if pending:
        base, name, base_y = output.pop()
        expanded = pdf.Rect(base)
        for region, _ in pending:
            expanded |= region
        output.append((expanded, '⟦'+name+kind+'{'+''.join(token for _,token in pending)+'}⟧', base_y))
    return output


def readable_math(value):
    for pattern, replacement in ((r'\\(?:left|right)\b', ''), (r'\\(?:mathrm|text|mathbf)\s*\{([^{}]*)\}', r'\1'),
                                 (r'\\alpha\b', 'α'), (r'\\beta\b', 'β'), (r'\\omega\b', 'ω'),
                                 (r'\\times\b', '×'), (r'\\cdot\b', '·'), (r'\\,', ' ')):
        value = re.sub(pattern, replacement, value)
    value = re.sub(r'\\frac\s*\{((?:[^{}]|\{[^{}]*\})+)\}\s*\{((?:[^{}]|\{[^{}]*\})+)\}', r'(\1)/(\2)', value)
    for sigil, table in (('_', str.maketrans('0123456789aeijklmnoprstuvx', '₀₁₂₃₄₅₆₇₈₉ₐₑᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ')),
                         ('^', str.maketrans('0123456789', '⁰¹²³⁴⁵⁶⁷⁸⁹'))):
        def script(match):
            original = (match[1] or match[2]).replace(' ', '')
            converted = original.translate(table)
            return converted if all(a != b for a, b in zip(original, converted)) else sigil + '(' + original + ')'
        value = re.sub(re.escape(sigil) + r'(?:\{([^{}]+)\}|([a-zA-Z0-9]))', script, value)
    return value.strip()


def paragraph_text(rows, reference, with_boxes=False):
    if not rows:
        return ("", []) if with_boxes else ""
    gaps = [b[0][2] - a[0][2] for a, b in zip(reference, reference[1:])
            if 3 < b[0][2] - a[0][2] < 24]
    leading = median(gaps) if gaps else 12
    left = min(row[0][0].x0 for row in reference)
    paragraphs = []
    paragraph_boxes = []
    boxes = []
    paragraph = ""
    previous = None
    previous_heading = False
    for row in rows:
        words = []
        line_boxes = []
        for index, (box, value, _) in enumerate(row):
            if index:
                before, prior, _ = row[index - 1]
                gap = box.x0 - before.x1
                if gap > 1.2 or ((value.startswith('⟦') or prior.endswith('⟧')) and value not in ',.;:!?)]'):
                    words.append(' ')
                    line_boxes.append(None)
            clean = value.replace('\u00ad', '').translate(LIGATURES)
            words.append(clean)
            line_boxes.extend([box] * len(clean))
        raw = ''.join(words)
        normalized = list(re.finditer(r'\s+|[^\s]', raw))
        if normalized and normalized[0].group().isspace():
            normalized.pop(0)
        if normalized and normalized[-1].group().isspace():
            normalized.pop()
        line = ''.join(' ' if match.group().isspace() else match.group() for match in normalized)
        mapped = [line_boxes[match.start()] for match in normalized]
        if not line:
            continue
        heading = bool(re.fullmatch(r'⟦.*\\tag\{[^}]+\}⟧', line) or re.fullmatch(r'(?:[IVXLCDM]+|[A-Z]|\d+)\.[ \t]+[A-Za-z][A-Za-z0-9 /–-]{0,75}',line))
        if previous and (heading or previous_heading or row[0][2] - previous[0][2] > leading * 1.48
                         or (row[0][0].x0 - left > 7 and paragraph.endswith(('.', '!', '?')))):
            paragraphs.append(paragraph)
            paragraph_boxes.append(boxes)
            paragraph = ""
            boxes = []
        if re.search(r'[A-Za-z]{2}-$', paragraph) and re.match(r'[a-z]', line):
            paragraph = paragraph[:-1] + line
            boxes = boxes[:-1] + mapped
        else:
            paragraph = (paragraph + ' ' + line).strip()
            boxes = boxes + ([None] if boxes else []) + mapped
        previous = row
        previous_heading = heading
    parts = [(part, locations) for part, locations in zip([*paragraphs, paragraph], [*paragraph_boxes, boxes]) if part]
    text = '\n\n'.join(part for part, _ in parts)
    if not with_boxes:
        return text
    return text, [box for index, (_, locations) in enumerate(parts)
                  for box in ([None, None] if index else []) + locations]


def line_bounds(lines):
    return {id(line): pdf.Rect(min(box.x0 for box, _, _ in line), min(box.y0 for box, _, _ in line),
                               max(box.x1 for box, _, _ in line), max(box.y1 for box, _, _ in line))
            for line in lines}


def closest_glyph(lines, bounds, point, use_center):
    def distance(box):
        return (max(box.x0 - point.x, point.x - box.x1, 0) ** 2
                + max(box.y0 - point.y, point.y - box.y1, 0) ** 2)

    best = (float('inf'), 0, 0, 0)
    for lower_bound, i in sorted((distance(bounds[id(line)]), i) for i, line in enumerate(lines)):
        if lower_bound > best[0]:
            break
        best = min(best, min((distance(box), abs(point.x - ((box.x0 + box.x1) / 2 if use_center else box.x0)), i, j)
                             for j, (box, _, _) in enumerate(lines[i])))
    return best


def select(page, groups, start, end, bounds, with_text=True):
    start, end = (pdf.Point(*point) * page.derotation_matrix for point in (start, end))
    candidates = [(closest_glyph(lines, bounds, start, True), side) for side, lines in groups.items() if lines]
    if not candidates:
        return "", []
    hit, side = min(candidates, key=lambda item: (item[0][0], item[1]))
    lines = groups[side]
    (first, a), (last, b) = sorted((hit[2:], closest_glyph(lines, bounds, end, True)[2:]))
    selected = [lines[i][a if i == first else 0:b + 1 if i == last else None]
                for i in range(first, last + 1)]
    matrix = page.rotation_matrix
    return (paragraph_text(selected, lines) if with_text else '',
            [box * matrix for line in selected for box, _, _ in line])


def select_across(page, lines, start, end, bounds, with_text=True):
    if not lines:
        return '', []

    def nearest(point):
        point = pdf.Point(*point) * page.derotation_matrix
        return closest_glyph(lines, bounds, point, False)[2:]

    first, a = nearest(start) if start else (0, 0)
    last, b = nearest(end) if end else (len(lines) - 1, None)
    rows = [lines[i][a if i == first else 0:b + 1 if i == last and b is not None else None]
            for i in range(first, last + 1)]
    matrix = page.rotation_matrix
    return (paragraph_text(rows, lines) if with_text else '',
            [box * matrix for line in rows for box, _, _ in line])


def ordered_lines(groups):
    pending = [list(groups[side]) for side in (0, 1)]
    ordered = []
    for span in groups[-1]:
        for index, lines in enumerate(pending):
            split = next((i for i, line in enumerate(lines) if line[0][2] >= span[0][2]), len(lines))
            ordered.extend(lines[:split])
            pending[index] = lines[split:]
        ordered.append(span)
    for lines in pending:
        ordered.extend(lines)
    return ordered


def column_gutter(page, groups):
    if page.rotation:
        return None
    width = page.rect.width
    left = [max(box.x1 for box,_,_ in line) for line in groups[0]
            if max(box.x1 for box,_,_ in line)-min(box.x0 for box,_,_ in line)>width*.16]
    right = [min(box.x0 for box,_,_ in line) for line in groups[1]
             if max(box.x1 for box,_,_ in line)-min(box.x0 for box,_,_ in line)>width*.16]
    if len(left)<3 or len(right)<3:
        return None
    edge_left, edge_right = median(left), median(right)
    return (edge_left+edge_right)/2 if 2 < edge_right-edge_left < width*.17 else None


def page_body(page, groups):
    height = (page.rect * page.derotation_matrix).height
    result = defaultdict(list)
    for side, lines in groups.items():
        for line in lines:
            y = line[0][2]
            text = ''.join(item[1] for item in line).strip()
            letters = [char for char in text if char.isalpha()]
            running_header = (
                text.isdigit() or text.startswith('IEEE TRANSACTIONS')
                or (len(letters) > 20 and sum(char.isupper() for char in letters) / len(letters) > .82)
            )
            publisher_footer = (text.isdigit() or '©' in text or
                                text.startswith(('Authorized licensed use', 'See https://www.ieee.org/publications/rights')))
            if (y < height * .065 and running_header) or (y > height * .90 and publisher_footer):
                continue
            result[side].append(line)
    return result


def rebuild_page(page, formulas):
    groups = reading_lines(page, formulas)
    if page.rotation or not groups or not (formulas or (len(groups[0]) > 4 and len(groups[1]) > 4)):
        return False
    document = page.parent
    pixmap = page.get_pixmap(dpi=220, annots=False)
    empty = document.get_new_xref()
    document.update_object(empty, "<<>>")
    document.update_stream(empty, b"")
    page.set_contents(empty)
    page.insert_image(page.rect, pixmap=pixmap)
    font = pdf.Font("helv")
    shape = page.new_shape()
    for line in ordered_lines(groups):
        for box, value, baseline in line:
            if not any(value.splitlines()) or box.is_empty:
                continue
            size = max(1, box.height * .76)
            origin = pdf.Point(box.x0, baseline)
            scale = box.width / max(font.text_length(value, fontsize=size), .01)
            shape.insert_text(origin, value, fontsize=size, render_mode=3,
                              morph=(origin, pdf.Matrix(scale, 1)))
    shape.commit()
    return True
