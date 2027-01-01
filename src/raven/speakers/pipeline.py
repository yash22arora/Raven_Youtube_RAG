"""Database orchestration for speakers: audio -> diarization -> speakers on chunks.

Same shape as raven.ingest.pipeline: one stage per function, one commit per video, idempotent,
and the outside world (audio source, diarizer) passed in so the tests use fakes.

Naming people: every label starts as 'unknown' with no person. `name_from_reference` names the
labels of one video from a human-annotated reference (attribution 'verified', method 'manual')
and builds each person's voice profile. LLM proposals and voice matching come later (Phase 2c).

Rules (the tests check them):

    T1. Turns are smoothed when they are READ (`video_turns`: merge_turns, MERGE_GAP_SECONDS),
        never when they are stored. `diarizations.turns` stays pyannote's raw output, and
        `video_speakers.speaking_seconds` is computed from the raw turns (real speech time).
    V1. A person's voice profile is the mean of the L2-normalised embeddings of ALL their
        verified `video_speakers` rows that have an embedding; `voice_samples` is how many rows
        went in. It is recomputed from the rows, so re-running never double counts.
    V2. A role voice (narrator, exchanges.is_role) is not a person: its profile is NULL and
        voice_samples 0 (narrators differ per show, and their words aren't evidence).

    X1. `exchanges` rows are derived from the named, smoothed turns (named_turns) and replaced as
        a whole per video, after diarizing and after naming (names change asker and answerers).

    S1. A chunk lists a label only when it has a person AND attribution is not 'unknown', shown
        by the person's name. Everything else is left out, never shown as a name or as
        "SPEAKER_00". The order is speakers_for_span's (most speaking time first), and a person
        who owns two labels is listed once.
"""

import logging
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Any

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from raven.config import get_settings
from raven.ingest.clean import clean_segments
from raven.ingest.types import Segment
from raven.models import (
    Channel,
    ChannelHost,
    Diarization,
    ExchangeRow,
    Person,
    Transcript,
    TranscriptChunk,
    Video,
    VideoSpeaker,
)
from raven.speakers.diarize import Diarizer
from raven.speakers.evaluate import score_diarization
from raven.speakers.exchanges import (
    conversation_cuts,
    find_exchanges,
    is_role,
    pick_host,
    speaker_runs,
)
from raven.speakers.naming import (
    LabelInfo,
    label_evidence,
    propose_names,
    suggest_names,
    voice_match,
)
from raven.speakers.questions import (
    exchanges_from_labels,
    find_candidates,
    llm_label,
    rule_label,
)
from raven.speakers.reference import Reference
from raven.speakers.turns import (
    MERGE_GAP_SECONDS,
    Turn,
    merge_turns,
    non_speech_labels,
    speakers_for_span,
)
from raven.youtube.audio import AudioFetchError, AudioSource, find_audio
from raven.youtube.transcripts import TranscriptBlocked

log = logging.getLogger(__name__)


@dataclass
class AudioReport:
    downloaded: int = 0
    existing: int = 0  # the file was already there
    failed: int = 0
    blocked: bool = False


@dataclass
class DiarizeReport:
    videos: int = 0
    speakers: int = 0  # labels stored
    missing_audio: int = 0  # candidates without an audio file (run fetch-audio)
    audio_deleted: int = 0  # files removed after a successful diarization (delete_audio)


@dataclass
class SpeakerReport:
    videos: int = 0
    chunks_tagged: int = 0  # chunks that got at least one speaker


@dataclass
class ExchangeReport:
    videos: int = 0
    exchanges: int = 0


@dataclass
class ProfileCheck:
    name: str
    samples: int  # verified sample embeddings
    mean_pairwise_cosine: float | None  # None with fewer than 2 samples
    nearest_other: str | None  # the other person whose profile is closest
    nearest_cosine: float | None


@dataclass
class NamedLabel:
    label: str
    name: str
    coverage: float  # share of the person's reference speech given to this label


@dataclass
class NamingReport:
    video: str  # YouTube video id
    named: list[NamedLabel]
    unmapped: list[str]  # labels left unknown
    chunks_tagged: int = 0


class NamingError(RuntimeError):
    """The reference cannot be applied (video unknown or not diarized)."""


def audio_path(audio_dir: Path, video: Video) -> Path:
    """The video's audio file: the one on disk (mp3 or older flac), else where an mp3 would go."""
    found = find_audio(audio_dir, video.youtube_video_id)
    return found if found is not None else audio_dir / f"{video.youtube_video_id}.mp3"


