"""Find document abbreviations and locate their evidence in PDF prose."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import re
import sqlite3
from time import monotonic

import pymupdf as pdf

from display_formulas import DisplayFormula, formula_is_saved, formula_targets
from math_text import FORMULA
from page_text import ordered_lines, page_body, paragraph_text, reading_lines


ABBREVIATION = re.compile(r'[A-Z][A-Z0-9]*(?:[./_-][A-Z0-9]+)*')
TOKEN = re.compile(rf'(?<![A-Za-z0-9_]){ABBREVIATION.pattern}(?![A-Za-z0-9_])')
PARENTHESIS = re.compile(r'\s*\(([^()\n]{3,140})\)')
BOUNDARY = re.compile(r'[,;:.!?()[\]\n]')
WORD = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)?")
CONNECTORS = {'a', 'an', 'and', 'by', 'for', 'in', 'of', 'on', 'the', 'to', 'with'}
ROMAN_SECTION = re.compile(r'(?:X{0,3})(?:IX|IV|V?I{0,3})')


@dataclass(frozen=True)
class Evidence:
    page: int
    y: float
    expansion: str
    context: str


@dataclass(frozen=True)
class Candidate:
    abbreviation: str
    evidence: Evidence
    occurrences: int
    dictionary_meaning: str


def initials_match(phrase, abbreviation):
    """Match a suffix of the phrase against word initials or a nested abbreviation."""
    initials = re.sub(r'[^A-Z0-9]', '', abbreviation).lower()
    words = list(WORD.finditer(phrase))
    if not words or phrase[words[-1].end():].strip():
        return ''
    end = words[-1].end()
    for word in reversed(words[-(len(initials) + 5):]):
        spelling = word[0].lower()
        if len(spelling) > 1 and word[0].isupper() and initials.endswith(spelling):
            initials = initials[:-len(spelling)]
        elif initials.endswith(spelling[0]):
            initials = initials[:-1]
        elif word.end() == end or spelling not in CONNECTORS:
            return ''
        if not initials:
            expansion = phrase[word.start():end]
            return expansion if re.search(r'[a-z]{2}', expansion) else ''
    return ''


def expansion_for(text, token):
    start, end = token.span()
    before = text[max(0, start-170):start].rstrip()
    tail = text[end:end+145].lstrip()
    if before.endswith('(') and tail.startswith(')'):
        return initials_match(BOUNDARY.split(before[:-1])[-1], token[0])
    if parenthetical := PARENTHESIS.match(tail):
        phrase = parenthetical[1].strip()
        if initials_match(phrase, token[0]) == phrase:
            return phrase
    return ''


def prose_with_locations(page, excluded):
    groups = page_body(page, reading_lines(page, mark_math=True))
    rows = []
    for row in ordered_lines(groups):
        bounds = pdf.Rect()
        for box, _, _ in row:
            bounds |= box
        nearby = [region for region in excluded if bounds.intersects(region)]
        filtered = []
        in_formula = False
        for box, value, baseline in row:
            center = (box.tl + box.br) / 2
            hidden = bool(FORMULA.fullmatch(value)) or any(region.contains(center) for region in nearby)
            if not hidden or not in_formula:
                filtered.append((box, '⟦…⟧' if hidden else value, baseline))
            in_formula = hidden
        rows.append(filtered)
    prose, locations = paragraph_text(rows, rows, with_boxes=True)
    return FORMULA.sub(lambda match: ';' + ' ' * (len(match[0]) - 1), prose), locations


def collect_evidence(text, locations, page, occurrences, examples, definitions):
    for token in TOKEN.finditer(text):
        short = token[0]
        if sum(char.isalpha() for char in short) < 2 or len(short) > 18:
            continue
        start, end = token.span()
        expansion = expansion_for(text, token)
        before = text[max(0, start-108):start].rsplit('\n\n', 1)[-1]
        after = text[end:end+105].split('\n\n', 1)[0]
        context = ' '.join((before + short + after).split())
        if not expansion and (ROMAN_SECTION.fullmatch(short) or not re.search(r'[a-z]{2}', context)):
            continue
        location = locations[start]
        y = (location.tl * page.rotation_matrix).y if location is not None else 0
        evidence = Evidence(page.number, y, expansion, context)
        occurrences[short] += 1
        examples.setdefault(short, evidence)
        if expansion:
            key = normalized_words(expansion)
            definitions[short].setdefault(key, evidence)


def normalized_words(text):
    return ' '.join(re.findall(r'[a-z0-9]+', text.casefold()))


def filter_candidates(dictionary, occurrences, examples, definitions):
    candidates = []
    with sqlite3.connect(dictionary.as_uri() + '?mode=ro', uri=True) as db:
        for short, count in occurrences.items():
            row = db.execute('SELECT meaning FROM words WHERE word=?', (short.casefold(),)).fetchone()
            meaning = (row[0] or '') if row else ''
            dictionary_words = f' {normalized_words(meaning)} '
            if short in definitions:
                candidates.extend(Candidate(short, evidence, count, meaning)
                                  for key, evidence in definitions[short].items() if f' {key} ' not in dictionary_words)
            elif not row:
                candidates.append(Candidate(short, examples[short], count, ''))
    return sorted(candidates, key=lambda item: (not item.evidence.expansion, -item.occurrences,
                                                item.evidence.page, item.abbreviation))


def scan_document(path, dictionary, saved, stop, progress):
    with pdf.open(path) as document:
        totals, processed = Counter(), Counter()
        occurrences, examples, definitions = Counter(), {}, defaultdict(dict)
        for page in document:
            if stop is not None and stop.is_set():
                return
            previous = saved.get(page.number, ())
            regions = list(previous)
            for target in formula_targets(page):
                numbered = isinstance(target, DisplayFormula)
                region = target.region if numbered else target
                kind = 'numbered' if numbered else 'inline'
                totals[kind] += 1
                processed[kind] += formula_is_saved(region, previous)
                regions.append(region)
            text, locations = prose_with_locations(page, regions)
            collect_evidence(text, locations, page, occurrences, examples, definitions)
            progress('检查公式并扫描正文', page.number + 1, len(document))
    return filter_candidates(dictionary, occurrences, examples, definitions), totals, processed


def scan_in_process(path, dictionary, saved, output):
    last_update = 0

    def progress(action, done, total):
        nonlocal last_update
        now = monotonic()
        if done == total or now - last_update >= .15:
            output.send(('progress', f'{action} · {done}/{total} 页'))
            last_update = now

    try:
        output.send(('result', scan_document(path, dictionary, saved, None, progress)))
    except Exception as error:
        output.send(('error', str(error)))
    finally:
        output.close()
