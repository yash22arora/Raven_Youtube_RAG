"""Speakers against real Postgres: fetch_audio, diarize_videos, assign_chunk_speakers, chunk_videos.

Audio source and diarizer are fakes. Rules: raven/speakers/pipeline.py (S1) and turns.py.
Turns used below: SPEAKER_00 speaks 0-40 and 60-70 (50 s), SPEAKER_01 speaks 40-60 (20 s).
"""

import json
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from raven import cli
from raven.bench.runner import embed_missing_chunks
from raven.ingest.chunking.registry import make_chunker
from raven.ingest.pipeline import chunk_videos
from raven.ingest.types import word_count
from raven.models import (
    Diarization,
    ExchangeRow,
    Person,
    Transcript,
    TranscriptChunk,
    Video,
    VideoSpeaker,
)
from raven.speakers.diarize import DiarizationResult
from raven.speakers.pipeline import (
    NamingError,
    assign_chunk_speakers,
    build_exchanges,
    diarize_videos,
    fetch_audio,
    name_from_reference,
    named_turns,
    profile_consistency,
    rebuild_voice_profiles,
)
from raven.speakers.reference import Reference
from raven.speakers.turns import Turn
from raven.youtube.audio import AudioFetchError
from raven.youtube.transcripts import TranscriptBlocked
from tests.factories import make_channel, make_chunk, make_video
from tests.integration.test_bench_runner import KeywordEmbedder
from tests.integration.test_pipeline import RAW, PairChunker

pytestmark = pytest.mark.integration

TURNS = [
    Turn(0.0, 40.0, "SPEAKER_00"),
    Turn(40.0, 60.0, "SPEAKER_01"),
    Turn(60.0, 70.0, "SPEAKER_00"),
]
EMBEDDINGS = {"SPEAKER_00": [1.0, 0.0, 0.0], "SPEAKER_01": [0.0, 1.0, 0.0]}


class FakeAudio:
    """Scripted per video id: a failure to raise; otherwise writes the file."""

    def __init__(self, script: dict[str, Exception] | None = None) -> None:
        self.script = script or {}
        self.calls: list[str] = []

    def download(self, video_id: str, out_dir: Path) -> Path:
        self.calls.append(video_id)
        if video_id in self.script:
            raise self.script[video_id]
        path = out_dir / f"{video_id}.mp3"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fLaC")
        return path


class FakeDiarizer:
    def __init__(self, turns=TURNS, embeddings=EMBEDDINGS, model="fake-model") -> None:
        self.result = DiarizationResult(list(turns), dict(embeddings), model)
        self.calls: list[Path] = []

    def diarize(self, audio_path: Path) -> DiarizationResult:
        self.calls.append(audio_path)
        return self.result


def transcribed(session: Session, youtube_id: str, title: str = "A podcast") -> Video:
    video = make_video(session, make_channel(session), title=title)
    video.youtube_video_id = youtube_id
    session.add(Transcript(video_id=video.id, language="en", is_generated=True, segments=RAW))
    session.flush()
    return video


def give_audio(audio_dir: Path, *ids: str) -> None:
    audio_dir.mkdir(parents=True, exist_ok=True)
    for i in ids:
        (audio_dir / f"{i}.mp3").write_bytes(b"ID3")


def speaker_rows(session: Session, video: Video) -> dict[str, VideoSpeaker]:
    return {
        r.label: r
        for r in session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id))
    }


def name_label(session: Session, video: Video, label: str, name: str, attribution="verified"):
    person = session.scalar(select(Person).where(Person.name == name)) or Person(name=name)
    session.add(person)
    session.flush()
    row = speaker_rows(session, video)[label]
    row.person_id, row.attribution, row.method = person.id, attribution, "manual"
    session.flush()


def speakers_by_index(session: Session, video: Video, chunker: str) -> list[list[str]]:
    return [
        c.speakers
        for c in session.scalars(
            select(TranscriptChunk)
            .where(TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == chunker)
            .order_by(TranscriptChunk.chunk_index)
        )
    ]


# ---------------------------------------------------------------- fetch_audio


def test_fetch_audio_only_for_transcripts_without_diarization(db_session, tmp_path):
    transcribed(db_session, "a")
    done = transcribed(db_session, "b")
    db_session.add(Diarization(video_id=done.id, model="m", turns=[]))
    make_video(db_session, make_channel(db_session)).youtube_video_id = "no_transcript"
    db_session.flush()
    source = FakeAudio()

    report = fetch_audio(db_session, source, tmp_path, sleep=lambda s: None)

    assert (report.downloaded, report.existing, report.failed, report.blocked) == (1, 0, 0, False)
    assert source.calls == ["a"]
    assert (tmp_path / "a.mp3").exists()


def test_fetch_audio_existing_file_is_not_requested(db_session, tmp_path):
    transcribed(db_session, "a")
    give_audio(tmp_path, "a")
    source = FakeAudio()

    report = fetch_audio(db_session, source, tmp_path, sleep=lambda s: None)

    assert (report.downloaded, report.existing) == (0, 1)
    assert source.calls == []


def test_fetch_audio_delay_between_requests_but_not_before_the_first(db_session, tmp_path):
    for i in "abcd":
        transcribed(db_session, i)
    give_audio(tmp_path, "b")  # costs no request, so no delay
    sleeps: list[float] = []

    report = fetch_audio(db_session, FakeAudio(), tmp_path, sleep=sleeps.append, delay_seconds=0.5)

    assert (report.downloaded, report.existing) == (3, 1)
    assert sleeps == [0.5, 0.5]


def test_fetch_audio_failure_is_counted_and_the_run_goes_on(db_session, tmp_path):
    for i in "ab":
        transcribed(db_session, i)
    source = FakeAudio({"a": AudioFetchError("no ffmpeg"), "b": RuntimeError("boom")})
    transcribed(db_session, "c")

    report = fetch_audio(db_session, source, tmp_path, sleep=lambda s: None)

    assert (report.downloaded, report.failed, report.blocked) == (1, 2, False)


def test_fetch_audio_stops_on_block(db_session, tmp_path):
    for i in "abc":
        transcribed(db_session, i)
    source = FakeAudio({"b": TranscriptBlocked("not a bot")})

    report = fetch_audio(db_session, source, tmp_path, sleep=lambda s: None)

    assert report.blocked is True
    assert report.downloaded == 1
    assert source.calls == ["a", "b"]  # never tried c


def test_fetch_audio_limit_and_video_ids(db_session, tmp_path):
    for i in "abc":
        transcribed(db_session, i)
    source = FakeAudio()
    fetch_audio(db_session, source, tmp_path / "x", limit=1, sleep=lambda s: None)
    assert len(source.calls) == 1

    wanted = db_session.scalar(select(Video.id).where(Video.youtube_video_id == "c"))
    source = FakeAudio()
    fetch_audio(db_session, source, tmp_path / "y", video_ids=[wanted], sleep=lambda s: None)
    assert source.calls == ["c"]


# ---------------------------------------------------------------- diarize_videos


