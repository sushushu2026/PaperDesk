"""Find printable duplicate PDFs without changing files or the library."""
from collections import defaultdict
import hashlib
from pathlib import Path

import pymupdf


def page_digest(page, dpi):
    pixmap = page.get_pixmap(dpi=dpi, alpha=False, annots=False)
    digest = hashlib.sha256()
    digest.update(repr((tuple(page.rect), pixmap.width,pixmap.height)).encode('ascii'))
    digest.update(pixmap.samples)
    return digest.digest()


def find_duplicates(paths):
    quick = defaultdict(list)
    unreadable = 0
    for path in sorted(set(paths), key=str.casefold):
        try:
            with pymupdf.open(path) as document:
                if document.needs_pass or not len(document):
                    unreadable += 1
                    continue
                quick[len(document),page_digest(document[0],48)].append(path)
        except (OSError,RuntimeError,ValueError):
            unreadable += 1
    matches = []
    for candidates in quick.values():
        if len(candidates) < 2:
            continue
        verified = defaultdict(list)
        exact = {}
        for path in candidates:
            try:
                digest = hashlib.sha256()
                with Path(path).open('rb') as stream:
                    for chunk in iter(lambda:stream.read(1024*1024),b''):
                        digest.update(chunk)
                content = digest.digest()
                if content not in exact:
                    with pymupdf.open(path) as document:
                        exact[content] = tuple(page_digest(page,144) for page in document)
                verified[exact[content]].append(path)
            except (OSError,RuntimeError,ValueError):
                unreadable += 1
        matches.extend(group for group in verified.values() if len(group)>1)
    return matches,unreadable
