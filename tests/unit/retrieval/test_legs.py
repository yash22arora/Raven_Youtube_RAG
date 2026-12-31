from raven.retrieval.legs import query_terms


def test_query_terms_drop_stopwords_and_duplicates():
    assert query_terms("What did Nikhil say about the CIBIL score, and the score?") == [
        "nikhil",
        "cibil",
        "score",
    ]


def test_query_terms_keep_numbers_and_unicode():
    assert query_terms("Is 22.5 lakh crore enough?") == ["22", "5", "lakh", "crore", "enough"]
    assert query_terms("what is  ?") == []
