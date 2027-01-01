from findit.ingest.normalize import normalize
from findit.ingest.parsers import Block
from findit.search.tokens import display_span, tokenize


def test_utf8_and_positional_offsets():
    value = normalize(Block("A Cafe\u0301 and naïve thought.", "paragraph"))
    tokens = tokenize(value.text)
    assert [(token.position, token.term) for token in tokens] == [
        (0, "a"), (1, "café"), (2, "and"), (3, "naïve"), (4, "thought"),
    ]
    start, end = display_span(tokens[1], value.spans)
    assert value.block.display[start:end] == "Cafe\u0301"


def test_code_and_aliases_share_a_position():
    terms = tokenize("Cache.retry_after C++ C# snake_case", code=True)
    assert [term.exact for term in terms] == ["Cache.retry_after", "C++", "C#", "snake_case"]
    assert terms[0].aliases == ("after", "cache", "retry")
    assert [term.position for term in terms] == [0, 1, 2, 3]
