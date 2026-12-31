"""Suggest a correction for a search word, using only words that the person's own documents contain."""

import re
import sqlite3


WORD = re.compile(r"[^\W\d_]{4,}")
OPEN, CLOSE = "\x02", "\x03"


def distance(left: str, right: str, limit: int) -> int:
    """Count added, missing, changed and swapped letters, giving up above the limit."""
    if abs(len(left) - len(right)) > limit:
        return limit + 1
    before, last = [], list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        row = [i]
        for j, b in enumerate(right, 1):
            cost = min(last[j] + 1, row[j - 1] + 1, last[j - 1] + (a != b))
            if i > 1 and j > 1 and a == right[j - 2] and left[i - 2] == b:
                cost = min(cost, before[j - 2] + 1)
            row.append(cost)
        if min(row) > limit:
            return limit + 1
        before, last = last, row
    return last[-1]


def _uses(db: sqlite3.Connection, word: str) -> int:
    """How often the word is used, counted up to a hundred. A file name says more than a passage does."""
    names = db.execute("SELECT count(*) FROM (SELECT 1 FROM names WHERE names MATCH ? LIMIT 100)", (f'"{word}"',)).fetchone()[0]
    texts = db.execute("SELECT count(*) FROM (SELECT 1 FROM words WHERE words MATCH ? LIMIT 100)", (f'"{word}"',)).fetchone()[0]
    return names * 3 + texts


def _stem(db: sqlite3.Connection, word: str) -> str:
    db.execute("DELETE FROM temp.spell")
    db.execute("INSERT INTO temp.spell VALUES(?)", (word,))
    return db.execute("SELECT term FROM temp.spell_terms").fetchone()[0]


def _forms(db: sqlite3.Connection, stem: str) -> set[str]:
    """The index keeps shortened words, so full words are taken from passages that have them."""
    # Shortening a shortened word again can cut it further. The second pattern still finds it.
    for pattern in (f'"{stem}"', f'"{stem}"*'):
        found = {match.lower() for row in db.execute(
            "SELECT highlight(words,0,?,?) FROM words WHERE words MATCH ? LIMIT 80", (OPEN, CLOSE, pattern))
            for match in re.findall(f"{OPEN}([^{CLOSE}]*){CLOSE}", row[0])}
        if found:
            return {form for form in found if WORD.fullmatch(form)}
    return set()


def _correct(db: sqlite3.Connection, word: str) -> str | None:
    uses = _uses(db, word)
    if uses >= 100:
        return None
    stem, needed = _stem(db, word), max(3, uses * 15)
    close = []
    for letter in dict.fromkeys(stem[:2]):
        for term, count in db.execute(
                "SELECT term,doc FROM temp.word_terms WHERE term>=? AND term<? AND doc>=?",
                (letter, chr(ord(letter) + 1), needed)):
            if term == stem:
                continue
            steps = distance(stem, term, 2)
            # A slip near the end can stop a word from being shortened, so its beginning is compared as well.
            if steps > 1 and 5 <= len(term) < len(stem):
                steps = min(steps, distance(stem[:len(term)], term, 1) + 1)
            if steps <= 2:
                close.append((steps, -count, term))
    # Two slips are only believable in a long word.
    limit = 1 if len(word) < 8 else 2
    options = [(steps, fewer, form) for _, fewer, term in sorted(close)[:24] for form in _forms(db, term)
               if (steps := distance(word, form, limit)) <= limit]
    return min(options)[2] if options else None


def suggest(db: sqlite3.Connection, query: str, skip: set[str]) -> str | None:
    """Return the query with its misspelled words replaced, or nothing when it looks right."""
    words = [match for match in WORD.finditer(query) if match[0].lower() not in skip][:8]
    if not words:
        return None
    db.execute("CREATE VIRTUAL TABLE temp.word_terms USING fts5vocab(main, words, row)")
    db.execute("CREATE VIRTUAL TABLE temp.spell USING fts5(x, tokenize='porter unicode61 remove_diacritics 2')")
    db.execute("CREATE VIRTUAL TABLE temp.spell_terms USING fts5vocab(temp, spell, row)")
    result = query
    for match in reversed(words):
        better = _correct(db, match[0].lower())
        if better and better != match[0].lower():
            better = better.capitalize() if match[0][0].isupper() else better
            result = result[:match.start()] + better + result[match.end():]
    return result if result != query else None
