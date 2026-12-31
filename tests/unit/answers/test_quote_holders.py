from raven.answers.validate import quote_holders

LINES = ["checking my weight", "every day is", "", "not a problem", "no it does not"]


def test_quote_inside_one_line():
    assert quote_holders("every day", LINES) == [1]


def test_quote_across_lines_lists_every_holder():
    assert quote_holders("Weight, every day is NOT a problem", LINES) == [0, 1, 3]


def test_empty_line_between_holders_is_not_a_holder():
    assert 2 not in quote_holders("is not a problem", LINES)


def test_only_whole_words_match():
    assert quote_holders("eck", LINES) is None
    assert quote_holders("day is not", LINES) == [1, 3]


def test_missing_or_empty_quote_is_none():
    assert quote_holders("never said this", LINES) is None
    assert quote_holders("...", LINES) is None