def fetch_audio(
    session: Session,
    source: AudioSource,
    audio_dir: Path,
    video_ids: Sequence[int] | None = None,
    limit: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
    delay_seconds: float = 2.0,
) -> AudioReport:
    """Download audio for videos that have a transcript and no diarization yet, newest first.

    A file already on disk counts as `existing` and costs no request. AudioFetchError marks
    only that video as failed; TranscriptBlocked stops the run. `limit` caps the videos tried.
    `video_ids` are database ids (videos.id), not YouTube ids.
    """
    query = (
        select(Video)
        .where(
            Video.id.in_(select(Transcript.video_id)),
            Video.id.not_in(select(Diarization.video_id)),
        )
        .order_by(Video.published_at.desc(), Video.id)
    )
    if video_ids is not None:
        query = query.where(Video.id.in_(video_ids))
    if limit is not None:
        query = query.limit(limit)
    report = AudioReport()
    requests = 0
    for video in list(session.scalars(query)):
        if audio_path(audio_dir, video).exists():
            report.existing += 1
            continue
        if requests > 0 and delay_seconds > 0:
            sleep(delay_seconds)
        requests += 1
        try:
            source.download(video.youtube_video_id, audio_dir)
        except TranscriptBlocked as exc:
            log.warning("blocked by YouTube on %s: %s", video.youtube_video_id, exc)
            report.blocked = True
            return report
        except AudioFetchError as exc:
            log.warning("no audio for %s: %s", video.youtube_video_id, exc)
            report.failed += 1
        except Exception:
            log.exception("failed to fetch audio for %s", video.youtube_video_id)
            report.failed += 1
        else:
            report.downloaded += 1
    return report


def diarize_videos(
    session: Session,
    diarizer: Diarizer,
    audio_dir: Path,
    video_ids: Sequence[int] | None = None,
    redo: bool = False,
    delete_audio: bool = False,
) -> DiarizeReport:
    """Diarize every video that has audio and no diarization yet, one commit per video.

    Stores the turns (`diarizations`) and one `video_speakers` row per label with its voice
    embedding and speaking seconds (the sum of that label's turn durations). With `redo`, videos
    that already have a diarization are done again: the turns are replaced and every label goes
    back to unknown (no person). Label ids are only comparable within one run, so an old name
    could end up on a different voice; naming runs again instead (a voice match restores known
    people). A vanished label's row is removed.
    Candidates are videos with a transcript; those without an audio file are counted in
    `missing_audio`. `video_ids` are database ids (videos.id), not YouTube ids. With
    `delete_audio`, each audio file is removed once its diarization is committed (saves disk; a
    later `--redo` then needs `fetch-audio` again, which is another YouTube request).
    """
    query = select(Video).where(Video.id.in_(select(Transcript.video_id))).order_by(Video.id)
    if video_ids is not None:
        query = query.where(Video.id.in_(video_ids))
    report = DiarizeReport()
    for video in list(session.scalars(query)):
        existing = session.scalar(select(Diarization).where(Diarization.video_id == video.id))
        if existing is not None and not redo:
            continue
        path = audio_path(audio_dir, video)
        if not path.exists():
            report.missing_audio += 1
            continue
        result = diarizer.diarize(path)

        seconds: dict[str, float] = {}
        for turn in result.turns:
            seconds[turn.label] = seconds.get(turn.label, 0.0) + (turn.end - turn.start)
        turns = [t.to_dict() for t in result.turns]
        if existing is None:
            session.add(Diarization(video_id=video.id, model=result.model, turns=turns))
        else:
            existing.model = result.model
            existing.turns = turns
        rows = {
            r.label: r
            for r in session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id))
        }
        for label, row in rows.items():
            if label not in seconds:
                session.delete(row)
        for label, total in seconds.items():
            row = rows.get(label)
            if row is None:
                row = VideoSpeaker(video_id=video.id, label=label)
                session.add(row)
            row.embedding = result.embeddings.get(label)
            row.speaking_seconds = round(total, 3)
            row.person_id, row.attribution, row.method, row.confidence = None, "unknown", None, None
        session.commit()
        report.videos += 1
        report.speakers += len(seconds)
        if delete_audio:  # only after the diarization is safely stored
            path.unlink(missing_ok=True)
            report.audio_deleted += 1
        # per video, so a crash on a later video never leaves this one without exchanges
        build_exchanges(session, video_ids=[video.id])
        refresh_turns_chunks(session, video.id)
        assign_video_roles(session, video_ids=[video.id])
    return report


def refresh_turns_chunks(session: Session, video_id: int, chunker: Any = None) -> int:
    """(Re)build a diarized video's turn-aware chunks (DIARIZED_CHUNKER, turns_v2 since Exp 4);
    returns chunks made (0 if not diarized).

    It is the preferred chunker wherever there are speaker turns, so diarizing a
    video creates them, and naming or re-diarizing rebuilds them: the boundaries and the
    "Q (<host>): ..." headers come from the speakers and go stale otherwise. Costs no API call;
    new chunk texts are embedded (through the cache) when the benchmark or retrieval needs them.
    """
    from raven.ingest.chunking.preferred import DIARIZED_CHUNKER
    from raven.ingest.chunking.registry import make_chunker  # local: ingest imports this module
    from raven.ingest.pipeline import chunk_videos

    if session.scalar(select(Diarization.id).where(Diarization.video_id == video_id)) is None:
        return 0
    report = chunk_videos(
        session, chunker or make_chunker(DIARIZED_CHUNKER), rechunk=True, video_ids=[video_id]
    )
    return report.chunks


