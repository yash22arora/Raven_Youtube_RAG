import pytest

from raven.config import EMBEDDING_DIM
from raven.models import ExchangeRow
from raven.retrieval import tools
from tests.factories import load_cibil_episode, make_chunk

pytestmark = pytest.mark.integration
VID = "YRCwfsryyLg"


def vec(i: int) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[i] = 1.0
    return v


@pytest.fixture
def episode(db_session):
    return load_cibil_episode(db_session)


def test_get_exchange_the_cibil_myth(db_session, episode):
    ex = tools.get_exchange(db_session, VID, 900.0)
    assert ex is not None
    assert (ex.asker, ex.answerers) == ("Raj Shamani", ("Bhavesh Jain",))
    assert ex.question_start == pytest.approx(882.965) and ex.question_end == pytest.approx(896.583)
    assert "Do you think checking CIBIL scores actually reduces your CIBIL score?" in (
        ex.question_text
    )
    assert "[Bhavesh Jain]" in ex.answer_text
    assert tools.get_exchange(db_session, VID, 100.0) is None
    assert tools.get_exchange(db_session, "nope", 900.0) is None


def test_get_exchange_returns_a_guest_asker_as_stored(db_session, episode):
    """A stored exchange whose asker is a guest (a reversed role, like Badshah asking Nikhil) is
    returned with that asker, and an unnamed asker comes back as None, never a raw label."""
    db_session.add(
        ExchangeRow(
            video_id=episode.id,
            start_seconds=913.5,
            end_seconds=935.7,
            question_start=913.5,
            question_end=916.6,
            asker="Bhavesh Jain",
            answerers=["Raj Shamani"],
            kind="qa",
        )  # fmt: skip
    )
    db_session.add(
        ExchangeRow(
            video_id=episode.id,
            start_seconds=500.0,
            end_seconds=520.0,
            question_start=500.0,
            question_end=505.0,
            asker="SPEAKER_07",
            answerers=["SPEAKER_08"],
            kind="qa",
        )  # fmt: skip
    )
    db_session.flush()
    guest = tools.get_exchange(db_session, VID, 920.0)
    assert guest is not None and guest.asker == "Bhavesh Jain"
    assert guest.answerers == ("Raj Shamani",)
    unnamed = tools.get_exchange(db_session, VID, 510.0)
    assert unnamed is not None and unnamed.asker is None and unnamed.answerers == ()


def test_get_context_tags_speakers_and_hides_unknown_voice(db_session, episode):
    ctx = tools.get_context(db_session, VID, 883.9, 896.0, pad=2)
    assert ctx is not None
    assert ctx.lines[0].startswith("[Raj Shamani] ")
    assert any(line.startswith("[Bhavesh Jain]") for line in ctx.lines)
    assert "Speakers:" in ctx.header
    # the SPEAKER_09 voice (856-860 s) is unnamed: its words are '[unknown]', never 'Mystery Voice'
    early = tools.get_context(db_session, VID, 856.0, 860.0, pad=0)
    assert early is not None
    assert "Mystery Voice" not in early.text and "SPEAKER_09" not in early.text
    assert any(line.startswith("[unknown]") for line in early.lines)


def test_get_turns_for_one_person(db_session, episode):
    turns = tools.get_turns(db_session, VID, "bhavesh", 895.0, 940.0)
    assert turns and all(t.speaker == "Bhavesh Jain" for t in turns)
    assert any("checking your own CIBIL score" in t.text for t in turns)
    assert all("Do you think checking CIBIL" not in t.text for t in turns)
    assert tools.get_turns(db_session, VID, "Mystery Voice") == []  # unknown is never named
    assert tools.get_turns(db_session, VID, "Nobody") == []