def test_diarize_stores_turns_and_one_row_per_label(db_session, tmp_path):
    video = transcribed(db_session, "a")
    give_audio(tmp_path, "a")
    diarizer = FakeDiarizer()

    report = diarize_videos(db_session, diarizer, tmp_path)

    assert (report.videos, report.speakers, report.missing_audio) == (1, 2, 0)
    assert diarizer.calls == [tmp_path / "a.mp3"]
    stored = db_session.scalar(select(Diarization).where(Diarization.video_id == video.id))
    assert stored.model == "fake-model"
    assert [Turn.from_dict(d) for d in stored.turns] == TURNS
    rows = speaker_rows(db_session, video)
    assert rows["SPEAKER_00"].speaking_seconds == 50.0
    assert rows["SPEAKER_01"].speaking_seconds == 20.0
    assert list(rows["SPEAKER_01"].embedding) == [0.0, 1.0, 0.0]
    assert (rows["SPEAKER_00"].attribution, rows["SPEAKER_00"].person_id) == ("unknown", None)
    assert rows["SPEAKER_00"].method is None


def test_diarize_skips_done_videos_and_counts_missing_audio(db_session, tmp_path):
    done = transcribed(db_session, "a")
    transcribed(db_session, "b")  # no audio file
    give_audio(tmp_path, "a")
    diarize_videos(db_session, FakeDiarizer(), tmp_path)
    assert done.id

    diarizer = FakeDiarizer()
    report = diarize_videos(db_session, diarizer, tmp_path)

    assert diarizer.calls == []  # 'a' is done
    assert (report.videos, report.missing_audio) == (0, 1)


def test_diarize_reads_flac_downloaded_before_the_mp3_switch(db_session, tmp_path):
    transcribed(db_session, "a")
    (tmp_path / "a.flac").write_bytes(b"fLaC")
    diarizer = FakeDiarizer()

    diarize_videos(db_session, diarizer, tmp_path)

    assert diarizer.calls == [tmp_path / "a.flac"]


def test_delete_audio_removes_the_file_only_after_storing(db_session, tmp_path):
    video = transcribed(db_session, "a")
    give_audio(tmp_path, "a")

    report = diarize_videos(db_session, FakeDiarizer(), tmp_path, delete_audio=True)

    assert report.audio_deleted == 1
    assert not (tmp_path / "a.mp3").exists()
    assert db_session.scalar(select(Diarization).where(Diarization.video_id == video.id))


def test_audio_is_kept_by_default(db_session, tmp_path):
    transcribed(db_session, "a")
    give_audio(tmp_path, "a")
    report = diarize_videos(db_session, FakeDiarizer(), tmp_path)
    assert report.audio_deleted == 0
    assert (tmp_path / "a.mp3").exists()


def test_diarize_ignores_videos_without_transcript(db_session, tmp_path):
    make_video(db_session, make_channel(db_session))
    report = diarize_videos(db_session, FakeDiarizer(), tmp_path)
    assert (report.videos, report.missing_audio) == (0, 0)


def test_diarize_video_ids_filter(db_session, tmp_path):
    a = transcribed(db_session, "a")
    transcribed(db_session, "b")
    give_audio(tmp_path, "a", "b")
    diarizer = FakeDiarizer()

    report = diarize_videos(db_session, diarizer, tmp_path, video_ids=[a.id])

    assert report.videos == 1
    assert diarizer.calls == [tmp_path / "a.mp3"]