def display_names(session: Session, video_id: int) -> dict[str, str]:
    """label -> name for the labels that may be shown (S1)."""
    names: dict[str, str] = {}
    for row in session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video_id)):
        if row.person is not None and row.attribution != "unknown":
            names[row.label] = row.person.name
    return names


def speaker_names_for_span(
    turns: Sequence[Turn], names: dict[str, str], start: float, end: float
) -> list[str]:
    """The names to store on a chunk spanning [start, end] (S1)."""
    result: list[str] = []
    for label in speakers_for_span(turns, start, end):
        name = names.get(label)
        if name is not None and name not in result:
            result.append(name)
    return result


def video_turns(
    diarization: Diarization,
    merge_gap: float = MERGE_GAP_SECONDS,
    drop: Iterable[str] = (),
) -> list[Turn]:
    """The turns to READ for a video: pyannote's raw turns with short pauses merged (T1),
    without the labels in `drop` (X1 non-speech labels; see `speech_turns`)."""
    dropped = set(drop)
    raw = [Turn.from_dict(d) for d in diarization.turns]
    return merge_turns([t for t in raw if t.label not in dropped], merge_gap)


def non_speech(session: Session, diarization: Diarization) -> set[str]:
    """X1 for one video: labels that average under 0.5 s a turn, unless a verified person."""
    verified = session.scalars(
        select(VideoSpeaker.label).where(
            VideoSpeaker.video_id == diarization.video_id, VideoSpeaker.attribution == "verified"
        )
    ).all()
    return non_speech_labels([Turn.from_dict(d) for d in diarization.turns], keep=verified)


def speech_turns(
    session: Session, diarization: Diarization, merge_gap: float = MERGE_GAP_SECONDS
) -> list[Turn]:
    """The turns everything downstream reads (exchanges, chunk speakers, turns chunkers,
    naming evidence): `video_turns` without the non-speech labels (X1)."""
    return video_turns(diarization, merge_gap, drop=non_speech(session, diarization))


def video_speaker_context(
    session: Session, video_id: int, merge_gap: float = MERGE_GAP_SECONDS
) -> tuple[list[Turn], dict[str, str]] | None:
    """(smoothed speech turns, label -> name) for a diarized video, else None."""
    diarization = session.scalar(select(Diarization).where(Diarization.video_id == video_id))
    if diarization is None:
        return None
    return speech_turns(session, diarization, merge_gap), display_names(session, video_id)


def named_turns(
    session: Session, video: Video, merge_gap: float = MERGE_GAP_SECONDS
) -> list[Turn] | None:
    """The smoothed turns with each label replaced by its person's name, else None.

    A label without a person, or with attribution 'unknown', keeps its raw label (SPEAKER_03).
    Returns None for a video without a diarization.
    """
    context = video_speaker_context(session, video.id, merge_gap)
    if context is None:
        return None
    turns, names = context
    return [Turn(t.start, t.end, names.get(t.label, t.label)) for t in turns]


def channel_registry(session: Session, channel_id: int) -> dict[str, str]:
    """2g registry for one channel: person name -> host / co-host."""
    rows = session.scalars(select(ChannelHost).where(ChannelHost.channel_id == channel_id))
    return {r.person.name: r.role for r in rows}


def video_host(session: Session, video: Video, turns: Sequence[Turn]) -> str | None:
    """The host of this video's conversation: a registry host who speaks in it (2g), else the
    channel's own person if they speak (e.g. "Nikhil Kamath" on "Nikhil Kamath Clips"), else
    who hands the floor over most (exchanges R4).
    Used by both the exchanges and the turns chunkers so they agree."""
    channel = session.get(Channel, video.channel_id)
    speaking = {t.label for t in turns}
    for name, role in sorted(channel_registry(session, video.channel_id).items()):
        if role == "host" and name in speaking:
            return name
    preferred = [channel.name] if channel is not None and channel.name else []
    return pick_host(speaker_runs(turns), preferred)


@dataclass
class RoleReport:
    videos: int = 0
    voices: int = 0
    by_role: dict = field(default_factory=dict)


def assign_video_roles(
    session: Session,
    video_ids: Sequence[int] | None = None,
    merge_gap: float = MERGE_GAP_SECONDS,
) -> RoleReport:
    """2g: store role / role_confidence / role_signal on every voice of the diarized videos
    (raven.speakers.roles G1-G6). Re-running replaces them; names, the registry and the turns
    are read fresh, so run it after naming or after editing the registry."""
    from raven.speakers.roles import assign_roles, voice_stats

    query = select(Diarization).order_by(Diarization.video_id)
    if video_ids is not None:
        query = query.where(Diarization.video_id.in_(video_ids))
    report = RoleReport()
    for d in list(session.scalars(query)):
        video = session.get(Video, d.video_id)
        rows = session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id)).all()
        noise = non_speech(session, d)
        stats = voice_stats(video_turns(d, merge_gap, drop=noise))
        names, sure = {}, {}
        for r in rows:
            if r.person is not None and r.attribution != "unknown":
                names[r.label] = r.person.name
                sure[r.label] = 1.0 if r.attribution == "verified" else (r.confidence or 0.0)
        roles = assign_roles(
            [r.label for r in rows],
            stats,
            names,
            sure,
            channel_registry(session, video.channel_id),
            noise,
        )
        for r in rows:
            got = roles[r.label]
            r.role, r.role_confidence, r.role_signal = got.role, got.confidence, got.signal
            report.by_role[got.role] = report.by_role.get(got.role, 0) + 1
        session.commit()
        report.videos += 1
        report.voices += len(rows)
    return report


