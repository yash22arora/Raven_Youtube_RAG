"""Long brief quotes are cut to their leading whole sentences, never mid-sentence."""

from raven.briefs.build import trim_quote


def words(n, end="."):
    return " ".join(["w"] * n) + end


def test_a_quote_that_fits_is_kept_as_is():
    q = words(29, "")
    assert trim_quote(q, 30) == q


def test_leading_whole_sentences_that_fit_are_kept():
    q = f"{words(12)} {words(14, '?')} {words(10)}"
    assert trim_quote(q, 30) == f"{words(12)} {words(14, '?')}"


def test_the_cut_is_a_prefix_so_it_stays_verbatim():
    q = "Checking your own score has no impact. It is a soft enquiry. " + words(25)
    out = trim_quote(q, 30)
    assert out == "Checking your own score has no impact. It is a soft enquiry." and q.startswith(
        out
    )


def test_a_first_sentence_too_long_drops_the_quote():
    assert trim_quote(f"{words(31)} {words(3)}", 30) is None


def test_unpunctuated_captions_longer_than_the_cap_are_dropped():
    assert trim_quote(words(40, ""), 30) is None


def test_stray_caption_punctuation_is_dropped_and_the_words_kept():
    from raven.answers.validate import normalize_text
    from raven.briefs.build import tidy_quote

    q = "parents, kids, . two, three close friends, siblings, we are not okay."
    out = tidy_quote(q)
    assert out == "parents, kids, two, three close friends, siblings, we are not okay."
    assert normalize_text(out) == normalize_text(q)
    assert tidy_quote(". so I said. Yes.") == "so I said. Yes."
    assert tidy_quote("No change here, 4.5 percent.") == "No change here, 4.5 percent."
