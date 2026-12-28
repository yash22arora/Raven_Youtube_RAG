"""Chunker benchmark runner against real Postgres with a keyword-based fake embedder."""

import pytest

from raven.bench.metrics import GoldSpan
from raven.bench.questions import BenchQuestion
from raven.bench.runner import (
    BenchmarkSetupError,
    embed_missing_chunks,
    render_markdown,
    retrieve,
    run_chunker_benchmark,
    write_report,
)
from raven.config import EMBEDDING_DIM
from tests.factories import make_channel, make_chunk, make_video

pytestmark = pytest.mark.integration

KEYWORDS = ["nvidia", "gold", "bonds", "tesla"]


class KeywordEmbedder:
    """One-hot by keyword (first keyword found), padded to the column's 1536 dims."""

    model = "fake-keywords"

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        out = []
        for t in texts:
            vec = [0.0] * EMBEDDING_DIM
            for i, kw in enumerate(KEYWORDS):
                if kw in t.lower():
                    vec[i] = 1.0
                    break
            else:
                vec[len(KEYWORDS)] = 1.0
            out.append(vec)
        return out


def _chunk_calls(embedder: KeywordEmbedder) -> int:
    return len(embedder.calls)


def test_embedding_fills_nulls_and_second_run_is_free(db_session):
    video = make_video(db_session, make_channel(db_session))
    make_chunk(db_session, video, text="nvidia is great", chunker="a")
    make_chunk(db_session, video, text="gold rally", chunk_index=1, start=30, end=60, chunker="a")
    embedder = KeywordEmbedder()

    assert embed_missing_chunks(db_session, "a", embedder) == 2
    assert _chunk_calls(embedder) == 1
    assert embed_missing_chunks(db_session, "a", embedder) == 0
    assert _chunk_calls(embedder) == 1  # no new embed call


def test_retrieval_is_nearest_first_and_limited_to_the_chunker(db_session):
    video = make_video(db_session, make_channel(db_session))
    make_chunk(db_session, video, text="gold rally", start=0, end=30, chunker="a")
    make_chunk(db_session, video, text="nvidia boom", chunk_index=1, start=30, end=60, chunker="a")
    make_chunk(db_session, video, text="nvidia other", start=0, end=60, chunker="b")
    embedder = KeywordEmbedder()
    for name in ("a", "b"):
        embed_missing_chunks(db_session, name, embedder)

    got = retrieve(db_session, "a", embedder(["nvidia?"])[0], candidates=10)

    assert len(got) == 2  # chunker "b" excluded
    assert (got[0].start, got[0].end) == (30, 60)  # the nvidia chunk is nearest


@pytest.fixture
def corpus(db_session):
    video = make_video(db_session, make_channel(db_session))
    # chunker "fine": small pieces; chunker "coarse": two big ones.
    for i, (txt, s, e) in enumerate(
        [
            ("intro blah", 0, 20),
            ("nvidia margins", 20, 40),
            ("nvidia guidance", 40, 60),
            ("gold outlook", 60, 80),
        ]
    ):
        make_chunk(db_session, video, text=txt, chunk_index=i, start=s, end=e, chunker="fine")
    make_chunk(
        db_session, video, text="intro nvidia", chunk_index=0, start=0, end=50, chunker="coarse"
    )
    make_chunk(
        db_session, video, text="gold outlook", chunk_index=1, start=50, end=80, chunker="coarse"
    )
    questions = [
        BenchQuestion(
            "q1",
            "How is nvidia doing?",
            "well",
            "opinion",
            [GoldSpan(video.youtube_video_id, 20, 60)],
        ),
        BenchQuestion(
            "q2", "What about tesla?", "n/a", "fact", [GoldSpan(video.youtube_video_id, 60, 80)]
        ),
    ]
    return video, questions