def _clean_transcript(session: Session, video: Video) -> list[Segment]:
    transcript = session.scalars(
        select(Transcript)
        .where(Transcript.video_id == video.id)
        .order_by(Transcript.fetched_at.desc(), Transcript.id.desc())
    ).first()
    if transcript is None:
        return []
    return clean_segments(
        [Segment(s["text"], float(s["start"]), float(s["duration"])) for s in transcript.segments]
    )


def build_exchanges(
    session: Session,
    video_ids: Sequence[int] | None = None,
    merge_gap: float = MERGE_GAP_SECONDS,
    labeler: str | None = None,
    model: Callable[[str, str], dict] | None = None,
) -> ExchangeReport:
    """Replace the `exchanges` rows of every diarized video, commit per video (X1).

    `video_ids` are database ids (videos.id), not YouTube ids. `labeler` (default: the
    `question_labeler` setting): "host" (2e host rules R4-R6), or "rules" / "llm" (2f: every
    hand-off labelled from what was said, asked by anyone; raven.speakers.questions Q6).
    "llm" needs `model`; the CLI passes OpenAI behind the llm_cache table.
    """
    labeler = labeler or get_settings().question_labeler
    if labeler not in ("host", "rules", "llm"):
        raise ValueError(f"unknown labeler {labeler!r}: use host, rules or llm")
    if labeler == "llm" and model is None:
        raise ValueError("the llm labeler needs a model")
    query = select(Video).where(Video.id.in_(select(Diarization.video_id))).order_by(Video.id)
    if video_ids is not None:
        query = query.where(Video.id.in_(video_ids))
    report = ExchangeReport()
    for video in list(session.scalars(query)):
        turns = named_turns(session, video, merge_gap)
        assert turns is not None
        cuts = conversation_cuts(video.chapters, turns)
        if labeler == "host":
            found = find_exchanges(turns, host=video_host(session, video, turns), cuts=cuts)
        else:
            segments = _clean_transcript(session, video)
            candidates = find_candidates(turns, segments, cuts)
            if labeler == "llm":
                assert model is not None
                labelled = [(c, llm_label(c, segments, turns, model)) for c in candidates]
            else:
                labelled = [(c, rule_label(c)) for c in candidates]
            found = exchanges_from_labels(labelled)
        session.execute(delete(ExchangeRow).where(ExchangeRow.video_id == video.id))
        session.add_all(
            ExchangeRow(
                video_id=video.id,
                start_seconds=e.start,
                end_seconds=e.end,
                question_start=e.question_start,
                question_end=e.question_end,
                asker=e.asker,
                answerers=list(e.answerers),
                kind=e.kind,
                source=e.source,
                confidence=e.confidence,
            )
            for e in found
        )
        session.commit()
        report.videos += 1
        report.exchanges += len(found)
    return report


def assign_chunk_speakers(
    session: Session,
    video_ids: Sequence[int] | None = None,
    merge_gap: float = MERGE_GAP_SECONDS,
) -> SpeakerReport:
    """Set `speakers` on every chunk (all chunkers) of every diarized video, commit per video.

    Re-running replaces the old values, so a new name shows up after naming. Videos without a
    diarization are left alone. Turns are smoothed with `merge_gap` first (T1).
    `video_ids` are database ids (videos.id), not YouTube ids.
    """
    query = select(Video).where(Video.id.in_(select(Diarization.video_id))).order_by(Video.id)
    if video_ids is not None:
        query = query.where(Video.id.in_(video_ids))
    report = SpeakerReport()
    for video in list(session.scalars(query)):
        context = video_speaker_context(session, video.id, merge_gap)
        assert context is not None
        turns, names = context
        for chunk in session.scalars(
            select(TranscriptChunk).where(TranscriptChunk.video_id == video.id)
        ):
            chunk.speakers = speaker_names_for_span(
                turns, names, chunk.start_seconds, chunk.end_seconds
            )
            report.chunks_tagged += bool(chunk.speakers)
        session.commit()
        report.videos += 1
    return report


def _unit_samples(session: Session, person: Person) -> list[np.ndarray]:
    """The L2-normalised embeddings of the person's verified rows (V1)."""
    rows = session.scalars(
        select(VideoSpeaker)
        .where(
            VideoSpeaker.person_id == person.id,
            VideoSpeaker.attribution == "verified",
            VideoSpeaker.embedding.is_not(None),
        )
        .order_by(VideoSpeaker.id)
    ).all()
    unit = []
    for row in rows:
        v = np.asarray(row.embedding, dtype=float)
        norm = np.linalg.norm(v)
        if norm > 0:
            unit.append(v / norm)
    return unit


