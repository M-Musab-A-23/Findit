import sqlite3

import pytest

from findit.files.spelling import distance, suggest


@pytest.fixture
def db():
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE VIRTUAL TABLE words USING fts5(body, tokenize='porter unicode61 remove_diacritics 2')")
    connection.execute("CREATE VIRTUAL TABLE names USING fts5(k, tokenize='trigram')")
    bodies = ["The receipt for the machine learning assignment."] * 40 + ["Greenhouse moisture rose."] * 5 + ["One reciept here."]
    connection.executemany("INSERT INTO words VALUES(?)", [(body,) for body in bodies])
    connection.execute("INSERT INTO names VALUES('zorbulax notes.txt')")
    return connection


@pytest.mark.parametrize(("query", "expected"), [
    ("reciept", "receipt"),                        # also written that way in one document
    ("machine lerning asignment", "machine learning assignment"),
    ("Grenhouse mositure", "Greenhouse moisture"),
    ("receipt", None), ("zorbulax", None),          # a word from a file name is not a mistake
    ("asdfqwerzxcv", None), ("the file about", None), ("a1b2 99", None), ('"', None), ("", None),
])
def test_corrections_come_from_the_documents(db, query, expected):
    assert suggest(db, query, {"file", "about"}) == expected


def test_distance_counts_a_swap_once_and_stops_early():
    assert distance("reciept", "receipt", 2) == 1
    assert distance("lern", "learn", 1) == 1
    assert distance("short", "muchlonger", 2) == 3