def test_end_to_end_metrics_and_report(db_session, corpus, tmp_path):
    _, questions = corpus
    result = run_chunker_benchmark(
        db_session, questions, ["fine", "coarse"], KeywordEmbedder(), k=2, token_budget=1000
    )

    fine, coarse = result.aggregates["fine"], result.aggregates["coarse"]
    # fine: q1 has 2 relevant chunks (the two nvidia ones), both in the top 2 -> recall 1.
    q1_fine = result.questions["fine"][0]
    assert q1_fine.relevant_total == 2
    assert q1_fine.scores["recall_at_k"] == 1.0
    assert q1_fine.first_relevant_rank == 1
    # coarse: the 0-50 chunk covers 30 of the 40 answer seconds, 50-80 holds the other 10.
    q1_coarse = result.questions["coarse"][0]
    assert q1_coarse.relevant_total == 2
    assert q1_coarse.scores["coverage_at_k"] == pytest.approx(1.0)
    assert fine["questions"] == coarse["questions"] == 2
    assert set(result.by_type["fine"]) == {"fact", "opinion"}
    assert all(c["relevant"] in (True, False) for c in q1_fine.top_k)

    md = render_markdown(result)
    assert "fine" in md and "coarse" in md and "## Misses" in md
    assert "fake-keywords" in md
    md_path, json_path = write_report(result, tmp_path)
    assert md_path.name.endswith("_chunkers.md") and json_path.name.endswith("_chunkers.json")
    assert md_path.read_text().startswith("# Chunker benchmark")


def test_misses_section_lists_questions_without_a_hit(db_session, corpus):
    _, questions = corpus
    # q2 ("tesla") has no keyword match, so its vector is the "neutral" one: the nearest chunk
    # is the neutral "intro blah" (distance 0), not the gold "gold outlook" chunk.
    result = run_chunker_benchmark(
        db_session, questions, ["fine"], KeywordEmbedder(), k=1, candidates=1
    )
    missed = [q for q in result.questions["fine"] if q.scores["hit_at_k"] == 0]
    assert [q.question_id for q in missed] == ["q2"]
    assert "- q2: What about tesla?" in render_markdown(result)


def test_missing_gold_video_raises_clearly(db_session, corpus):
    _, questions = corpus
    bad = BenchQuestion("q9", "x", "y", "fact", [GoldSpan("nope", 0, 10)])
    with pytest.raises(BenchmarkSetupError, match="video 'nope' is not in the videos table"):
        run_chunker_benchmark(db_session, [*questions, bad], ["fine"], KeywordEmbedder())


def test_chunker_without_chunks_for_gold_video_raises(db_session, corpus):
    video, questions = corpus
    with pytest.raises(BenchmarkSetupError, match="chunker 'ghost' has no chunks for video"):
        run_chunker_benchmark(db_session, questions, ["fine", "ghost"], KeywordEmbedder())


def test_new_question_embeddings_are_saved_even_when_no_chunk_needs_embedding(db_session, corpus):
    # Real case: chunks were embedded by an earlier run, then you add new golden questions.
    # Nothing gets embedded for chunks, so nothing else commits the session; the questions'
    # vectors must still reach the cache, or every later run pays for them again.
    from raven.embeddings import CachedEmbedder, PostgresEmbeddingStore

    _, questions = corpus
    store = PostgresEmbeddingStore(db_session)
    run_chunker_benchmark(
        db_session, questions[:1], ["fine"], CachedEmbedder(KeywordEmbedder(), store)
    )

    second = KeywordEmbedder()
    run_chunker_benchmark(db_session, questions[1:], ["fine"], CachedEmbedder(second, store))
    db_session.rollback()  # whatever was not committed is gone now

    third = KeywordEmbedder()
    run_chunker_benchmark(db_session, questions[1:], ["fine"], CachedEmbedder(third, store))
    assert second.calls == [[questions[1].question]]
    assert third.calls == []  # the new question's vector was committed by the second run


def _diarize(db_session, video, turns, names):
    from raven.models import Diarization, Person, VideoSpeaker

    db_session.add(Diarization(video_id=video.id, model="fake", turns=turns))
    for label, name in names.items():
        person = Person(name=name)
        db_session.add(person)
        db_session.flush()
        db_session.add(
            VideoSpeaker(
                video_id=video.id, label=label, person_id=person.id, attribution="verified"
            )
        )
    db_session.flush()