def update_voice_profile(session: Session, person: Person) -> None:
    """Rebuild the person's voice profile from their verified rows (V1); none for roles (V2)."""
    unit = [] if is_role(person.name) else _unit_samples(session, person)
    person.voice_embedding = [float(x) for x in np.mean(unit, axis=0)] if unit else None
    person.voice_samples = len(unit)


def rebuild_voice_profiles(session: Session) -> int:
    """Recompute every person's voice profile (V1, V2). Returns how many people were done."""
    people = session.scalars(select(Person).order_by(Person.id)).all()
    for person in people:
        update_voice_profile(session, person)
    session.commit()
    return len(people)


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))


def profile_consistency(session: Session) -> list[ProfileCheck]:
    """How alike each person's voice samples are, and who sounds closest to them. Read-only.

    Roles are left out. Most samples first, then by name.
    """
    people = [p for p in session.scalars(select(Person)) if not is_role(p.name)]
    profiles = {
        p.name: np.asarray(p.voice_embedding, dtype=float)
        for p in people
        if p.voice_embedding is not None and np.linalg.norm(p.voice_embedding) > 0
    }
    checks = []
    for person in people:
        unit = _unit_samples(session, person)
        pairs = [float(np.dot(a, b)) for a, b in combinations(unit, 2)]
        own = profiles.get(person.name)
        others = [
            (_cosine(own, other), name)
            for name, other in profiles.items()
            if own is not None and name != person.name
        ]
        cosine, nearest = max(others, default=(None, None))
        checks.append(
            ProfileCheck(
                name=person.name,
                samples=len(unit),
                mean_pairwise_cosine=float(np.mean(pairs)) if pairs else None,
                nearest_other=nearest,
                nearest_cosine=cosine,
            )
        )
    return sorted(checks, key=lambda c: (-c.samples, c.name))


def name_from_reference(
    session: Session, reference: Reference, merge_gap: float = MERGE_GAP_SECONDS
) -> NamingReport:
    """Name a video's speaker labels from a human reference, then tag its chunks.

    The video's smoothed turns are scored against the reference; each label that maps to a
    reference name gets that person (created if new), attribution 'verified', method 'manual' and
    confidence = the person's coverage (rounded to 3). Labels that map to nobody go back to
    unknown, losing an earlier manual name. Voice profiles of everyone touched are rebuilt (V1),
    and the video's exchanges are rebuilt with the new names (X1).
    """
    video = session.scalar(select(Video).where(Video.youtube_video_id == reference.video_id))
    if video is None:
        raise NamingError(f"video {reference.video_id!r} is not in the database")
    diarization = session.scalar(select(Diarization).where(Diarization.video_id == video.id))
    if diarization is None:
        raise NamingError(f"video {reference.video_id!r} is not diarized (run `speakers diarize`)")
    score = score_diarization(reference.turns, video_turns(diarization, merge_gap))
    coverage = {s.name: s.coverage for s in score.speakers}

    rows = {
        r.label: r
        for r in session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id))
    }
    touched: dict[int, Person] = {}
    named: list[NamedLabel] = []
    unmapped: list[str] = []
    for label in sorted(rows):
        row = rows[label]
        name = score.mapping.get(label)
        if name is None:
            if row.person is not None:
                touched[row.person.id] = row.person
            if row.method == "manual":
                row.person_id, row.attribution, row.method, row.confidence = (
                    None,
                    "unknown",
                    None,
                    None,
                )
            unmapped.append(label)
            continue
        person = session.scalar(select(Person).where(Person.name == name))
        if person is None:
            person = Person(name=name)
            session.add(person)
            session.flush()
        if row.person is not None:
            touched[row.person.id] = row.person
        row.person_id, row.attribution, row.method = person.id, "verified", "manual"
        row.confidence = round(coverage[name], 3)
        touched[person.id] = person
        named.append(NamedLabel(label, name, row.confidence))
    session.flush()
    session.expire_all()
    for person in touched.values():
        update_voice_profile(session, person)
    session.commit()
    tagged = assign_chunk_speakers(session, video_ids=[video.id], merge_gap=merge_gap)
    build_exchanges(session, video_ids=[video.id], merge_gap=merge_gap)
    refresh_turns_chunks(session, video.id)
    assign_video_roles(session, video_ids=[video.id], merge_gap=merge_gap)
    return NamingReport(reference.video_id, named, unmapped, tagged.chunks_tagged)


