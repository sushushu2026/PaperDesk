import pymupdf as pdf

from page_text import ordered_lines, page_body, paragraph_text
from reading_tools import join_page_text


def fragments_between(document, get_lines, start_point, end_point):
    """Return the text actually crossed by a Ctrl-drag, with its page rectangles."""
    text, locations = '', []
    first_page, last_page = sorted((start_point[0], end_point[0]))
    for index in range(max(0, first_page - 1), min(len(document), last_page + 2)):
        page = document[index]
        body = page_body(page, get_lines(index))
        lines = ordered_lines(body)
        sides = {id(line): side for side, rows in body.items() for line in rows}
        ranks = {id(box): (number, offset, sides[id(line)])
                 for number,line in enumerate(lines) for offset,(box, _, _) in enumerate(line)}
        page_text, boxes = paragraph_text(lines, lines, with_boxes=True)
        if not page_text:
            continue
        combined = join_page_text((text, page_text))
        prefix_length = len(combined) - len(page_text)
        if prefix_length < len(text):
            locations = locations[:prefix_length]
        else:
            locations.extend([None] * (prefix_length - len(text)))
        locations.extend((index, box * page.rotation_matrix, *ranks[id(box)]) if box else None for box in boxes)
        text = combined
    def nearest(endpoint):
        page, coordinates = endpoint
        point = pdf.Point(*coordinates)
        return min(
            ((max(box.x0 - point.x, point.x - box.x1, 0) ** 2 + max(box.y0 - point.y, point.y - box.y1, 0) ** 2,
              abs((box.x0 + box.x1) / 2 - point.x), offset)
             for offset, entry in enumerate(locations) if entry and entry[0] == page for box in [entry[1]]),
            default=(float('inf'), 0, 0))

    start_hit, end_hit = nearest(start_point), nearest(end_point)
    if min(start_hit[0], end_hit[0]) > 25 or max(start_hit[0], end_hit[0]) == float('inf'):
        return
    first, last = sorted((start_hit[2], end_hit[2]))
    while first and (locations[first-1] == locations[first]
                     or (text[first-1].isalnum() and text[first].isalnum())):
        first -= 1
    while last+1 < len(text) and (locations[last+1] == locations[last]
                                 or (text[last+1].isalnum() and text[last].isalnum())):
        last += 1
    selected = [entry for entry in locations[first:last+1] if entry]
    if not selected:
        return
    page, _, row, glyph, side = selected[0]
    end_page, _, end_row, end_glyph, end_side = selected[-1]
    value = text[first:last+1].strip()
    yield (page,row,glyph,side,end_page,end_row,end_glyph,end_side,value), [entry[:2] for entry in selected]


def selection_fragment(document, get_lines, locations, text):
    """Preserve the exact normal drag when Ctrl adds a second selection."""
    ranks = []
    by_page = {}
    for index, box in locations:
        by_page.setdefault(index, set()).add(tuple(box))
    for index, boxes in by_page.items():
        page = document[index]
        groups = page_body(page, get_lines(index))
        sides = {id(line): side for side, rows in groups.items() for line in rows}
        for row, line in enumerate(ordered_lines(groups)):
            for glyph, (box, _, _) in enumerate(line):
                if tuple(box * page.rotation_matrix) in boxes:
                    ranks.append((index, row, glyph, sides[id(line)]))
    if ranks:
        return (*min(ranks), *max(ranks), text), locations
