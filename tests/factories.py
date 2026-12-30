"""Tiny helpers to create rows in tests without repeating boilerplate."""

from datetime import UTC, datetime
from itertools import count

from sqlalchemy.orm import Session

from raven.models import Channel, TranscriptChunk, Video

_seq = count(1)


def make_channel(session: Session, name: str = "Creator A") -> Channel:
    n = next(_seq)
    channel = Channel(youtube_channel_id=f"UC_test_{n}", name=name)
    session.add(channel)
    session.flush()
    return channel


def make_video(
    session: Session,
    channel: Channel,
    title: str = "NVIDIA outlook",
    published_at: datetime | None = None,
) -> Video:
    n = next(_seq)
    video = Video(
        youtube_video_id=f"vid_{n}",
        channel_id=channel.id,
        title=title,
        published_at=published_at or datetime(2026, 12, 7, tzinfo=UTC),
    )
    session.add(video)
    session.flush()
    return video


def make_chunk(
    session: Session,
    video: Video,
    text: str = "nvidia ka valuation abhi bahut high hai",
    chunk_index: int = 0,
    start: float = 0.0,
    end: float = 30.0,
    chunker: str = "test_v1",
    embedding: list[float] | None = None,
) -> TranscriptChunk:
    chunk = TranscriptChunk(
        video_id=video.id,
        chunker=chunker,
        chunk_index=chunk_index,
        text=text,
        start_seconds=start,
        end_seconds=end,
        embedding=embedding,
    )
    session.add(chunk)
    session.flush()
    return chunk


def load_cibil_episode(session: Session) -> Video:
    """The CIBIL-myth stretch (14:00-16:00) of `YRCwfsryyLg` (Raj Shamani asks, Bhavesh Jain
    answers), cut from the real episode into tests/fixtures/answers/yrc_cibil.json: raw caption
    segments, the human reference turns, and the stored exchanges.

    Labels: SPEAKER_00 = Bhavesh Jain (verified), SPEAKER_01 = Raj Shamani (verified). The
    diarization also has a SPEAKER_09 voice (a 4 s turn at 856 s, taken from Bhavesh's long
    turn) that is NOT named: its person is set but its attribution is 'unknown', so it must
    never be shown with a name.
    """
    import json
    from pathlib import Path

    from raven.models import Diarization, ExchangeRow, Person, Transcript, VideoSpeaker

    data = json.loads(
        (Path(__file__).parent / "fixtures" / "answers" / "yrc_cibil.json").read_text()
    )
    channel = make_channel(session, data["video"]["channel"])
    video = make_video(session, channel, data["video"]["title"])
    video.youtube_video_id = data["video"]["youtube_video_id"]
    video.transcript_status = "fetched"
    video.duration_seconds = data["video"]["duration_seconds"]
    session.add(
        Transcript(
            video_id=video.id,
            language=data["video"]["language"],
            is_generated=data["video"]["is_generated"],
            segments=data["segments"],
        )
    )
    labels = {"Bhavesh Jain": "SPEAKER_00", "Raj Shamani": "SPEAKER_01"}
    turns = [{**t, "label": labels[t["label"]]} for t in data["turns"]]
    turns.append({"start": 856.0, "end": 860.0, "label": "SPEAKER_09"})
    session.add(Diarization(video_id=video.id, model="reference", turns=turns))
    people = {}
    for name, label, role in (
        ("Bhavesh Jain", "SPEAKER_00", "guest"),
        ("Raj Shamani", "SPEAKER_01", "host"),
        ("Mystery Voice", "SPEAKER_09", None),
    ):
        person = Person(name=name)
        session.add(person)
        session.flush()
        people[name] = person
        session.add(
            VideoSpeaker(
                video_id=video.id,
                label=label,
                person_id=person.id,
                attribution="unknown" if name == "Mystery Voice" else "verified",
                role=role,
                speaking_seconds=100.0,
            )
        )
    for e in data["exchanges"]:
        session.add(
            ExchangeRow(
                video_id=video.id,
                start_seconds=e["start"],
                end_seconds=e["end"],
                question_start=e["question_start"],
                question_end=e["question_end"],
                asker=e["asker"],
                answerers=e["answerers"],
                kind=e["kind"],
            )
        )
    session.flush()
    return video