def set_speaker_names(
    session: Session,
    youtube_video_id: str,
    names: dict[str, str],
    merge_gap: float = MERGE_GAP_SECONDS,
    same_person: bool = False,
) -> list[NamedLabel]:
    """Name voices by hand (someone listened): label -> person, `verified`, method `manual`,
    confidence 1.0. Overwrites whatever the label had. Refuses a name already on another
    label of the video, or given twice, unless `same_person`: pyannote can split one person
    into two labels (talking to camera vs to a guest), and both are then that person. Voice
    profiles of everyone touched are rebuilt (V1: verified names feed them), then the chunk
    speakers, exchanges and turns_v2."""
    video = session.scalar(select(Video).where(Video.youtube_video_id == youtube_video_id))
    if video is None:
        raise NamingError(f"video {youtube_video_id!r} is not in the database")
    rows = {
        r.label: r
        for r in session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id))
    }
    if not rows:
        raise NamingError(f"video {youtube_video_id!r} is not diarized (run `speakers diarize`)")
    missing = sorted(set(names) - set(rows))
    if missing:
        raise NamingError(f"no such label in {youtube_video_id}: {', '.join(missing)}")
    wanted = [n.strip() for n in names.values()]
    if any(not n for n in wanted):
        raise NamingError("empty name")
    if len(set(wanted)) < len(wanted) and not same_person:
        raise NamingError("one name given to two labels (use same_person if it's one person)")
    for label, row in rows.items():
        other = label not in names and row.person is not None and row.attribution != "unknown"
        if other and row.person.name in wanted and not is_role(row.person.name) and not same_person:
            raise NamingError(f"{row.person.name!r} is already on {label} in {youtube_video_id}")
    touched: dict[int, Person] = {}
    named: list[NamedLabel] = []
    for label, name in sorted(names.items()):
        name = name.strip()
        row = rows[label]
        if row.person is not None:
            touched[row.person.id] = row.person
        person = session.scalar(select(Person).where(Person.name == name))
        if person is None:
            person = Person(name=name)
            session.add(person)
            session.flush()
        row.person_id, row.attribution, row.method, row.confidence = (
            person.id,
            "verified",
            "manual",
            1.0,
        )
        touched[person.id] = person
        named.append(NamedLabel(label, name, 1.0))
    session.flush()
    session.expire_all()
    for person in touched.values():
        update_voice_profile(session, person)
    session.commit()
    assign_chunk_speakers(session, video_ids=[video.id], merge_gap=merge_gap)
    build_exchanges(session, video_ids=[video.id], merge_gap=merge_gap)
    refresh_turns_chunks(session, video.id)
    assign_video_roles(session, video_ids=[video.id], merge_gap=merge_gap)
    return named


# ---------------------------------------------------------------- automatic naming (2f+)


@dataclass(frozen=True, slots=True)
class AutoNamed:
    video_id: str
    label: str
    name: str
    method: str
    confidence: float
    linked: bool = True  # False: a suggestion to confirm (N4), never written


@dataclass
class AutoNameReport:
    videos: int = 0
    named: list[AutoNamed] = field(default_factory=list)


def auto_name_videos(
    session: Session,
    video_ids: Sequence[int] | None = None,
    model: Callable[[str, str], dict] | None = None,
    apply: bool = True,
    merge_gap: float = MERGE_GAP_SECONDS,
) -> AutoNameReport:
    """Name the unknown voices of diarized videos (raven.speakers.naming N1-N3).

    Only labels still `unknown` are considered; verified and probable names are never changed,
    and names already used in the video are not given again. Names are written as `probable`
    with method voice / llm and their confidence. They don't feed voice profiles (only verified
    names do, V1), so a wrong guess can't spread to other videos by voice. With `apply`, the
    video's chunk speakers, exchanges and turns_v2 chunks are rebuilt; without it nothing is
    written (a dry run).
    """
    profiles = {
        p.name: np.asarray(p.voice_embedding, dtype=float)
        for p in session.scalars(select(Person).where(Person.voice_embedding.is_not(None)))
        if not is_role(p.name)
    }
    query = select(Diarization)
    if video_ids is not None:
        query = query.where(Diarization.video_id.in_(video_ids))
    report = AutoNameReport()
    for diarization in session.scalars(query).all():
        video = session.get(Video, diarization.video_id)
        rows = session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id)).all()
        noise = non_speech(session, diarization)  # X1: never named
        unknown = [r for r in rows if r.attribution == "unknown" and r.label not in noise]
        if not unknown:
            continue
        report.videos += 1
        taken = {r.person.name for r in rows if r.person is not None and r.attribution != "unknown"}
        ev = label_evidence(
            _clean_transcript(session, video),
            video_turns(diarization, merge_gap, drop=noise),
            names=display_names(session, video.id),
            chapters=video.chapters or [],
        )
        labels = [
            LabelInfo(
                r.label,
                r.speaking_seconds,
                r.embedding,
                ev.excerpts.get(r.label, []),
                ev.addressed.get(r.label, []),
            )
            for r in unknown
        ]
        chapters = [c.get("title", "") for c in (video.chapters or [])]
        proposals = propose_names(
            labels,
            profiles,  # N5: a voice may match a person already named in this video
            video.title or "",
            video.description or "",
            chapters,
            model,
            ev.opening,
            ev.links,
        )
        by_label = {r.label: r for r in unknown}
        unlinked: dict[str, str] = {}
        for label, p in sorted(proposals.items()):
            if p.name in taken and p.method != "voice" and not is_role(p.name):
                continue  # an LLM name already on another voice; a voice match may repeat (N5)
            report.named.append(
                AutoNamed(video.youtube_video_id, label, p.name, p.method, p.confidence, p.linked)
            )
            if apply and not p.linked:
                unlinked[label] = p.name
            if apply and p.linked:
                person = session.scalar(select(Person).where(Person.name == p.name))
                if person is None:
                    person = Person(name=p.name)
                    session.add(person)
                    session.flush()
                row = by_label[label]
                row.person_id, row.attribution = person.id, "probable"
                row.method, row.confidence = p.method, p.confidence
        if apply:
            session.commit()
            assign_chunk_speakers(session, video_ids=[video.id], merge_gap=merge_gap)
            build_exchanges(session, video_ids=[video.id], merge_gap=merge_gap)
            refresh_turns_chunks(session, video.id)
            assign_video_roles(session, video_ids=[video.id], merge_gap=merge_gap)
            if model is not None:  # what the speaker check will offer for the voices left
                suggest_voices(session, video, model, unlinked, merge_gap)
                session.commit()
    return report


