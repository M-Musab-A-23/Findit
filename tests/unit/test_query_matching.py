"""Everyday queries must find plain text, code and simple plurals."""

import pytest

from findit.search.parse import parse_query
from findit.search.tokens import prose_parts, word_forms

from test_lexical import build, results


@pytest.fixture
def reader(tmp_path):
    text = "Deploy with Node.js using C# and snake_case names on example.com"
    return build(tmp_path / "generation", [
        ("code", text, True), ("prose", text, False), ("other", "a node and a js file, case of a snake", False),
    ])


@pytest.mark.parametrize("query", ["Node.js", "snake_case", "example.com", '"Node.js"', '"with node.js"'])
def test_joined_terms_match_code_and_plain_text(reader, query):
    assert sorted(results(reader, query)) == ["code", "prose"]


def test_symbol_terms_and_exclusions(reader):
    assert results(reader, "C#") == ["code", "prose"]
    assert results(reader, "node -Node.js") == ["other"]


def test_symbol_names_do_not_match_bare_letters(tmp_path):
    reader = build(tmp_path / "generation", [
        ("A", "It was 26°C at noon, vitamin C", False), ("B", "Written in C++ and F#.", False),
        ("C", "Issue #42, a+b, C#7", False),
    ])
    assert results(reader, "C++") == results(reader, "f#") == ["B"]
    assert results(reader, "C#") == []
    assert sorted(results(reader, "c")) == ["A", "B", "C"]


def test_simple_plurals_match_both_ways(tmp_path):
    reader = build(tmp_path / "generation", [
        ("A", "shaded plots", False), ("B", "one plot", False), ("C", "new studies", False), ("D", "the news", False),
    ])
    assert sorted(results(reader, "plot")) == ["A", "B"]
    assert sorted(results(reader, "plots")) == ["A", "B"]
    assert results(reader, "study") == ["C"]
    assert results(reader, "news") == ["D"]
    assert results(reader, '"shaded plot"') == []
    assert results(reader, "shaded -plot") == ["A"]


@pytest.mark.parametrize(("word", "form"), [
    ("box", "boxes"), ("boxes", "box"), ("houses", "house"), ("class", "classes"), ("study", "studies"), ("day", "days"),
])
def test_word_forms(word, form):
    assert word_forms(word) == (form,)
    assert word_forms("analysis") != ("analysi",) and word_forms("status") != ("statu",)
    assert prose_parts("plain") == ()


@pytest.mark.parametrize(("query", "terms"), [
    ('5" pipe', {"5", "pipe"}), ("D:\\Projects plots", {"d", "projects", "plots"}), ('"unclosed words', {"unclosed", "words"}),
    ("`two words`", {"two", "words"}), ("word\\", {"word"}), ('12" and 14" pipe', {"12", "and", "14", "pipe"}),
])
def test_stray_marks_are_plain_text(query, terms):
    parsed = parse_query(query)
    assert set(parsed.terms) == terms and not parsed.phrases and not parsed.literals


def test_explicit_clauses_still_work():
    parsed = parse_query('"exact phrase" `CACHE_MISS` report -draft state-of-art')
    assert parsed.phrases == (("exact", "phrase"),)
    assert parsed.literals == ("CACHE_MISS",) and parsed.excluded == ("draft",)
    assert set(parsed.terms) == {"report", "state", "of", "art"}