def test_speaker_purity_scores_only_questions_that_name_a_speaker(db_session, corpus):
    video, questions = corpus
    # 0-30 s Nikhil, 30-80 s Nikesh. Gold for q1 is 20-60 s.
    _diarize(
        db_session,
        video,
        [
            {"start": 0.0, "end": 30.0, "label": "SPEAKER_00"},
            {"start": 30.0, "end": 80.0, "label": "SPEAKER_01"},
        ],
        {"SPEAKER_00": "Nikhil Kamath", "SPEAKER_01": "Nikesh Arora"},
    )
    q1 = BenchQuestion(
        "q1",
        "How is nvidia doing?",
        "well",
        "attribution",
        questions[0].gold,
        speaker="Nikesh Arora",
    )
    result = run_chunker_benchmark(
        db_session, [q1, questions[1]], ["fine", "coarse"], KeywordEmbedder(), k=2
    )

    fine_q1, fine_q2 = result.questions["fine"]
    # fine: relevant top-2 chunks are 20-40 (10 s Nikhil, 10 s Nikesh) and 40-60 (Nikesh)
    assert fine_q1.scores["speaker_purity"] == pytest.approx(30 / 40)
    assert "speaker_purity" not in fine_q2.scores  # no speaker named
    # coarse: the relevant top-2 chunks are 0-50 (30 Nikhil + 20 Nikesh) and 50-80 (30 Nikesh)
    assert result.questions["coarse"][0].scores["speaker_purity"] == pytest.approx(50 / 80)
    assert result.aggregates["fine"]["speaker_purity"] == pytest.approx(0.75)
    assert result.aggregates["fine"]["purity_questions"] == 1
    assert "purity" in render_markdown(result)


def test_speaker_purity_is_absent_when_the_gold_video_has_no_diarization(db_session, corpus):
    _, questions = corpus
    q1 = BenchQuestion(
        "q1", "nvidia?", "x", "attribution", questions[0].gold, speaker="Nikesh Arora"
    )
    result = run_chunker_benchmark(db_session, [q1], ["fine"], KeywordEmbedder(), k=2)

    assert "speaker_purity" not in result.questions["fine"][0].scores
    assert "speaker_purity" not in result.aggregates["fine"]


# ---------------------------------------------------------------- retrieval variants (Exp 6)


@pytest.fixture
def chaptered(db_session):
    """c2 and c1 say nothing about nvidia, but c1 sits in the chapter "Nvidia results"."""
    video = make_video(db_session, make_channel(db_session))
    news = make_chunk(db_session, video, text="nvidia old news", start=0, end=20, chunker="v")
    other = make_chunk(db_session, video, text="margins elsewhere", chunk_index=1, start=80,
                       end=100, chunker="v")  # fmt: skip
    answer = make_chunk(db_session, video, text="margins are up", chunk_index=2, start=20,
                        end=60, chunker="v")  # fmt: skip
    answer.topics = ["Nvidia results"]
    db_session.flush()
    q = BenchQuestion(
        "q", "How is nvidia doing?", "well", "opinion", [GoldSpan(video.youtube_video_id, 20, 60)]
    )
    return [q], (news, other, answer)


def test_parse_variant():
    from raven.bench.runner import VariantError, parse_variant

    assert parse_variant("turns_v2").plain
    assert parse_variant("turns_v2@topics").recipe == "topics"
    got = parse_variant("turns_v2@chapter0.2")
    assert (got.chunker, got.chapter_weight, got.spec) == ("turns_v2", 0.2, "turns_v2@chapter0.2")
    for bad in ("turns_v2@chapter", "turns_v2@chapter2", "turns_v2@bm25"):
        with pytest.raises(VariantError):
            parse_variant(bad)


def test_topics_variant_embeds_the_chapter_title_with_the_chunk(db_session, chaptered):
    questions, (news, _, _) = chaptered
    news.text = "tesla news"  # leave no chunk that says nvidia
    db_session.flush()
    embedder = KeywordEmbedder()
    result = run_chunker_benchmark(db_session, questions, ["v", "v@topics"], embedder, k=1)

    assert result.questions["v"][0].first_relevant_rank == 3  # nothing ties it to nvidia
    assert result.questions["v@topics"][0].first_relevant_rank == 1  # its chapter does
    assert any("Nvidia results\n\nmargins are up" in t for call in embedder.calls for t in call)


def test_chapter_variant_adds_a_weighted_chapter_score(db_session, chaptered):
    questions, (news, other, answer) = chaptered
    result = run_chunker_benchmark(db_session, questions, ["v", "v@chapter0.5"], KeywordEmbedder())

    plain = [c["chunk_id"] for c in result.questions["v"][0].top_k]
    fused = [c["chunk_id"] for c in result.questions["v@chapter0.5"][0].top_k]
    assert plain == [news.id, other.id, answer.id]
    assert fused == [news.id, answer.id, other.id]  # 0 + 0.5 * 1 beats 0; still below 1.0
    assert "v@chapter0.5" in render_markdown(result)
