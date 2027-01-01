from random import Random

from findit.search.scoring import phrase_starts


def test_exact_phrase_and_repeated_words():
    assert phrase_starts([(0,), (1, 2)]) == (0,)
    assert phrase_starts([(1, 2), (0,)]) == ()
    assert phrase_starts([(0, 1, 4), (0, 1, 4)]) == (0,)


def test_position_merge_matches_exhaustive_oracle():
    random = Random(1729)
    for _ in range(100):
        lists = [tuple(sorted(random.sample(range(20), random.randrange(10)))) for _ in range(4)]
        expected = tuple(x for x in lists[0] if all(x + i in row for i, row in enumerate(lists)))
        assert phrase_starts(lists) == expected