def test_search_with_speaker_filter(db_session, episode):
    """Chunks carry the people speaking in them (`speakers`, set by diarization / naming); the
    filter searches only those, then keeps the ones where the person speaks a real share."""
    a = make_chunk(db_session, episode, "q and a", 0, 881.0, 913.0, "turns_v2", vec(0))
    b = make_chunk(db_session, episode, "raj asks", 1, 881.0, 895.0, "turns_v2", vec(1))
    c = make_chunk(db_session, episode, "bhavesh only", 2, 920.0, 935.0, "turns_v2", vec(2))
    a.topics = ["Credit"]
    a.speakers, b.speakers, c.speakers = (
        ["Bhavesh Jain", "Raj Shamani"],
        ["Raj Shamani"],
        ["Bhavesh Jain"],
    )
    db_session.flush()

    def embed(texts):
        return [vec(0) for _ in texts]

    plain = tools.search(db_session, "cibil myth", embed, k=5, method="dense")
    assert [(r.start, r.end) for r in plain][0] == (881.0, 913.0)
    assert plain[0].url.endswith("t=881s") and plain[0].timestamp_label == "14:41"
    assert plain[0].video_title == episode.title and plain[0].topics == ("Credit",)

    bhavesh = tools.search(db_session, "cibil myth", embed, k=5, method="dense", speaker="Bhavesh")
    assert {(r.start, r.end) for r in bhavesh} == {(881.0, 913.0), (920.0, 935.0)}
    # Raj asks the question in the Q&A chunk (about 14 of its 32 s): his own words, so kept too
    raj = tools.search(db_session, "cibil myth", embed, k=5, method="dense", speaker="Raj Shamani")
    assert {(r.start, r.end) for r in raj} == {(881.0, 913.0), (881.0, 895.0)}
    assert tools.search(db_session, "x", embed, speaker="Mystery Voice", method="dense") == []
    assert tools.search(db_session, "x", embed, speaker="Nobody", method="dense") == []
    assert not hasattr(plain[0], "chunk_id")


def test_speaker_filter_drops_a_chunk_where_the_person_barely_speaks(db_session, episode):
    """Tagged with Raj, but Raj speaks under 15 s and under 30% of it: not his words."""
    long = make_chunk(db_session, episode, "long answer", 0, 881.0, 960.0, "turns_v2", vec(0))
    long.speakers = ["Bhavesh Jain", "Raj Shamani"]
    db_session.flush()
    raj_s, total = tools.speaker_seconds(
        tools.load_context(db_session, VID), tools.Hit(1, VID, 895.0, 960.0), {"Raj Shamani"}
    )
    assert raj_s < tools.SPEAKER_MIN_SECONDS and raj_s / total < tools.SPEAKER_MIN_SHARE
    long.start_seconds = 895.0
    db_session.flush()
    raj = tools.search(db_session, "q", lambda t: [vec(0)] * len(t), method="dense", speaker="Raj")
    assert raj == []


def test_speaker_filter_runs_before_the_reranker(db_session, episode):
    """The reranker only sees chunks that passed the filter, and the name is not searched for."""
    a = make_chunk(db_session, episode, "q and a", 0, 881.0, 913.0, "turns_v2", vec(0))
    c = make_chunk(db_session, episode, "bhavesh only", 1, 920.0, 935.0, "turns_v2", vec(1))
    a.speakers, c.speakers = ["Bhavesh Jain", "Raj Shamani"], ["Bhavesh Jain"]
    db_session.flush()
    seen: dict = {}

    def embed(texts):
        seen["embedded"] = texts
        return [vec(0) for _ in texts]

    def reranker(query, hits):
        seen["query"], seen["hits"] = query, [(h.start, h.end) for h in hits]
        return list(reversed(hits))

    out = tools.search(
        db_session,
        "Raj Shamani's views on CIBIL",
        embed,
        method="dense+rerank",
        speaker="Raj Shamani",
        reranker=reranker,
    )
    assert seen["embedded"] == ["views on CIBIL"]
    assert seen["hits"] == [(881.0, 913.0)]  # the Bhavesh-only chunk never reaches it
    assert seen["query"] == "Raj Shamani's views on CIBIL"
    assert [(r.start, r.end) for r in out] == [(881.0, 913.0)]