# ---------------------------------------------------------------------- the speaker check

CHECK_MIN_SECONDS = 20.0  # a voice that speaks less than this isn't worth asking about
CLIP_SECONDS = 8.0  # how much of a voice the check plays
CLIP_LEAD_IN = 1.5  # skip the start of a turn (often the previous speaker trailing off)


def voices_to_check(session: Session, video: Video) -> list[VideoSpeaker]:
    """The voices still unknown that speak enough to ask about, longest first (never X1
    non-speech labels)."""
    diarization = session.scalar(select(Diarization).where(Diarization.video_id == video.id))
    if diarization is None:
        return []
    noise = non_speech(session, diarization)
    rows = session.scalars(select(VideoSpeaker).where(VideoSpeaker.video_id == video.id)).all()
    return sorted(
        (
            r
            for r in rows
            if r.attribution == "unknown"
            and r.label not in noise
            and r.speaking_seconds >= CHECK_MIN_SECONDS
        ),
        key=lambda r: -r.speaking_seconds,
    )


def voice_clip(turns: Sequence[Turn], label: str) -> tuple[float, float] | None:
    """A few seconds where only this voice speaks, from its longest turn: (start, end)."""
    own = [t for t in turns if t.label == label]
    if not own:
        return None
    best = max(own, key=lambda t: t.end - t.start)
    length = best.end - best.start
    if length <= CLIP_SECONDS + CLIP_LEAD_IN:
        return round(best.start, 1), round(best.end, 1)
    start = best.start + CLIP_LEAD_IN
    return round(start, 1), round(start + CLIP_SECONDS, 1)


def suggest_voices(
    session: Session,
    video: Video,
    model: Callable[[str, str], dict],
    unlinked: dict[str, str] | None = None,
    merge_gap: float = MERGE_GAP_SECONDS,
) -> dict[str, "Suggestion"]:
    """Store who each voice to check probably is (`suggested_name`, `suggestion_reason`) and the
    people the metadata names (`videos.people_mentioned`). A name the naming step proposed but
    couldn't tie to the voice (`unlinked`) is kept as the suggestion; the others get one extra
    LLM guess. A strong suggestion (a saved voice profile matches, or a confident guess whose name
    is in the title / description / chapters) is also applied as `probable`, and the video
    re-tagged; the admin confirms or rejects it in the review. Only confirmation makes a name
    `verified`."""
    unlinked = unlinked or {}
    diarization = session.scalar(select(Diarization).where(Diarization.video_id == video.id))
    rows = voices_to_check(session, video)
    if diarization is None or not rows:
        return {}  # nobody to ask about: no LLM call
    # N1 first: a voice that clearly matches a saved profile is suggested by that, not guessed
    profiles = {
        p.name: np.asarray(p.voice_embedding, dtype=float)
        for p in session.scalars(select(Person).where(Person.voice_embedding.is_not(None)))
        if not is_role(p.name)
    }
    voiced: dict[str, tuple[str, str]] = {}
    similarity: dict[str, float] = {}
    for r in rows:
        match = voice_match(r.embedding, profiles)
        if match is not None:
            similarity[r.label] = match[1]
            voiced[r.label] = (
                match[0],
                f"Its voice matches {match[0]}'s saved voice profile (similarity {match[1]:.2f}).",
            )
    taken = sorted(set(display_names(session, video.id).values()) | {n for n, _ in voiced.values()})
    noise = non_speech(session, diarization)
    ev = label_evidence(
        _clean_transcript(session, video),
        video_turns(diarization, merge_gap, drop=noise),
        names=display_names(session, video.id),
        chapters=video.chapters or [],
    )
    labels = [
        LabelInfo(
            r.label,
            r.speaking_seconds,
            r.embedding,
            ev.excerpts.get(r.label, []),
            ev.addressed.get(r.label, []),
        )
        for r in rows
        if r.label not in voiced
    ]
    chapters = [c.get("title", "") for c in (video.chapters or [])]
    people, guesses = suggest_names(
        labels, video.title or "", video.description or "", chapters, model, ev.opening, taken
    )
    out: dict[str, Suggestion] = {}
    for r in rows:
        if r.label in voiced:
            name, reason = voiced[r.label]
            out[r.label] = Suggestion(name, reason, similarity[r.label], "voice", strong=True)
        elif r.label in unlinked:
            out[r.label] = Suggestion(
                unlinked[r.label],
                "Named in the video's details, but nothing said in it ties the name to this voice.",
                0.0,
                "llm",
                strong=False,
            )
        elif r.label in guesses:
            g = guesses[r.label]
            strong = g.in_metadata and g.confidence >= get_settings().auto_probable_confidence
            out[r.label] = Suggestion(g.name, g.reason, g.confidence, "llm", strong=strong)
        s = out.get(r.label)
        r.suggested_name = s.name if s else None
        r.suggestion_reason = s.reason if s else None
        r.suggestion_confidence = s.confidence if s else None
    video.people_mentioned = people
    session.flush()
    promoted = _apply_strong(session, rows, out)
    if promoted:
        session.commit()
        retag_video(session, video, merge_gap)
    return out