def test_redo_resets_names_because_labels_can_move(db_session, tmp_path):
    video = transcribed(db_session, "a")
    give_audio(tmp_path, "a")
    diarize_videos(db_session, FakeDiarizer(), tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    name_label(db_session, video, "SPEAKER_01", "Guest", attribution="probable")

    # new run: SPEAKER_01 is gone, SPEAKER_02 appears, SPEAKER_00 speaks 100 s now
    new_turns = [Turn(0.0, 100.0, "SPEAKER_00"), Turn(100.0, 110.0, "SPEAKER_02")]
    report = diarize_videos(
        db_session,
        FakeDiarizer(new_turns, {"SPEAKER_00": [5.0, 5.0, 5.0]}, model="other"),
        tmp_path,
        redo=True,
    )

    assert (report.videos, report.speakers) == (1, 2)
    rows = speaker_rows(db_session, video)
    assert set(rows) == {"SPEAKER_00", "SPEAKER_02"}
    kept = rows["SPEAKER_00"]
    # SPEAKER_00 in a new run may be a different voice: the old name must not carry over
    assert (kept.person, kept.attribution, kept.method, kept.confidence) == (
        None,
        "unknown",
        None,
        None,
    )
    assert kept.speaking_seconds == 100.0
    assert list(kept.embedding) == [5.0, 5.0, 5.0]
    assert rows["SPEAKER_02"].embedding is None
    assert rows["SPEAKER_02"].attribution == "unknown"
    stored = db_session.scalars(select(Diarization).where(Diarization.video_id == video.id)).all()
    assert [(d.model, len(d.turns)) for d in stored] == [("other", 2)]  # replaced, not added


# ---------------------------------------------------------------- assign_chunk_speakers


def seed_chunks(session: Session, video: Video, chunker: str = "test_v1") -> None:
    make_chunk(session, video, chunk_index=0, start=0.0, end=30.0, chunker=chunker)  # 00 only
    make_chunk(session, video, chunk_index=1, start=30.0, end=70.0, chunker=chunker)  # 00, 01, 00
    make_chunk(session, video, chunk_index=2, start=80.0, end=90.0, chunker=chunker)  # nobody


def diarized_video(session: Session, tmp_path: Path, youtube_id: str = "a") -> Video:
    video = transcribed(session, youtube_id)
    give_audio(tmp_path, youtube_id)
    diarize_videos(session, FakeDiarizer(), tmp_path)
    return video


def test_unnamed_labels_are_not_put_on_chunks(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    seed_chunks(db_session, video)

    report = assign_chunk_speakers(db_session)

    assert (report.videos, report.chunks_tagged) == (1, 0)
    assert speakers_by_index(db_session, video, "test_v1") == [[], [], []]


def test_named_labels_are_listed_by_speaking_time_in_the_chunk(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    seed_chunks(db_session, video)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    name_label(db_session, video, "SPEAKER_01", "Guest", attribution="probable")

    report = assign_chunk_speakers(db_session)

    assert report.chunks_tagged == 3  # 2 test_v1 chunks + the turns_v1 chunk made at diarize
    # chunk 1 (30-70): 00 speaks 10 + 10 = 20 s, 01 speaks 20 s: tie, 00's first turn is earlier
    assert speakers_by_index(db_session, video, "test_v1") == [
        ["Nikhil Kamath"],
        ["Nikhil Kamath", "Guest"],
        [],
    ]


def test_a_person_with_a_name_but_unknown_attribution_is_left_out(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    seed_chunks(db_session, video)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath", attribution="unknown")
    name_label(db_session, video, "SPEAKER_01", "Guest", attribution="verified")

    assign_chunk_speakers(db_session)

    assert speakers_by_index(db_session, video, "test_v1") == [[], ["Guest"], []]


def test_one_person_on_two_labels_is_listed_once(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    seed_chunks(db_session, video)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    name_label(db_session, video, "SPEAKER_01", "Nikhil Kamath")

    assign_chunk_speakers(db_session)

    assert speakers_by_index(db_session, video, "test_v1")[1] == ["Nikhil Kamath"]


def test_all_chunkers_are_tagged_and_rerun_replaces(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    seed_chunks(db_session, video, "one_v1")
    seed_chunks(db_session, video, "two_v1")
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    assign_chunk_speakers(db_session)
    assert speakers_by_index(db_session, video, "one_v1")[0] == ["Nikhil Kamath"]
    assert speakers_by_index(db_session, video, "two_v1")[0] == ["Nikhil Kamath"]

    speaker_rows(db_session, video)["SPEAKER_00"].attribution = "unknown"
    db_session.flush()
    assign_chunk_speakers(db_session)

    assert speakers_by_index(db_session, video, "one_v1") == [[], [], []]


def test_videos_without_diarization_are_untouched(db_session):
    video = make_video(db_session, make_channel(db_session))
    chunk = make_chunk(db_session, video)
    chunk.speakers = ["Someone"]
    db_session.flush()

    report = assign_chunk_speakers(db_session)

    assert report.videos == 0
    assert chunk.speakers == ["Someone"]


# ---------------------------------------------------------------- chunk_videos


def test_new_chunks_get_speakers_when_the_video_is_diarized(db_session, tmp_path):
    video = transcribed(db_session, "a")
    video.transcript_status = "fetched"
    give_audio(tmp_path, "a")
    turns = [Turn(0.0, 4.0, "SPEAKER_00"), Turn(4.0, 7.0, "SPEAKER_01")]
    diarize_videos(db_session, FakeDiarizer(turns, {}), tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    name_label(db_session, video, "SPEAKER_01", "Guest")

    chunk_videos(db_session, PairChunker())

    # RAW pairs: "one two" 0-4 s, "three" 5-6.5 s
    assert speakers_by_index(db_session, video, "pairs_v1") == [["Nikhil Kamath"], ["Guest"]]


def test_new_chunks_of_an_undiarized_video_have_no_speakers(db_session):
    video = transcribed(db_session, "a")

    chunk_videos(db_session, PairChunker())

    assert speakers_by_index(db_session, video, "pairs_v1") == [[], []]


# ---------------------------------------------------------------- CLI


def test_cli_show_lists_labels_by_speaking_time(db_session, tmp_path, monkeypatch):
    video = diarized_video(db_session, tmp_path)
    video.title = "WTF with a guest"
    name_label(db_session, video, "SPEAKER_01", "Guest", attribution="probable")
    other = transcribed(db_session, "b", title="Not diarized")
    assert other.id

    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli, "open_session", fake_session)

    result = CliRunner().invoke(cli.app, ["speakers", "show"])
    assert result.exit_code == 0, result.output
    assert result.output == (
        "WTF with a guest\n"
        "  SPEAKER_00  00:50 speaking  unknown\n"
        "  SPEAKER_01  00:20 speaking  Guest  probable  manual\n"
    )

    result = CliRunner().invoke(cli.app, ["speakers", "show", "--video", "b"])
    assert result.output == "Not diarized\n  (not diarized)\n"


def test_cli_diarize_without_pyannote_explains_the_setup(db_session, monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_pyannote(name, *args, **kwargs):
        if name.startswith("pyannote") or name == "soundfile":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_pyannote)

    result = CliRunner().invoke(cli.app, ["speakers", "diarize"])

    assert result.exit_code == 1
    assert "uv sync --extra diarize" in result.output
    assert "huggingface.co/pyannote/speaker-diarization-community-1" in result.output


def test_cli_fetch_audio_reports_and_exits_2_when_blocked(db_session, tmp_path, monkeypatch):
    transcribed(db_session, "a")
    transcribed(db_session, "b")

    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli, "open_session", fake_session)
    monkeypatch.setattr(
        cli, "YtDlpAudioSource", lambda: FakeAudio({"b": TranscriptBlocked("not a bot")})
    )
    monkeypatch.setenv("AUDIO_DIR", str(tmp_path))
    cli.get_settings.cache_clear()
    try:
        result = CliRunner().invoke(cli.app, ["speakers", "fetch-audio", "--delay", "0"])
    finally:
        cli.get_settings.cache_clear()

    assert result.exit_code == 2
    assert "downloaded=1 existing=0 failed=0" in result.output
    assert "blocking requests" in result.output


# ---------------------------------------------------------------- smoothing (T1)


def test_a_chunk_inside_a_short_pause_gets_the_speaker_of_the_merged_turn(db_session, tmp_path):
    video = transcribed(db_session, "a")
    give_audio(tmp_path, "a")
    turns = [Turn(0.0, 10.0, "SPEAKER_00"), Turn(10.6, 20.0, "SPEAKER_00")]
    diarize_videos(db_session, FakeDiarizer(turns, {}), tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    make_chunk(db_session, video, chunk_index=0, start=10.05, end=10.55)  # inside the pause
    make_chunk(db_session, video, chunk_index=1, start=20.5, end=22.0)  # after everything

    assign_chunk_speakers(db_session)

    assert speakers_by_index(db_session, video, "test_v1") == [["Nikhil Kamath"], []]
    # the stored turns and the speaking time stay raw
    stored = db_session.scalar(select(Diarization).where(Diarization.video_id == video.id))
    assert [Turn.from_dict(d) for d in stored.turns] == turns
    assert speaker_rows(db_session, video)["SPEAKER_00"].speaking_seconds == 19.4


def test_a_longer_merge_gap_can_be_chosen(db_session, tmp_path):
    video = transcribed(db_session, "a")
    give_audio(tmp_path, "a")
    turns = [Turn(0.0, 10.0, "SPEAKER_00"), Turn(12.0, 20.0, "SPEAKER_00")]
    diarize_videos(db_session, FakeDiarizer(turns, {}), tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    make_chunk(db_session, video, start=10.5, end=11.5)

    assign_chunk_speakers(db_session)
    assert speakers_by_index(db_session, video, "test_v1") == [[]]  # 2 s pause: not merged

    assign_chunk_speakers(db_session, merge_gap=2.5)
    assert speakers_by_index(db_session, video, "test_v1") == [["Nikhil Kamath"]]


# ---------------------------------------------------------------- name_from_reference

REFERENCE_TURNS = [
    Turn(0.0, 40.0, "Nikhil Kamath"),
    Turn(40.0, 60.0, "Guest One"),
    Turn(60.0, 70.0, "Nikhil Kamath"),
]


def reference_for(youtube_id: str, turns=REFERENCE_TURNS) -> Reference:
    return Reference(youtube_id, list(turns))


def test_name_from_reference_stores_names_attribution_method_and_confidence(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)

    report = name_from_reference(db_session, reference_for("a"))

    assert [(n.label, n.name) for n in report.named] == [
        ("SPEAKER_00", "Nikhil Kamath"),
        ("SPEAKER_01", "Guest One"),
    ]
    assert report.unmapped == []
    rows = speaker_rows(db_session, video)
    assert rows["SPEAKER_00"].person.name == "Nikhil Kamath"
    assert (rows["SPEAKER_00"].attribution, rows["SPEAKER_00"].method) == ("verified", "manual")
    assert rows["SPEAKER_00"].confidence == 1.0
    assert rows["SPEAKER_01"].person.name == "Guest One"


def test_confidence_is_the_persons_coverage_rounded(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    # the reference says Guest One also spoke 60-70 s, which pyannote gave to SPEAKER_00
    turns = [Turn(0.0, 40.0, "Nikhil Kamath"), Turn(40.0, 70.0, "Guest One")]

    name_from_reference(db_session, reference_for("a", turns))

    rows = speaker_rows(db_session, video)
    # Guest One: 30 s of speech minus 0.5 s collar at 40 s and 0.25 s at 70 s, 19.5 s match
    assert rows["SPEAKER_01"].confidence == round(rows["SPEAKER_01"].confidence, 3)
    assert 0.6 < rows["SPEAKER_01"].confidence < 0.7


def test_voice_profile_is_the_mean_of_normalised_embeddings_across_videos(db_session, tmp_path):
    a = transcribed(db_session, "a")
    b = transcribed(db_session, "b")
    give_audio(tmp_path, "a", "b")
    diarize_videos(
        db_session,
        FakeDiarizer(TURNS, {"SPEAKER_00": [3.0, 0.0, 0.0], "SPEAKER_01": [0.0, 1.0, 0.0]}),
        tmp_path,
        video_ids=[a.id],
    )
    diarize_videos(
        db_session,
        FakeDiarizer(TURNS, {"SPEAKER_00": [0.0, 4.0, 0.0], "SPEAKER_01": [0.0, 0.0, 1.0]}),
        tmp_path,
        video_ids=[b.id],
    )

    name_from_reference(db_session, reference_for("a"))
    nikhil = db_session.scalar(select(Person).where(Person.name == "Nikhil Kamath"))
    assert (nikhil.voice_samples, [round(x, 6) for x in nikhil.voice_embedding]) == (1, [1, 0, 0])

    name_from_reference(db_session, reference_for("b"))
    db_session.refresh(nikhil)
    assert nikhil.voice_samples == 2
    assert [round(x, 6) for x in nikhil.voice_embedding] == [0.5, 0.5, 0.0]
    guest = db_session.scalar(select(Person).where(Person.name == "Guest One"))
    assert [round(x, 6) for x in guest.voice_embedding] == [0.0, 0.5, 0.5]


def test_name_from_reference_is_idempotent(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)

    name_from_reference(db_session, reference_for("a"))
    name_from_reference(db_session, reference_for("a"))

    people = db_session.scalars(select(Person).order_by(Person.name)).all()
    assert [(p.name, p.voice_samples) for p in people] == [("Guest One", 1), ("Nikhil Kamath", 1)]
    assert [round(x, 6) for x in people[1].voice_embedding] == [1, 0, 0]
    assert speaker_rows(db_session, video)["SPEAKER_00"].person.name == "Nikhil Kamath"


def test_unmapped_labels_stay_unknown_and_lose_an_old_manual_name(db_session, tmp_path):
    video = transcribed(db_session, "a")
    give_audio(tmp_path, "a")
    turns = [*TURNS, Turn(80.0, 90.0, "SPEAKER_02")]
    diarize_videos(
        db_session,
        FakeDiarizer(turns, {**EMBEDDINGS, "SPEAKER_02": [0.0, 0.0, 1.0]}),
        tmp_path,
    )
    name_label(db_session, video, "SPEAKER_02", "Wrong Person")  # an earlier mistake

    report = name_from_reference(db_session, reference_for("a"))

    assert report.unmapped == ["SPEAKER_02"]
    row = speaker_rows(db_session, video)["SPEAKER_02"]
    assert (row.person, row.attribution, row.method, row.confidence) == (
        None,
        "unknown",
        None,
        None,
    )
    wrong = db_session.scalar(select(Person).where(Person.name == "Wrong Person"))
    assert (wrong.voice_samples, wrong.voice_embedding) == (0, None)


def test_name_from_reference_tags_the_chunks(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    seed_chunks(db_session, video)
    assert speakers_by_index(db_session, video, "test_v1") == [[], [], []]

    report = name_from_reference(db_session, reference_for("a"))

    assert report.chunks_tagged == 3  # 2 test_v1 chunks + the turns_v1 chunk made at diarize
    assert speakers_by_index(db_session, video, "test_v1") == [
        ["Nikhil Kamath"],
        ["Nikhil Kamath", "Guest One"],
        [],
    ]


def test_name_from_reference_needs_a_diarized_video(db_session):
    transcribed(db_session, "a")
    with pytest.raises(NamingError, match="not diarized"):
        name_from_reference(db_session, reference_for("a"))
    with pytest.raises(NamingError, match="not in the database"):
        name_from_reference(db_session, reference_for("zzz"))


def test_cli_name_prints_one_line_per_mapping(db_session, tmp_path, monkeypatch):
    video = diarized_video(db_session, tmp_path)
    seed_chunks(db_session, video)
    ref = tmp_path / "ref.json"
    ref.write_text(
        json.dumps({"video_id": "a", "turns": [t.to_dict() for t in REFERENCE_TURNS]}),
        encoding="utf-8",
    )

    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli, "open_session", fake_session)

    result = CliRunner().invoke(cli.app, ["speakers", "name", "--from-reference", str(ref)])

    assert result.exit_code == 0, result.output
    assert result.output == (
        "SPEAKER_00 -> Nikhil Kamath (coverage 1.00)\n"
        "SPEAKER_01 -> Guest One (coverage 1.00)\n"
        "chunks_tagged=3\n"
    )

    bad = CliRunner().invoke(cli.app, ["speakers", "name", "--from-reference", str(tmp_path / "x")])
    assert bad.exit_code == 1


# ---------------------------------------------------------------- named_turns


def test_named_turns_use_names_and_keep_raw_labels_for_unnamed_voices(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    name_label(db_session, video, "SPEAKER_01", "Guest", attribution="unknown")

    assert [(t.start, t.label) for t in named_turns(db_session, video)] == [
        (0.0, "Nikhil Kamath"),
        (40.0, "SPEAKER_01"),
        (60.0, "Nikhil Kamath"),
    ]
    assert named_turns(db_session, transcribed(db_session, "b")) is None


# ---------------------------------------------------------------- exchanges


def exchanges_of(session: Session, video: Video) -> list[tuple]:
    rows = session.scalars(
        select(ExchangeRow)
        .where(ExchangeRow.video_id == video.id)
        .order_by(ExchangeRow.start_seconds)
    )
    return [
        (
            e.start_seconds,
            e.end_seconds,
            e.question_start,
            e.question_end,
            e.asker,
            e.answerers,
            e.kind,
        )
        for e in rows
    ]


def test_exchanges_are_built_after_diarize_and_again_after_naming(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    assert exchanges_of(db_session, video) == [
        (0.0, 60.0, 0.0, 40.0, "SPEAKER_00", ["SPEAKER_01"], "qa")
    ]

    name_from_reference(db_session, reference_for("a"))

    assert exchanges_of(db_session, video) == [
        (0.0, 60.0, 0.0, 40.0, "Nikhil Kamath", ["Guest One"], "qa")
    ]


def test_redo_replaces_the_exchanges(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    turns = [Turn(5.0, 10.0, "SPEAKER_00"), Turn(10.0, 30.0, "SPEAKER_01")]

    diarize_videos(db_session, FakeDiarizer(turns, {}), tmp_path, redo=True)

    assert exchanges_of(db_session, video) == [
        (5.0, 30.0, 5.0, 10.0, "SPEAKER_00", ["SPEAKER_01"], "qa")
    ]


def test_build_exchanges_replaces_rows_and_skips_undiarized_videos(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    other = transcribed(db_session, "b")
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")

    first = build_exchanges(db_session)
    again = build_exchanges(db_session, video_ids=[video.id, other.id])

    assert (first.videos, first.exchanges) == (1, 1) == (again.videos, again.exchanges)
    assert [e[4] for e in exchanges_of(db_session, video)] == ["Nikhil Kamath"]
    assert exchanges_of(db_session, other) == []
    assert build_exchanges(db_session, video_ids=[]).videos == 0


def test_build_exchanges_stops_at_conversation_cuts(db_session, tmp_path):
    # compilation: clip 1 is SPEAKER_00 asking SPEAKER_01, clip 2 (chapter at 60 s) is a new
    # person. Without the cut SPEAKER_02's clip would be the tail of the first exchange.
    turns = [Turn(0.0, 5.0, "SPEAKER_00"), Turn(5.0, 55.0, "SPEAKER_01")]
    turns += [Turn(60.0, 120.0, "SPEAKER_02")]
    video = transcribed(db_session, "a")
    give_audio(tmp_path, "a")
    diarize_videos(db_session, FakeDiarizer(turns, {}), tmp_path)
    video.chapters = [
        {"start": 0.0, "end": 60.0, "title": "one"},
        {"start": 60.0, "end": 120.0, "title": "two"},
    ]
    db_session.flush()

    build_exchanges(db_session)

    assert [(e[0], e[1], e[5]) for e in exchanges_of(db_session, video)] == [
        (0.0, 55.0, ["SPEAKER_01"])
    ]


def _talk_video(session, tmp_path):
    video = make_video(session, make_channel(session), title="A podcast")
    video.youtube_video_id = "t"
    segs = [
        {"text": "So why did you leave Google?", "start": 0.0, "duration": 40.0},
        {"text": "Because it was time.", "start": 40.0, "duration": 20.0},
        {"text": "Thanks for that.", "start": 60.0, "duration": 4.0},
        {"text": "Anytime.", "start": 64.0, "duration": 6.0},
    ]
    session.add(Transcript(video_id=video.id, language="en", is_generated=True, segments=segs))
    session.flush()
    give_audio(tmp_path, "t")
    turns = [Turn(0.0, 40.0, "SPEAKER_00"), Turn(40.0, 60.0, "SPEAKER_01")]
    turns += [Turn(60.0, 64.0, "SPEAKER_00"), Turn(64.0, 70.0, "SPEAKER_01")]
    diarize_videos(session, FakeDiarizer(turns, {}), tmp_path)
    return video


def test_build_exchanges_with_the_llm_labeler_stores_source_and_kind(db_session, tmp_path):
    from raven.models import LLMCache

    video = _talk_video(db_session, tmp_path)
    prompts = []

    def fake(system, user):
        prompts.append(user)
        q = "leave Google" in user.split("Turn to judge")[1]
        return {"question": q, "kind": "qa" if q else "none", "confidence": 0.9}

    report = build_exchanges(db_session, labeler="llm", model=fake)

    rows = db_session.scalars(select(ExchangeRow).where(ExchangeRow.video_id == video.id)).all()
    assert [(r.asker, r.answerers, r.kind, r.source, r.confidence) for r in rows] == [
        ("SPEAKER_00", ["SPEAKER_01"], "qa", "llm", 0.9)
    ]
    assert (report.videos, report.exchanges) == (1, 1)
    assert len(prompts) == 3  # every hand-off answered for 3 s or more is asked about
    assert db_session.query(LLMCache).count() == 0  # a plain callable: the caller owns caching


def test_build_exchanges_with_rules_needs_no_model(db_session, tmp_path):
    video = _talk_video(db_session, tmp_path)
    build_exchanges(db_session, labeler="rules")
    rows = db_session.scalars(select(ExchangeRow).where(ExchangeRow.video_id == video.id)).all()
    assert [(r.asker, r.source) for r in rows] == [("SPEAKER_00", "rules")]


# ---------------------------------------------------------------- voice profiles (V2)


def person_named(session: Session, name: str) -> Person:
    return session.scalar(select(Person).where(Person.name == name))


def test_a_narrator_gets_no_voice_profile(db_session, tmp_path):
    diarized_video(db_session, tmp_path)
    turns = [Turn(0.0, 40.0, "Nikhil Kamath"), Turn(40.0, 60.0, "AI Narrator")]

    name_from_reference(db_session, reference_for("a", turns))

    narrator = person_named(db_session, "AI Narrator")
    assert (narrator.voice_embedding, narrator.voice_samples) == (None, 0)
    assert person_named(db_session, "Nikhil Kamath").voice_samples == 1


def test_rebuild_profiles_fixes_an_existing_narrator_profile(db_session, tmp_path):
    video = diarized_video(db_session, tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    name_label(db_session, video, "SPEAKER_01", "Narrator")
    narrator = person_named(db_session, "Narrator")
    narrator.voice_embedding, narrator.voice_samples = [0.0, 1.0, 0.0], 2
    db_session.flush()

    assert rebuild_voice_profiles(db_session) == 2

    db_session.refresh(narrator)
    assert (narrator.voice_embedding, narrator.voice_samples) == (None, 0)
    nikhil = person_named(db_session, "Nikhil Kamath")
    assert (nikhil.voice_samples, list(nikhil.voice_embedding)) == (1, [1.0, 0.0, 0.0])


def seed_profiles(session: Session, tmp_path: Path) -> None:
    """Asha: two samples at right angles. Bala: one, along Asha's first. Narrator: ignored."""
    for youtube_id, embeddings in (
        ("a", {"SPEAKER_00": [2.0, 0.0], "SPEAKER_01": [3.0, 0.0]}),
        ("b", {"SPEAKER_00": [0.0, 5.0], "SPEAKER_01": [1.0, 1.0]}),
    ):
        video = transcribed(session, youtube_id)
        give_audio(tmp_path, youtube_id)
        diarize_videos(session, FakeDiarizer(TURNS, embeddings), tmp_path, video_ids=[video.id])
        name_label(session, video, "SPEAKER_00", "Asha")
        name_label(session, video, "SPEAKER_01", "Bala" if youtube_id == "a" else "Narrator")
    rebuild_voice_profiles(session)


def test_profile_consistency_numbers(db_session, tmp_path):
    seed_profiles(db_session, tmp_path)

    asha, bala = profile_consistency(db_session)

    assert (asha.name, asha.samples, asha.nearest_other) == ("Asha", 2, "Bala")
    assert asha.mean_pairwise_cosine == pytest.approx(0.0)
    assert asha.nearest_cosine == pytest.approx(2**-0.5)  # profile (0.5, 0.5) vs (1, 0)
    assert (bala.name, bala.samples, bala.mean_pairwise_cosine) == ("Bala", 1, None)
    assert bala.nearest_other == "Asha"
    assert bala.nearest_cosine == pytest.approx(2**-0.5)


# ---------------------------------------------------------------- turns_v1


def turns_video(session: Session, tmp_path: Path, diarize: bool = True) -> Video:
    """Host asks at 0-4 s, the guest answers in two parts (12 s pause), the host asks again."""
    video = transcribed(session, "a")
    session.scalar(select(Transcript).where(Transcript.video_id == video.id)).segments = [
        {"text": "what about gold?", "start": 0.0, "duration": 4.0},
        {"text": "gold is strong.", "start": 4.0, "duration": 4.0},
        {"text": "central banks buy it.", "start": 20.0, "duration": 4.0},
        {"text": "and nvidia?", "start": 24.0, "duration": 4.0},
        {"text": "too expensive.", "start": 28.0, "duration": 4.0},
    ]
    session.flush()
    if diarize:
        turns = [
            Turn(0.0, 4.0, "SPEAKER_00"),
            Turn(4.0, 24.0, "SPEAKER_01"),
            Turn(24.0, 28.0, "SPEAKER_00"),
            Turn(28.0, 32.0, "SPEAKER_01"),
        ]
        give_audio(tmp_path, "a")
        diarize_videos(session, FakeDiarizer(turns, {}), tmp_path)
        name_label(session, video, "SPEAKER_00", "Nikhil Kamath")
    return video


def turns_chunks(session: Session, video: Video) -> list[TranscriptChunk]:
    # rechunk: diarizing already made turns_v1 chunks, before the test named anyone
    chunk_videos(
        session, make_chunker("turns_v1", count_tokens=word_count), clean=list, rechunk=True
    )
    return list(
        session.scalars(
            select(TranscriptChunk)
            .where(TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == "turns_v1")
            .order_by(TranscriptChunk.chunk_index)
        )
    )


def test_turns_chunks_of_a_diarized_video_follow_the_speakers(db_session, tmp_path):
    video = turns_video(db_session, tmp_path)

    chunks = turns_chunks(db_session, video)

    assert [(c.text, c.context) for c in chunks] == [
        ("what about gold? gold is strong.", None),
        ("central banks buy it.", "Q (Nikhil Kamath): what about gold?"),
        ("and nvidia? too expensive.", None),  # the host speaking again ends the chunk
    ]
    assert chunks[1].speakers == []  # the unnamed guest is never listed


def test_turns_chunks_of_an_undiarized_video_use_plain_pause_rules(db_session, tmp_path):
    video = turns_video(db_session, tmp_path, diarize=False)

    chunks = turns_chunks(db_session, video)

    assert [(c.text, c.context) for c in chunks] == [
        ("what about gold? gold is strong.", None),
        ("central banks buy it. and nvidia? too expensive.", None),
    ]


def test_context_is_embedded_with_the_text_but_the_text_stays_the_quote(db_session, tmp_path):
    video = turns_video(db_session, tmp_path)
    turns_chunks(db_session, video)
    embedder = KeywordEmbedder()

    assert embed_missing_chunks(db_session, "turns_v1", embedder) == 3

    assert embedder.calls == [
        [
            "what about gold? gold is strong.",
            "Q (Nikhil Kamath): what about gold?\n\ncentral banks buy it.",
            "and nvidia? too expensive.",
        ]
    ]
    stored = db_session.scalar(
        select(TranscriptChunk).where(
            TranscriptChunk.chunk_index == 1, TranscriptChunk.chunker == "turns_v1"
        )
    )
    assert stored.text == "central banks buy it."


# ---------------------------------------------------------------- CLI: exchanges, profiles


def use_session(monkeypatch, session: Session) -> None:
    @contextmanager
    def fake_session():
        yield session

    monkeypatch.setattr(cli, "open_session", fake_session)


def test_cli_exchanges_rebuilds_and_shows(db_session, tmp_path, monkeypatch):
    video = diarized_video(db_session, tmp_path)
    video.title = "WTF with a guest"
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    use_session(monkeypatch, db_session)

    result = CliRunner().invoke(cli.app, ["speakers", "exchanges", "--video", "a", "--show"])

    assert result.exit_code == 0, result.output
    assert result.output == (
        "videos=1 exchanges=1 labeler=host\n"
        "turns_v2 chunks rebuilt: 1; chunks tagged: 1\n"
        "WTF with a guest\n"
        "  00:00-01:00  Q 00:00-00:40  Nikhil Kamath -> SPEAKER_01  [qa]\n"
    )


def test_cli_profiles_and_rebuild_profiles(db_session, tmp_path, monkeypatch):
    use_session(monkeypatch, db_session)
    empty = CliRunner().invoke(cli.app, ["speakers", "profiles"])
    assert empty.output == "no people yet (run `raven speakers name`)\n"
    seed_profiles(db_session, tmp_path)

    rebuilt = CliRunner().invoke(cli.app, ["speakers", "rebuild-profiles"])
    result = CliRunner().invoke(cli.app, ["speakers", "profiles"])

    assert rebuilt.output == "people_updated=3\n"
    assert result.output == (
        "name  samples  mean_cosine  nearest_other (cosine)\n"
        "Asha        2         0.00  Bala (0.71)\n"
        "Bala        1            -  Asha (0.71)\n"
    )


def test_refresh_turns_chunks_after_naming_updates_headers(db_session, tmp_path):
    from raven.speakers.pipeline import refresh_turns_chunks

    video = turns_video(db_session, tmp_path, diarize=False)
    turns = [
        Turn(0.0, 4.0, "SPEAKER_00"),
        Turn(4.0, 24.0, "SPEAKER_01"),
        Turn(24.0, 28.0, "SPEAKER_00"),
        Turn(28.0, 32.0, "SPEAKER_01"),
    ]
    give_audio(tmp_path, "a")
    diarize_videos(db_session, FakeDiarizer(turns, {}), tmp_path)
    before = turns_chunks(db_session, video)  # nobody is named yet
    assert before[1].context == "Q (SPEAKER_00): what about gold?"

    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    made = refresh_turns_chunks(
        db_session, video.id, chunker=make_chunker("turns_v1", count_tokens=word_count)
    )

    rows = db_session.scalars(
        select(TranscriptChunk)
        .where(TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == "turns_v1")
        .order_by(TranscriptChunk.chunk_index)
    ).all()
    assert made == 3
    assert rows[1].context == "Q (Nikhil Kamath): what about gold?"


def test_diarizing_creates_turns_v2_chunks_even_if_none_existed(db_session, tmp_path):
    # turns_v2 is the preferred chunker wherever there are speaker turns (Exp 4), so a video
    # gets its turns_v2 chunks as soon as it is diarized, without a separate `ingest chunk`.
    video = turns_video(db_session, tmp_path)  # diarizes; no chunks existed before

    made = {
        c.chunker
        for c in db_session.scalars(
            select(TranscriptChunk).where(TranscriptChunk.video_id == video.id)
        )
    }
    assert made == {"turns_v2"}


def test_refresh_turns_chunks_does_nothing_without_a_diarization(db_session, tmp_path):
    from raven.speakers.pipeline import refresh_turns_chunks

    video = turns_video(db_session, tmp_path, diarize=False)
    assert refresh_turns_chunks(db_session, video.id) == 0
    assert db_session.scalar(select(TranscriptChunk.id).limit(1)) is None


def test_preferred_chunks_are_turns_v2_where_diarized_else_pause_v1(db_session, tmp_path):
    from raven.ingest.chunking.preferred import preferred_chunks_query

    diarized = turns_video(db_session, tmp_path)  # gets turns_v2 on diarize
    plain = transcribed(db_session, "b")
    for name in ("pause_v1", "turns_v1", "turns_v2"):  # every chunker over every video
        chunk_videos(db_session, make_chunker(name, count_tokens=word_count), rechunk=True)

    picked = {(c.video_id, c.chunker) for c in db_session.scalars(preferred_chunks_query())}
    # diarized -> turns_v2 only; not diarized -> pause_v1 only (its turns chunks are just
    # pause rules without overlap, so they're not preferred); turns_v1 is never picked
    assert picked == {(diarized.id, "turns_v2"), (plain.id, "pause_v1")}


def test_ingest_chunk_auto_uses_turns_v2_where_diarized_else_pause_v1(
    db_session, tmp_path, monkeypatch
):
    diarized = turns_video(db_session, tmp_path)
    plain = transcribed(db_session, "b")
    db_session.query(TranscriptChunk).delete()
    db_session.flush()

    @contextmanager
    def fake_session():
        yield db_session

    monkeypatch.setattr(cli, "open_session", fake_session)
    result = CliRunner().invoke(cli.app, ["ingest", "chunk"])

    assert result.exit_code == 0, result.output
    made = {(c.video_id, c.chunker) for c in db_session.scalars(select(TranscriptChunk))}
    assert made == {(diarized.id, "turns_v2"), (plain.id, "pause_v1")}
    assert "turns_v2: 1 videos" in result.output and "pause_v1: 1 videos" in result.output


def test_cli_bench_exchanges_scores_stored_exchanges(db_session, tmp_path, monkeypatch):
    video = _talk_video(db_session, tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    build_exchanges(db_session, labeler="rules")
    refs = tmp_path / "refs"
    refs.mkdir()
    gold = {
        "video_id": "t",
        "turns": [
            {"start": 0, "end": 40, "label": "Nikhil Kamath", "question": True},
            {"start": 40, "end": 60, "label": "Guest"},
        ],
    }
    (refs / "t.json").write_text(json.dumps(gold))
    use_session(monkeypatch, db_session)
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(
        cli.app, ["bench", "exchanges", "--reference-dir", str(refs), "--show"]
    )

    assert result.exit_code == 0, result.output
    assert "| t | 1 | 1 | 1.00 / 1.00 | 1 / 0 / 0 | 1.00 | 1.00 |" in result.output


def test_cli_export_turns_writes_turns_names_and_the_llm_cache(db_session, tmp_path, monkeypatch):
    from raven.models import LLMCache

    video = _talk_video(db_session, tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    db_session.add(LLMCache(model="m", prompt_hash="a" * 64, answer={"question": True}))
    db_session.flush()
    use_session(monkeypatch, db_session)

    result = CliRunner().invoke(cli.app, ["speakers", "export-turns", str(tmp_path / "out")])

    assert result.exit_code == 0, result.output
    data = json.loads((tmp_path / "out" / "t.turns.json").read_text())
    assert data["names"]["SPEAKER_00"] == "Nikhil Kamath"
    assert data["turns_named"][0]["label"] == "Nikhil Kamath"
    assert len(data["turns_raw"]) == 4
    by_label = {s["label"]: s for s in data["speakers"]}
    assert by_label["SPEAKER_00"]["name"] == "Nikhil Kamath"
    assert by_label["SPEAKER_01"]["name"] is None
    assert by_label["SPEAKER_00"]["speaking_seconds"] > 0
    cache = (tmp_path / "out" / "llm_cache.jsonl").read_text().splitlines()
    assert json.loads(cache[0])["answer"] == {"question": True}


def test_turns_v1_binds_a_guest_question_from_the_stored_exchanges(db_session, tmp_path):
    video = _talk_video(db_session, tmp_path)

    def guest_asks(system, user):
        q = "Because it was time." in user.split("Turn to judge")[1]
        return {"question": q, "kind": "qa" if q else "none", "confidence": 0.9}

    build_exchanges(db_session, labeler="llm", model=guest_asks)
    rows = db_session.scalars(select(ExchangeRow).where(ExchangeRow.video_id == video.id)).all()
    assert [(r.asker, r.answerers) for r in rows] == [("SPEAKER_01", ["SPEAKER_00"])]

    chunk_videos(db_session, make_chunker("turns_v1", count_tokens=word_count), rechunk=True)

    chunks = db_session.scalars(
        select(TranscriptChunk)
        .where(TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == "turns_v1")
        .order_by(TranscriptChunk.start_seconds)
    ).all()
    # SPEAKER_01's question run shares a chunk with SPEAKER_00's reply (T3')
    assert any("Because it was time." in c.text and "Thanks for that." in c.text for c in chunks)


def test_turns_questions_host_ignores_the_stored_exchanges(db_session, tmp_path):
    video = _talk_video(db_session, tmp_path)

    def guest_asks(system, user):
        q = "Because it was time." in user.split("Turn to judge")[1]
        return {"question": q, "kind": "qa" if q else "none", "confidence": 0.9}

    build_exchanges(db_session, labeler="llm", model=guest_asks)

    def texts(mode):
        chunk_videos(
            db_session,
            make_chunker("turns_v1", count_tokens=word_count),
            rechunk=True,
            turns_questions=mode,
        )
        return [
            (c.text, c.context)
            for c in db_session.scalars(
                select(TranscriptChunk)
                .where(TranscriptChunk.video_id == video.id, TranscriptChunk.chunker == "turns_v1")
                .order_by(TranscriptChunk.start_seconds)
            )
        ]

    assert texts("host") != texts("stored")
    with pytest.raises(ValueError):
        texts("llm")


# ---------------------------------------------------------------- automatic naming (2f+)


def test_auto_name_writes_probable_names_for_unknown_voices_only(db_session, tmp_path):
    from raven.models import Person
    from raven.speakers.pipeline import auto_name_videos

    video = _talk_video(db_session, tmp_path)
    video.title = "Nikhil Kamath x Nikesh Arora"
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")  # verified, manual
    rows = {r.label: r for r in db_session.scalars(select(VideoSpeaker))}
    rows["SPEAKER_00"].embedding = [1.0, 0.0, 0.0]
    rows["SPEAKER_01"].embedding = [0.0, 1.0, 0.0]
    db_session.flush()
    asked = []

    def model(system, user):
        asked.append(user)
        return {"SPEAKER_01": {"name": "Nikesh Arora", "confidence": 0.9}}

    report = auto_name_videos(db_session, model=model)

    db_session.expire_all()
    rows = {r.label: r for r in db_session.scalars(select(VideoSpeaker))}
    assert (rows["SPEAKER_00"].person.name, rows["SPEAKER_00"].attribution) == (
        "Nikhil Kamath",
        "verified",
    )  # never touched
    s01 = rows["SPEAKER_01"]
    assert (s01.person.name, s01.attribution, s01.method, s01.confidence) == (
        "Nikesh Arora",
        "probable",
        "llm",
        0.9,
    )
    assert "SPEAKER_00" not in asked[0]  # verified voices are not asked about
    # probable names never feed voice profiles (only verified do, V1)
    nikesh = db_session.scalar(select(Person).where(Person.name == "Nikesh Arora"))
    assert nikesh.voice_embedding is None
    assert [(n.label, n.name, n.method) for n in report.named] == [
        ("SPEAKER_01", "Nikesh Arora", "llm")
    ]


def test_auto_name_dry_run_writes_nothing(db_session, tmp_path):
    from raven.speakers.pipeline import auto_name_videos

    _talk_video(db_session, tmp_path).title = "Nikhil Kamath x Nikesh Arora"
    db_session.flush()

    def model(system, user):
        return {"SPEAKER_01": {"name": "Nikesh Arora", "confidence": 0.9}}

    report = auto_name_videos(db_session, model=model, apply=False)

    assert [n.name for n in report.named] == ["Nikesh Arora"]
    assert all(r.person_id is None for r in db_session.scalars(select(VideoSpeaker)))


def test_cli_auto_name_without_llm_is_a_dry_run_by_default(db_session, tmp_path, monkeypatch):
    _talk_video(db_session, tmp_path)
    use_session(monkeypatch, db_session)

    result = CliRunner().invoke(cli.app, ["speakers", "auto-name", "--no-llm"])

    assert result.exit_code == 0, result.output
    assert "would name (dry run; --apply to write) 0 voices" in result.output


# ---------------------------------------------------------------- naming by hand


def test_set_name_writes_verified_names_and_feeds_voice_profiles(db_session, tmp_path):
    from raven.models import Person
    from raven.speakers.pipeline import set_speaker_names

    video = _talk_video(db_session, tmp_path)
    rows = {r.label: r for r in db_session.scalars(select(VideoSpeaker))}
    rows["SPEAKER_01"].embedding = [0.0, 1.0, 0.0]
    name_label(db_session, video, "SPEAKER_01", "Tanmay", attribution="probable")

    named = set_speaker_names(db_session, video.youtube_video_id, {"SPEAKER_01": "Tanmay Bhat"})

    db_session.expire_all()
    s01 = speaker_rows(db_session, video)["SPEAKER_01"]
    assert (s01.person.name, s01.attribution, s01.method, s01.confidence) == (
        "Tanmay Bhat",
        "verified",
        "manual",
        1.0,
    )
    assert [(n.label, n.name) for n in named] == [("SPEAKER_01", "Tanmay Bhat")]
    tanmay = db_session.scalar(select(Person).where(Person.name == "Tanmay Bhat"))
    assert tanmay.voice_samples == 1  # verified: feeds the profile (V1)


def test_set_name_refuses_a_name_already_on_another_label(db_session, tmp_path):
    from raven.speakers.pipeline import NamingError, set_speaker_names

    video = _talk_video(db_session, tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")

    with pytest.raises(NamingError, match="already on SPEAKER_00"):
        set_speaker_names(db_session, video.youtube_video_id, {"SPEAKER_01": "Nikhil Kamath"})
    with pytest.raises(NamingError, match="no such label"):
        set_speaker_names(db_session, video.youtube_video_id, {"SPEAKER_09": "Umang Bedi"})
    # swapping two labels in one call is fine
    got = set_speaker_names(
        db_session,
        video.youtube_video_id,
        {"SPEAKER_00": "Umang Bedi", "SPEAKER_01": "Nikhil Kamath"},
    )
    assert [n.name for n in got] == ["Umang Bedi", "Nikhil Kamath"]


def test_cli_set_name_takes_label_name_pairs(db_session, tmp_path, monkeypatch):
    video = _talk_video(db_session, tmp_path)
    use_session(monkeypatch, db_session)

    result = CliRunner().invoke(
        cli.app,
        ["speakers", "set-name", "--video", video.youtube_video_id, "SPEAKER_01=Tanmay Bhat"],
    )
    assert result.exit_code == 0, result.output
    assert "SPEAKER_01 -> Tanmay Bhat  (verified)" in result.output

    bad = CliRunner().invoke(
        cli.app, ["speakers", "set-name", "--video", video.youtube_video_id, "SPEAKER_01"]
    )
    assert bad.exit_code != 0


# ---------------------------------------------------------------- X1 non-speech labels


def test_a_non_speech_label_is_credited_with_nothing(db_session, tmp_path, monkeypatch):
    from raven.speakers.pipeline import non_speech, video_speaker_context

    video = turns_video(db_session, tmp_path, diarize=False)
    turns = [
        Turn(0.0, 4.0, "SPEAKER_00"),
        Turn(4.0, 24.0, "SPEAKER_01"),
        Turn(24.0, 28.0, "SPEAKER_00"),
        Turn(28.0, 32.0, "SPEAKER_01"),
    ]
    slivers = [Turn(s, s + 0.3, "SPEAKER_02") for s in (3.8, 10.0, 20.0, 23.9, 27.9)]
    give_audio(tmp_path, "a")
    diarize_videos(db_session, FakeDiarizer(turns + slivers, {}), tmp_path)
    name_label(db_session, video, "SPEAKER_00", "Nikhil Kamath")
    name_label(db_session, video, "SPEAKER_02", "Ghost", attribution="probable")
    d = db_session.scalar(select(Diarization).where(Diarization.video_id == video.id))

    assert non_speech(db_session, d) == {"SPEAKER_02"}
    smoothed, _ = video_speaker_context(db_session, video.id)
    assert {t.label for t in smoothed} == {"SPEAKER_00", "SPEAKER_01"}
    build_exchanges(db_session, labeler="rules")
    assign_chunk_speakers(db_session)
    askers = {e.asker for e in db_session.scalars(select(ExchangeRow))}
    answerers = {a for e in db_session.scalars(select(ExchangeRow)) for a in e.answerers}
    tags = {s for c in db_session.scalars(select(TranscriptChunk)) for s in c.speakers}
    assert "Ghost" not in askers | answerers | tags

    use_session(monkeypatch, db_session)
    shown = CliRunner().invoke(cli.app, ["speakers", "show", "--video", "a"])
    assert "non-speech (Ghost  probable" in shown.output

    name_label(db_session, video, "SPEAKER_02", "Ghost", attribution="verified")
    assert non_speech(db_session, d) == set()  # a verified person is never dropped


# ---------------------------------------------------------------- 2g roles


def test_roles_are_stored_and_the_registry_sets_the_host(db_session, tmp_path, monkeypatch):
    from raven.models import ChannelHost
    from raven.speakers.pipeline import assign_video_roles, video_host

    video = turns_video(db_session, tmp_path)  # host asks, the guest answers for 20 s
    name_label(db_session, video, "SPEAKER_01", "Asha", attribution="probable")

    assign_video_roles(db_session)
    rows = speaker_rows(db_session, video)
    assert (rows["SPEAKER_00"].role, rows["SPEAKER_00"].role_signal) == ("host", "handoffs")
    assert rows["SPEAKER_01"].role == "guest"

    # list the guest as the channel's host: the registry beats behaviour, everywhere
    asha = db_session.scalar(select(Person).where(Person.name == "Asha"))
    db_session.add(ChannelHost(channel_id=video.channel_id, person_id=asha.id))
    db_session.flush()
    assign_video_roles(db_session)
    db_session.expire_all()
    rows = speaker_rows(db_session, video)
    assert (rows["SPEAKER_01"].role, rows["SPEAKER_01"].role_signal) == ("host", "registry")
    assert rows["SPEAKER_00"].role == "guest"
    turns = named_turns(db_session, video)
    assert video_host(db_session, video, turns) == "Asha"

    use_session(monkeypatch, db_session)
    shown = CliRunner().invoke(cli.app, ["speakers", "show", "--video", video.youtube_video_id])
    assert "[host, registry]" in shown.output


def test_cli_hosts_adds_lists_and_removes(db_session, tmp_path, monkeypatch):
    video = _talk_video(db_session, tmp_path)
    channel = video.channel
    use_session(monkeypatch, db_session)
    run = CliRunner().invoke

    added = run(cli.app, ["speakers", "hosts", "--channel", channel.name, "--add", "Nikhil Kamath"])
    assert added.exit_code == 0, added.output
    assert f"{channel.name}: Nikhil Kamath (host)" in added.output
    co = run(cli.app, ["speakers", "hosts", "--channel", channel.name, "--add", "Ana", "--co-host"])
    assert "Ana (co-host)" in co.output
    gone = run(cli.app, ["speakers", "hosts", "--channel", channel.name, "--remove", "Ana"])
    assert "Ana" not in gone.output
    roles = run(cli.app, ["speakers", "roles"])
    assert roles.exit_code == 0 and "voices=" in roles.output
    bad = run(cli.app, ["speakers", "hosts", "--channel", "nope", "--add", "X"])
    assert bad.exit_code == 1


def test_set_name_same_person_puts_one_name_on_two_labels(db_session, tmp_path):
    from raven.speakers.pipeline import NamingError, set_speaker_names

    video = _talk_video(db_session, tmp_path)
    both = {"SPEAKER_00": "Raj Shamani", "SPEAKER_01": "Raj Shamani"}
    with pytest.raises(NamingError, match="same_person"):
        set_speaker_names(db_session, video.youtube_video_id, both)

    set_speaker_names(db_session, video.youtube_video_id, both, same_person=True)
    db_session.expire_all()
    rows = speaker_rows(db_session, video)
    assert {r.person.name for r in rows.values()} == {"Raj Shamani"}
    raj = db_session.scalar(select(Person).where(Person.name == "Raj Shamani"))
    assert raj.voice_samples == sum(r.embedding is not None for r in rows.values())
    # named turns merge the two labels into one speaker
    assert {t.label for t in named_turns(db_session, video)} == {"Raj Shamani"}