@dataclass(frozen=True, slots=True)
class Suggestion:
    """Who a voice probably is, why, how sure (0-1), by what (voice / llm), and whether it is
    strong enough to be applied as `probable` (auto_probable_confidence)."""

    name: str
    reason: str
    confidence: float
    method: str
    strong: bool


def _apply_strong(
    session: Session, rows: Sequence[VideoSpeaker], out: dict[str, Suggestion]
) -> list[str]:
    """Write the strong suggestions as `probable` names (method voice / llm, their confidence).
    Probable names never feed voice profiles, so a wrong one can't spread; the admin confirms
    (verified) or rejects (back to unknown) them in the review."""
    promoted = []
    for r in rows:
        s = out.get(r.label)
        if s is None or not s.strong or r.attribution != "unknown":
            continue
        person = session.scalar(select(Person).where(Person.name == s.name))
        if person is None:
            person = Person(name=s.name)
            session.add(person)
            session.flush()
        r.person_id, r.attribution, r.method, r.confidence = (
            person.id,
            "probable",
            s.method,
            round(s.confidence, 3),
        )
        promoted.append(r.label)
    session.flush()
    return promoted


def unname_voice(
    session: Session, youtube_video_id: str, label: str, merge_gap: float = MERGE_GAP_SECONDS
) -> VideoSpeaker:
    """The admin says a name on this voice is wrong: back to `unknown` (the suggestion stays, so
    the check can offer it, minus its being applied). A verified person's voice profile is
    rebuilt without this voice. Re-tags the video."""
    video = session.scalar(select(Video).where(Video.youtube_video_id == youtube_video_id))
    if video is None:
        raise NamingError(f"video {youtube_video_id!r} is not in the database")
    row = session.scalar(
        select(VideoSpeaker).where(VideoSpeaker.video_id == video.id, VideoSpeaker.label == label)
    )
    if row is None:
        raise NamingError(f"no such label in {youtube_video_id}: {label}")
    person, was_verified = row.person, row.attribution == "verified"
    if person is not None and row.suggested_name == person.name:
        row.suggestion_confidence = None  # rejected: keep it as a choice, not as a strong guess
    row.person_id, row.attribution, row.method, row.confidence = None, "unknown", None, None
    session.flush()
    if person is not None and was_verified:
        session.expire_all()
        update_voice_profile(session, person)
    session.commit()
    retag_video(session, video, merge_gap)
    return row


def spread_voice_profiles(
    session: Session, names: Sequence[str], skip_video: int | None = None
) -> list[str]:
    """Verify once, named everywhere: after these people's voice profiles changed, name the
    unknown voices in other videos that clearly match them (N1, `probable`, method voice).
    Only videos with a matching voice are touched. Returns their YouTube ids."""
    profiles = {
        p.name: np.asarray(p.voice_embedding, dtype=float)
        for p in session.scalars(select(Person).where(Person.voice_embedding.is_not(None)))
        if not is_role(p.name)
    }
    wanted = {n for n in names if n in profiles}
    if not wanted:
        return []
    candidates = session.scalars(
        select(VideoSpeaker).where(
            VideoSpeaker.attribution == "unknown", VideoSpeaker.embedding.is_not(None)
        )
    ).all()
    videos = sorted(
        {
            r.video_id
            for r in candidates
            if r.video_id != skip_video
            and (m := voice_match(r.embedding, profiles)) is not None
            and m[0] in wanted
        }
    )
    if not videos:
        return []
    auto_name_videos(session, video_ids=videos, model=None, apply=True)
    return [session.get(Video, v).youtube_video_id for v in videos]


def retag_video(session: Session, video: Video, merge_gap: float = MERGE_GAP_SECONDS) -> None:
    """After names change: chunk speakers, exchanges, turns_v2 chunks and roles again."""
    assign_chunk_speakers(session, video_ids=[video.id], merge_gap=merge_gap)
    build_exchanges(session, video_ids=[video.id], merge_gap=merge_gap)
    refresh_turns_chunks(session, video.id)
    assign_video_roles(session, video_ids=[video.id], merge_gap=merge_gap)
