"""`raven` command line. Phase 1 adds `ingest`, Phase 2 adds `ask`."""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session, sessionmaker

from raven import __version__
from raven.citations import format_timestamp, youtube_timestamp_url
from raven.config import get_settings
from raven.db import get_engine
from raven.ingest.chunking.registry import CHUNKER_NAMES, make_chunker
from raven.ingest.pipeline import (
    add_channel,
    assign_chapters,
    chunk_videos,
    discover_videos,
    fetch_transcripts,
    fetch_youtube_chapters,
)
from raven.models import (
    Channel,
    Diarization,
    ExchangeRow,
    Person,
    Transcript,
    TranscriptChunk,
    Video,
    VideoSpeaker,
)
from raven.speakers.diarize import PyannoteDiarizer
from raven.speakers.pipeline import (
    NamingError,
    assign_chunk_speakers,
    build_exchanges,
    diarize_videos,
    fetch_audio,
    name_from_reference,
    profile_consistency,
    rebuild_voice_profiles,
    refresh_turns_chunks,
)
from raven.speakers.reference import ReferenceFileError, load_reference
from raven.speakers.turns import MERGE_GAP_SECONDS
from raven.youtube.audio import YtDlpAudioSource
from raven.youtube.chapters import YtDlpChapterSource
from raven.youtube.data_api import ChannelNotFound, YouTubeApiError, YouTubeDataClient
from raven.youtube.transcripts import YouTubeTranscriptApiSource

app = typer.Typer(help="Raven: grounded RAG over finance YouTube channels", no_args_is_help=True)
channels_app = typer.Typer(help="Manage the channels you follow", no_args_is_help=True)
ingest_app = typer.Typer(help="Phase 1: discover, fetch, chunk", no_args_is_help=True)
chunks_app = typer.Typer(help="Inspect chunks", no_args_is_help=True)
app.add_typer(channels_app, name="channels")
app.add_typer(ingest_app, name="ingest")
bench_app = typer.Typer(help="Benchmarks", no_args_is_help=True)
speakers_app = typer.Typer(help="Phase 2: audio, diarization, speakers", no_args_is_help=True)
app.add_typer(speakers_app, name="speakers")
app.add_typer(chunks_app, name="chunks")
app.add_typer(bench_app, name="bench")
traces_app = typer.Typer(help="Traces: one row per answered question", no_args_is_help=True)
app.add_typer(traces_app, name="traces")
jobs_app = typer.Typer(help="Videos queued for the home worker (L5)", no_args_is_help=True)
app.add_typer(jobs_app, name="jobs")
brief_app = typer.Typer(
    help="Episode briefs: a cited summary + suggested questions per video", no_args_is_help=True
)
app.add_typer(brief_app, name="brief")


@contextmanager
def open_session() -> Iterator[Session]:
    factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    with factory() as session:
        yield session


def youtube_client() -> YouTubeDataClient:
    key = get_settings().youtube_api_key
    if not key:
        typer.echo(
            "YOUTUBE_API_KEY is not set. Create an API key in Google Cloud Console "
            "(enable 'YouTube Data API v3') and put it in .env. See docs/guides/phase-1.md.",
            err=True,
        )
        raise typer.Exit(1)
    return YouTubeDataClient(key)


def check_chunker(name: str) -> str:
    if name not in CHUNKER_NAMES:
        typer.echo(f"unknown chunker {name!r}; choose from: {', '.join(CHUNKER_NAMES)}", err=True)
        raise typer.Exit(1)
    return name


@app.command()
def version() -> None:
    """Print the Raven version."""
    typer.echo(__version__)


@app.command()
def doctor() -> None:
    """Check the database is reachable, migrated, and has pgvector."""
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
        has_vector = conn.execute(
            text("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
        ).scalar_one()
        revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
    typer.echo("database: reachable")
    typer.echo(f"pgvector: {'installed' if has_vector else 'MISSING (run make migrate)'}")
    typer.echo(f"migration: {revision or 'none (run make migrate)'}")


@channels_app.command("add")
def channels_add(
    handles: Annotated[list[str], typer.Argument(help="@handle or UC... id")],
) -> None:
    """Add (or refresh) channels by handle or channel id."""
    client = youtube_client()
    with open_session() as session:
        for handle in handles:
            try:
                channel = add_channel(session, client, handle)
            except (ChannelNotFound, YouTubeApiError) as exc:
                typer.echo(f"{handle}: {exc}", err=True)
                continue
            typer.echo(f"{channel.name} ({channel.youtube_channel_id})")


@channels_app.command("list")
def channels_list() -> None:
    """List channels with their video counts."""
    with open_session() as session:
        counts = dict(
            session.execute(select(Video.channel_id, func.count()).group_by(Video.channel_id)).all()
        )
        for ch in session.scalars(select(Channel).order_by(Channel.id)):
            flag = "on " if ch.enabled else "off"
            typer.echo(
                f"[{flag}] {ch.name}  {ch.youtube_channel_id}  videos={counts.get(ch.id, 0)}"
            )


@channels_app.command("disable")
def channels_disable(handle: str) -> None:
    """Stop discovering/fetching a channel (data is kept). Match by name or channel id."""
    with open_session() as session:
        channel = _find_channel(session, handle)
        if channel is None:
            typer.echo(f"no channel matching {handle!r}", err=True)
            raise typer.Exit(1)
        channel.enabled = False
        session.commit()
        typer.echo(f"disabled {channel.name}")


def _find_channel(session: Session, key: str) -> Channel | None:
    needle = key.lstrip("@").lower()
    for ch in session.scalars(select(Channel)):
        if needle in (ch.youtube_channel_id.lower(), ch.name.lower().replace(" ", "")):
            return ch
        if needle == ch.name.lower():
            return ch
    return None


@ingest_app.command("discover")
def ingest_discover(
    max_videos: int = typer.Option(50, help="Newest LONG videos to cover per channel"),
    channel: str | None = typer.Option(None, help="Only this channel (name or id)"),
) -> None:
    """Find new videos on enabled channels (Shorts are skipped)."""
    client = youtube_client()
    with open_session() as session:
        if channel:
            found = _find_channel(session, channel)
            channels = [found] if found else []
        else:
            channels = list(session.scalars(select(Channel).where(Channel.enabled)))
        if not channels:
            typer.echo("no matching enabled channels (use `raven channels add`)", err=True)
            raise typer.Exit(1)
        for ch in channels:
            try:
                r = discover_videos(session, client, ch, max_videos=max_videos)
            except YouTubeApiError as exc:
                typer.echo(f"{ch.name}: {exc}", err=True)
                raise typer.Exit(1) from exc
            typer.echo(
                f"{ch.name}: new={r.new} existing={r.existing} "
                f"skipped_short={r.skipped_short} scanned={r.scanned}"
            )


@ingest_app.command("transcripts")
def ingest_transcripts(
    limit: int | None = typer.Option(None, help="Max videos to try this run"),
    retry_failed: bool = typer.Option(False, help="Also retry videos marked 'failed'"),
    chapters: Annotated[
        bool,
        typer.Option(
            "--chapters/--no-chapters",
            help="Also fetch YouTube's chapters for videos whose description has none",
        ),
    ] = True,
) -> None:
    """Fetch captions for pending videos (run from a home connection)."""
    logging.basicConfig(level=logging.WARNING)
    with open_session() as session:
        r = fetch_transcripts(
            session,
            YouTubeTranscriptApiSource(),
            limit=limit,
            retry_failed=retry_failed,
            chapter_source=YtDlpChapterSource() if chapters else None,
        )
    typer.echo(f"fetched={r.fetched} unavailable={r.unavailable} failed={r.failed}")
    if r.blocked:
        typer.echo(
            "\nYouTube is blocking requests from this IP address, so the run was stopped. "
            "Remaining videos are still 'pending'. Retry later, or run this from a home "
            "connection (cloud and VPN IPs are usually blocked).",
            err=True,
        )
        raise typer.Exit(2)


@ingest_app.command("chunk")
def ingest_chunk(
    chunker: str = typer.Option(
        "auto",
        help=f"auto (turns_v2 where diarized, else pause_v1) or one of: {', '.join(CHUNKER_NAMES)}",
    ),
    rechunk: bool = typer.Option(False, help="Replace existing chunks from this chunker"),
    turns_questions: str = typer.Option(
        "stored",
        help="turns chunkers' questions: stored exchanges (T3', default) or host (T3; experiments)",
    ),
) -> None:
    """Clean transcripts and split them into chunks with the chosen strategy."""
    if turns_questions not in ("stored", "host"):
        raise typer.BadParameter("--turns-questions must be stored or host")
    if chunker == "auto":
        from raven.ingest.chunking.preferred import DIARIZED_CHUNKER, FALLBACK_CHUNKER

        with open_session() as session:
            diarized = set(session.scalars(select(Diarization.video_id)))
            videos = list(session.scalars(select(Transcript.video_id).distinct()))
            parts = []
            for name, ids in (
                (DIARIZED_CHUNKER, [v for v in videos if v in diarized]),
                (FALLBACK_CHUNKER, [v for v in videos if v not in diarized]),
            ):
                r = chunk_videos(
                    session,
                    make_chunker(name),
                    rechunk=rechunk,
                    video_ids=ids,
                    turns_questions=turns_questions,
                )
                parts.append(f"{name}: {len(ids)} videos, {r.chunks} new chunks")
        typer.echo("chunked " + "; ".join(parts))
        return
    check_chunker(chunker)
    with open_session() as session:
        embed = None
        if chunker.startswith("semantic"):
            from raven.embeddings import CachedEmbedder, OpenAIEmbedder, PostgresEmbeddingStore

            # Cached: re-chunking or tuning only pays OpenAI for texts never embedded before.
            embed = CachedEmbedder(OpenAIEmbedder(), PostgresEmbeddingStore(session))
        r = chunk_videos(
            session,
            make_chunker(chunker, embed=embed),
            rechunk=rechunk,
            turns_questions=turns_questions,
        )
    typer.echo(f"chunked {r.videos} videos into {r.chunks} chunks ({chunker})")
    if embed is not None:
        typer.echo(f"embeddings: {embed.hits} from cache, {embed.misses} new (paid)")


@ingest_app.command("chapters")
def ingest_chapters(
    video: Annotated[
        list[str] | None, typer.Option(help="YouTube video id (repeatable; default: all videos)")
    ] = None,
    show: Annotated[bool, typer.Option(help="Also print each video's chapters")] = False,
    fetch_missing: Annotated[
        bool,
        typer.Option(help="Ask YouTube (yt-dlp) for chapters of videos whose description has none"),
    ] = False,
    delay: Annotated[float, typer.Option(help="Seconds between YouTube requests")] = 2.0,
) -> None:
    """Set chapters (description first, then YouTube's) and tag every chunk with its topics."""
    logging.basicConfig(level=logging.WARNING)
    blocked = False
    with open_session() as session:
        query = select(Video).order_by(Video.id)
        if video:
            query = query.where(Video.youtube_video_id.in_(video))
        ids = [v.id for v in session.scalars(query)]
        if fetch_missing:
            y = fetch_youtube_chapters(
                session, YtDlpChapterSource(), delay_seconds=delay, video_ids=ids
            )
            blocked = y.blocked
            typer.echo(
                f"youtube: checked={y.checked} found={y.found} none={y.none} failed={y.failed}"
            )
        r = assign_chapters(session, video_ids=ids)
        counts = dict(
            session.execute(
                select(Video.chapters_source, func.count())
                .where(Video.id.in_(ids), Video.chapters_source.is_not(None))
                .group_by(Video.chapters_source)
            ).all()
        )
        if show:
            for v in session.scalars(select(Video).where(Video.id.in_(ids)).order_by(Video.id)):
                source = f"  [{v.chapters_source}]" if v.chapters_source else ""
                typer.echo(f"{v.title}{source}")
                for ch in v.chapters or []:
                    typer.echo(f"  {format_timestamp(ch['start'])}  {ch['title']}")
                if not v.chapters:
                    typer.echo("  (no chapters)")
    typer.echo(
        f"videos={r.videos} with_chapters={r.with_chapters} chunks_tagged={r.chunks_tagged} "
        f"(description={counts.get('description', 0)} youtube={counts.get('youtube', 0)})"
    )
    if blocked:
        typer.echo(
            "\nYouTube is blocking requests from this IP address, so the run was stopped. "
            "Videos not asked yet stay as they are. Retry later, or run this from a home "
            "connection (cloud and VPN IPs are usually blocked).",
            err=True,
        )
        raise typer.Exit(2)


@ingest_app.command("stats")
def ingest_stats() -> None:
    """Per channel: videos, transcript statuses, chunks per chunker, average chunk size."""
    with open_session() as session:
        for ch in session.scalars(select(Channel).order_by(Channel.id)):
            statuses = dict(
                session.execute(
                    select(Video.transcript_status, func.count())
                    .where(Video.channel_id == ch.id)
                    .group_by(Video.transcript_status)
                ).all()
            )
            typer.echo(f"{ch.name}: videos={sum(statuses.values())} {statuses}")
            rows = session.execute(
                select(
                    TranscriptChunk.chunker,
                    func.count(),
                    func.avg(TranscriptChunk.token_count),
                    func.avg(TranscriptChunk.end_seconds - TranscriptChunk.start_seconds),
                )
                .join(Video, Video.id == TranscriptChunk.video_id)
                .where(Video.channel_id == ch.id)
                .group_by(TranscriptChunk.chunker)
                .order_by(TranscriptChunk.chunker)
            ).all()
            for name, n, avg_tok, avg_dur in rows:
                tokens, seconds = avg_tok or 0, avg_dur or 0
                typer.echo(
                    f"    {name}: chunks={n} avg_tokens={tokens:.0f} avg_seconds={seconds:.0f}"
                )


@ingest_app.command("export-transcripts")
def ingest_export(out_dir: Path) -> None:
    """Write one JSON per video (same shape as tests/fixtures/transcripts) to study offline."""
    out_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    with open_session() as session:
        rows = session.execute(
            select(Video, Transcript, Channel.name)
            .join(Transcript, Transcript.video_id == Video.id)
            .join(Channel, Channel.id == Video.channel_id)
        ).all()
        for video, t, channel_name in rows:
            video_id = video.youtube_video_id
            payload = {
                "video_id": video_id,
                "language": t.language,
                "is_generated": t.is_generated,
                "segments": t.segments,
                "title": video.title,
                "channel": channel_name,
                "published_at": video.published_at.isoformat(),
                "duration_seconds": video.duration_seconds,
                "description": video.description,
                "chapters": video.chapters,
            }
            (out_dir / f"{video_id}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            count += 1
    typer.echo(f"wrote {count} files to {out_dir}")


@chunks_app.command("show")
def chunks_show(
    video_id: str = typer.Argument(..., help="YouTube video id"),
    chunker: str = typer.Option(..., help=f"One of: {', '.join(CHUNKER_NAMES)}"),
    limit: int = typer.Option(20, help="How many chunks to print"),
) -> None:
    """Print a video's chunks with timestamps and links, to eyeball chunk quality."""
    with open_session() as session:
        rows = session.scalars(
            select(TranscriptChunk)
            .join(Video, Video.id == TranscriptChunk.video_id)
            .where(Video.youtube_video_id == video_id, TranscriptChunk.chunker == chunker)
            .order_by(TranscriptChunk.chunk_index)
            .limit(limit)
        ).all()
    if not rows:
        typer.echo("no chunks found (run `raven ingest chunk`?)", err=True)
        raise typer.Exit(1)
    for c in rows:
        span = f"{format_timestamp(c.start_seconds)}\u2013{format_timestamp(c.end_seconds)}"
        typer.echo(f"[#{c.chunk_index}  {span}  {c.token_count} tok]  {c.text}")
        typer.echo(f"    {youtube_timestamp_url(video_id, c.start_seconds)}\n")


def _video_db_ids(session: Session, youtube_ids: list[str] | None) -> list[int]:
    query = select(Video.id).order_by(Video.id)
    if youtube_ids:
        query = query.where(Video.youtube_video_id.in_(youtube_ids))
    return list(session.scalars(query))


@speakers_app.command("fetch-audio")
def speakers_fetch_audio(
    video: Annotated[
        list[str] | None, typer.Option(help="YouTube video id (repeatable; default: all videos)")
    ] = None,
    limit: Annotated[int | None, typer.Option(help="Max videos to try this run")] = None,
    delay: Annotated[float, typer.Option(help="Seconds between YouTube requests")] = 2.0,
) -> None:
    """Download audio (48 kbps 16 kHz mono MP3) of videos with a transcript and no diarization."""
    logging.basicConfig(level=logging.WARNING)
    with open_session() as session:
        r = fetch_audio(
            session,
            YtDlpAudioSource(),
            Path(get_settings().audio_dir),
            video_ids=_video_db_ids(session, video),
            limit=limit,
            delay_seconds=delay,
        )
    typer.echo(f"downloaded={r.downloaded} existing={r.existing} failed={r.failed}")
    if r.blocked:
        typer.echo(
            "\nYouTube is blocking requests from this IP address, so the run was stopped. "
            "Retry later, or run this from a home connection (cloud and VPN IPs are usually "
            "blocked).",
            err=True,
        )
        raise typer.Exit(2)


@speakers_app.command("diarize")
def speakers_diarize(
    video: Annotated[
        list[str] | None, typer.Option(help="YouTube video id (repeatable; default: all videos)")
    ] = None,
    redo: Annotated[
        bool, typer.Option(help="Diarize again videos that already have turns")
    ] = False,
    delete_audio: Annotated[
        bool,
        typer.Option(help="Remove each audio file once its diarization is stored (saves disk)"),
    ] = False,
) -> None:
    """Find who speaks when (pyannote, runs locally), then put speakers on the chunks."""
    settings = get_settings()
    try:
        import pyannote.audio  # noqa: F401
        import soundfile  # noqa: F401
    except ImportError as exc:
        typer.echo(
            "pyannote.audio is not installed. Run: uv sync --extra diarize\n"
            "Then, once: create a read token at huggingface.co/settings/tokens, accept the model "
            "terms at huggingface.co/pyannote/speaker-diarization-community-1, and put the "
            "token in .env as HF_TOKEN. See docs/guides/phase-2.md.",
            err=True,
        )
        raise typer.Exit(1) from exc
    with open_session() as session:
        ids = _video_db_ids(session, video)
        r = diarize_videos(
            session,
            PyannoteDiarizer(token=settings.hf_token or None),
            Path(settings.audio_dir),
            video_ids=ids,
            redo=redo,
            delete_audio=delete_audio,
        )
        s = assign_chunk_speakers(session, video_ids=ids)
    typer.echo(f"diarized={r.videos} speakers={r.speakers} missing_audio={r.missing_audio}")
    if delete_audio:
        typer.echo(f"audio_deleted={r.audio_deleted}")
    typer.echo(f"chunks_tagged={s.chunks_tagged} (videos={s.videos})")
    if r.missing_audio:
        typer.echo("some videos have no audio yet: run `raven speakers fetch-audio`", err=True)


@speakers_app.command("show")
def speakers_show(
    video: Annotated[
        list[str] | None, typer.Option(help="YouTube video id (repeatable; default: all videos)")
    ] = None,
) -> None:
    """Per video: the speaker labels, speaking time and who they are (if known). A label marked
    `non-speech` averages under 0.5 s a turn (crosstalk, music): its words are credited to
    nobody (X1)."""
    from raven.speakers.pipeline import non_speech

    with open_session() as session:
        ids = _video_db_ids(session, video)
        for v in session.scalars(select(Video).where(Video.id.in_(ids)).order_by(Video.id)):
            d = session.scalar(select(Diarization).where(Diarization.video_id == v.id))
            noise = non_speech(session, d) if d is not None else set()
            rows = session.scalars(
                select(VideoSpeaker)
                .where(VideoSpeaker.video_id == v.id)
                .order_by(VideoSpeaker.speaking_seconds.desc(), VideoSpeaker.label)
            ).all()
            if not rows and video is None:
                continue
            typer.echo(v.title)
            for row in rows:
                who = row.attribution
                if row.person is not None and row.attribution != "unknown":
                    who = f"{row.person.name}  {row.attribution}  {row.method or '-'}"
                if row.label in noise:
                    who = f"non-speech ({who})"
                if row.role and row.role != "unknown":
                    who += f"  [{row.role}, {row.role_signal}]"
                typer.echo(
                    f"  {row.label}  {format_timestamp(row.speaking_seconds)} speaking  {who}"
                )
            if not rows:
                typer.echo("  (not diarized)")


@speakers_app.command("exchanges")
def speakers_exchanges(
    video: Annotated[
        list[str] | None, typer.Option(help="YouTube video id (repeatable; default: all videos)")
    ] = None,
    show: Annotated[bool, typer.Option(help="Print each video's exchanges")] = False,
    labeler: Annotated[
        str | None,
        typer.Option(help="host (2e), rules or llm (2f; OpenAI, cached in llm_cache)"),
    ] = None,
) -> None:
    """Rebuild who asked what and who answered, from the diarized videos' turns and names."""
    from raven.llm import DBCachedJSON, OpenAIJSON, cost_usd

    labeler = labeler or get_settings().question_labeler
    if labeler not in ("host", "rules", "llm"):
        raise typer.BadParameter("labeler must be host, rules or llm")
    with open_session() as session:
        ids = _video_db_ids(session, video)
        model = None
        if labeler == "llm":
            if not get_settings().openai_api_key:
                raise typer.BadParameter("OPENAI_API_KEY is not set")
            model = DBCachedJSON(OpenAIJSON(), session)
        r = build_exchanges(session, video_ids=ids, labeler=labeler, model=model)
        typer.echo(f"videos={r.videos} exchanges={r.exchanges} labeler={labeler}")
        # the turns chunker binds each stored question to its answer (T3'), so its chunks follow
        diarized = ids or list(session.scalars(select(Diarization.video_id)))
        rechunked = sum(refresh_turns_chunks(session, vid) for vid in diarized)
        session.commit()
        # and every chunker's speaker tags follow the same turns (X1 can drop a label)
        tagged = assign_chunk_speakers(session, video_ids=diarized)
        typer.echo(f"turns_v2 chunks rebuilt: {rechunked}; chunks tagged: {tagged.chunks_tagged}")
        from raven.speakers.pipeline import assign_video_roles

        assign_video_roles(session, video_ids=diarized)
        if model is not None:
            cost = cost_usd(model.model, model.usage)
            typer.echo(
                f"model {model.model}: {model.misses} calls, {model.hits} from cache"
                + (f", about ${cost:.3f}" if cost is not None else "")
            )
        if not show:
            return
        diarized = select(Diarization.video_id)
        query = select(Video).where(Video.id.in_(ids), Video.id.in_(diarized)).order_by(Video.id)
        for v in session.scalars(query):
            typer.echo(v.title)
            rows = session.scalars(
                select(ExchangeRow)
                .where(ExchangeRow.video_id == v.id)
                .order_by(ExchangeRow.start_seconds)
            ).all()
            for e in rows:
                span = f"{format_timestamp(e.start_seconds)}-{format_timestamp(e.end_seconds)}"
                asked = f"{format_timestamp(e.question_start)}-{format_timestamp(e.question_end)}"
                typer.echo(
                    f"  {span}  Q {asked}  {e.asker} -> {', '.join(e.answerers)}  [{e.kind}]"
                )
            if not rows:
                typer.echo("  (no exchanges)")


@speakers_app.command("export-turns")
def speakers_export_turns(
    out: Annotated[Path, typer.Argument(help="Folder to write <video_id>.turns.json into")] = Path(
        "data/turns"
    ),
) -> None:
    """Write each diarized video's pyannote turns, names and chapters, plus the LLM answer cache,
    as JSON, so end-to-end speaker work can be analysed away from the database."""
    from raven.models import LLMCache
    from raven.speakers.pipeline import display_names, named_turns, non_speech

    out.mkdir(parents=True, exist_ok=True)
    n = 0
    with open_session() as session:
        diarized = select(Diarization)
        for d in session.scalars(diarized):
            video = session.get(Video, d.video_id)
            named = named_turns(session, video) or []
            payload = {
                "video_id": video.youtube_video_id,
                "title": video.title,
                "model": d.model,
                "turns_raw": d.turns,
                "names": display_names(session, video.id),
                "turns_named": [t.to_dict() for t in named],  # without non-speech labels
                "non_speech": sorted(non_speech(session, d)),
                "chapters": video.chapters,
                # per pyannote label: who it is (if named), how sure, and its voice embedding
                "speakers": [
                    {
                        "label": vs.label,
                        "name": vs.person.name if vs.person else None,
                        "attribution": vs.attribution,
                        "method": vs.method,
                        "confidence": vs.confidence,
                        "speaking_seconds": vs.speaking_seconds,
                        "embedding": (
                            [float(x) for x in vs.embedding] if vs.embedding is not None else None
                        ),
                    }
                    for vs in session.scalars(
                        select(VideoSpeaker)
                        .where(VideoSpeaker.video_id == video.id)
                        .order_by(VideoSpeaker.label)
                    )
                ],
            }
            path = out / f"{video.youtube_video_id}.turns.json"
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            n += 1
        cache = out / "llm_cache.jsonl"
        with cache.open("w", encoding="utf-8") as f:
            for row in session.scalars(select(LLMCache)):
                f.write(
                    json.dumps(
                        {"model": row.model, "prompt_hash": row.prompt_hash, "answer": row.answer}
                    )
                    + "\n"
                )
    typer.echo(f"wrote {n} videos to {out} (+ llm_cache.jsonl)")


@speakers_app.command("auto-name")
def speakers_auto_name(
    video: Annotated[
        list[str] | None, typer.Option(help="YouTube video id(s); default: all")
    ] = None,
    apply: Annotated[bool, typer.Option(help="Write the names (default: just show them)")] = False,
    llm: Annotated[
        bool, typer.Option(help="Ask the LLM for voices the profiles can't name")
    ] = True,
) -> None:
    """Name the unknown voices of diarized videos: voice profiles first, then the video's own
    title / description / chapters via the LLM. Writes `probable` names only with --apply."""
    from raven.llm import DBCachedJSON, OpenAIJSON, cost_usd
    from raven.speakers.pipeline import auto_name_videos

    with open_session() as session:
        ids = _video_db_ids(session, video)
        model = None
        if llm:
            if not get_settings().openai_api_key:
                raise typer.BadParameter("OPENAI_API_KEY is not set (or pass --no-llm)")
            model = DBCachedJSON(OpenAIJSON(), session)
        r = auto_name_videos(session, video_ids=ids, model=model, apply=apply)
        for n in r.named:
            check = "" if n.linked else "  TO CHECK: no line ties it to this voice; not written"
            typer.echo(
                f"  {n.video_id}  {n.label} -> {n.name}  ({n.method}, {n.confidence:.2f}){check}"
            )
        written = [n for n in r.named if n.linked]
        verb = "named" if apply else "would name (dry run; --apply to write)"
        typer.echo(
            f"videos={r.videos} {verb} {len(written)} voices, "
            f"{len(r.named) - len(written)} to check by hand"
        )
        if model is not None:
            session.commit()  # keep the paid answers in llm_cache even on a dry run
            cost = cost_usd(model.model, model.usage)
            typer.echo(
                f"model {model.model}: {model.misses} calls, {model.hits} from cache"
                + (f", about ${cost:.3f}" if cost is not None else "")
            )


def _channel(session, ref: str) -> Channel:
    channel = session.scalar(select(Channel).where(Channel.youtube_channel_id == ref))
    channel = channel or session.scalar(select(Channel).where(Channel.name == ref))
    if channel is None:
        typer.echo(f"no channel with id or name {ref!r}", err=True)
        raise typer.Exit(1)
    return channel


@speakers_app.command("hosts")
def speakers_hosts(
    channel: Annotated[str | None, typer.Option(help="YouTube channel id or exact name")] = None,
    add: Annotated[str | None, typer.Option(help="Person to list as this channel's host")] = None,
    co_host: Annotated[bool, typer.Option(help="With --add: list them as a co-host")] = False,
    remove: Annotated[str | None, typer.Option(help="Person to take off the list")] = None,
) -> None:
    """The 2g host registry: who hosts which channel. Without --add/--remove it lists it. Then
    run `speakers roles` (and `speakers exchanges`, whose host comes from the registry too)."""
    from raven.models import ChannelHost

    with open_session() as session:
        if add or remove:
            if channel is None:
                raise typer.BadParameter("--channel is needed with --add / --remove")
            ch = _channel(session, channel)
            name = (add or remove).strip()
            person = session.scalar(select(Person).where(Person.name == name))
            if remove:
                row = person and session.get(ChannelHost, (ch.id, person.id))
                if row is None:
                    typer.echo(f"{name!r} is not listed for {ch.name}", err=True)
                    raise typer.Exit(1)
                session.delete(row)
            else:
                if person is None:
                    person = Person(name=name)
                    session.add(person)
                    session.flush()
                row = session.get(ChannelHost, (ch.id, person.id)) or ChannelHost(
                    channel_id=ch.id, person_id=person.id
                )
                row.role = "co-host" if co_host else "host"
                session.add(row)
            session.commit()
        query = select(ChannelHost).join(Channel, Channel.id == ChannelHost.channel_id)
        if channel is not None:
            query = query.where(ChannelHost.channel_id == _channel(session, channel).id)
        rows = session.scalars(query.order_by(Channel.name, ChannelHost.role)).all()
        for r in rows:
            typer.echo(f"  {session.get(Channel, r.channel_id).name}: {r.person.name} ({r.role})")
        if not rows:
            typer.echo("  (no hosts listed)")


@speakers_app.command("roles")
def speakers_roles(
    video: Annotated[
        list[str] | None, typer.Option(help="YouTube video id (repeatable; default: all videos)")
    ] = None,
) -> None:
    """2g: decide each voice's role (host / co-host / guest / role_voice / none / unknown) and
    store it with its signal. `speakers show` prints them."""
    from raven.speakers.pipeline import assign_video_roles

    with open_session() as session:
        ids = _video_db_ids(session, video) if video else None
        r = assign_video_roles(session, video_ids=ids)
    counts = ", ".join(f"{k} {v}" for k, v in sorted(r.by_role.items()))
    typer.echo(f"videos={r.videos} voices={r.voices}: {counts or 'none'}")


@speakers_app.command("embed-clips")
def speakers_embed_clips(
    spans: Annotated[Path, typer.Option(help="JSON list of {key, video_id, start, end}")],
    out: Annotated[Path, typer.Option(help="Where to write {key: vector or null}")],
) -> None:
    """Embed short audio clips with the diarization model's own speaker embedding (Mac only).

    For measuring voice evidence on short clips offline; needs no database. Each video's audio
    must be in the audio dir (`speakers fetch-audio`).
    """
    import json

    settings = get_settings()
    try:
        import pyannote.audio  # noqa: F401
        import scipy  # noqa: F401
        import soundfile  # noqa: F401
    except ImportError as exc:
        typer.echo("needs the diarize extra: uv sync --extra diarize", err=True)
        raise typer.Exit(1) from exc
    from raven.speakers.diarize import DEFAULT_MODEL
    from raven.speakers.voicecheck import (
        PyannoteClipEmbedder,
        embed_spans,
        load_mono_16k,
        load_spans,
    )
    from raven.youtube.audio import find_audio

    try:
        todo = load_spans(json.loads(spans.read_text()))
    except (OSError, ValueError) as exc:
        typer.echo(f"bad spans file: {exc}", err=True)
        raise typer.Exit(1) from exc
    audio_dir = Path(settings.audio_dir)
    by_video: dict[str, list] = {}
    for s in todo:
        by_video.setdefault(s.video_id, []).append(s)
    missing = [v for v in by_video if find_audio(audio_dir, v) is None]
    if missing:
        typer.echo(f"no audio for: {', '.join(missing)} (run `speakers fetch-audio`)", err=True)
        raise typer.Exit(1)
    embedder = PyannoteClipEmbedder(DEFAULT_MODEL, token=settings.hf_token or None)
    vectors: dict[str, list[float] | None] = {}
    for vid, group in by_video.items():
        wave = load_mono_16k(find_audio(audio_dir, vid))
        vectors.update(embed_spans(wave, group, embedder))
        typer.echo(f"  {vid}: {len(group)} clips")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(vectors))
    empty = sum(v is None for v in vectors.values())
    typer.echo(f"embedded {len(vectors) - empty} clips, {empty} too short or invalid -> {out}")


@speakers_app.command("set-name")
def speakers_set_name(
    video: Annotated[str, typer.Option(help="YouTube video id")],
    names: Annotated[
        list[str], typer.Argument(help='LABEL=NAME pairs, e.g. SPEAKER_04="Tanmay Bhat"')
    ],
    same_person: Annotated[
        bool,
        typer.Option(help="Allow one name on two labels: pyannote split one person in two"),
    ] = False,
) -> None:
    """Name voices by hand after listening: `verified`, so they feed voice profiles. Rebuilds the
    video's chunk speakers, exchanges and turns_v2 chunks."""
    from raven.speakers.pipeline import NamingError, set_speaker_names

    pairs: dict[str, str] = {}
    for item in names:
        label, sep, name = item.partition("=")
        if not sep or not label.strip() or not name.strip():
            raise typer.BadParameter(f"expected LABEL=NAME, got {item!r}")
        if label.strip() in pairs:
            raise typer.BadParameter(f"{label.strip()} given twice")
        pairs[label.strip()] = name.strip()
    with open_session() as session:
        try:
            named = set_speaker_names(session, video, pairs, same_person=same_person)
        except NamingError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc
    for n in named:
        typer.echo(f"  {video}  {n.label} -> {n.name}  (verified)")
    typer.echo(f"named {len(named)} voices; chunk speakers, exchanges and turns_v2 rebuilt")


@speakers_app.command("eval-naming")
def speakers_eval_naming(
    turns: Annotated[Path, typer.Option(help="Folder written by speakers export-turns")] = Path(
        "data/turns"
    ),
    transcripts: Annotated[
        Path, typer.Option(help="Folder of exported transcripts (ingest export-transcripts)")
    ] = Path("data/raw"),
    llm: Annotated[
        bool, typer.Option(help="Use the LLM for voices the profiles can't name")
    ] = True,
    cache: Annotated[Path, typer.Option(help="LLM answer cache (JSON lines)")] = Path(
        "data/cache/naming.jsonl"
    ),
) -> None:
    """Score automatic naming (2f+) leave-one-episode-out against verified names. No database."""
    from datetime import datetime

    from raven.bench.naming import evaluate_naming, render_markdown
    from raven.llm import FileCachedJSON, OpenAIJSON, cost_usd

    exports = sorted(turns.glob("*.turns.json"))
    if not exports:
        raise typer.BadParameter(f"no *.turns.json in {turns}: run speakers export-turns first")
    model = None
    if llm:
        if not get_settings().openai_api_key:
            raise typer.BadParameter("OPENAI_API_KEY is not set (or pass --no-llm)")
        model = FileCachedJSON(OpenAIJSON(), cache)
    ev = evaluate_naming(exports, transcripts, model)
    cost_line = ""
    if model is not None:
        cost = cost_usd(model.model, model.usage)
        cost_line = f"model {model.model}: {model.misses} calls, {model.hits} from cache" + (
            f", about ${cost:.3f}" if cost is not None else ""
        )
    report = render_markdown(ev, cost_line)
    typer.echo(report)
    out = Path("bench/results") / f"{datetime.now():%Y%m%d-%H%M%S}_naming.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    typer.echo(f"report: {out}")


@speakers_app.command("eval-questions")
def speakers_eval_questions(
    labeler: Annotated[str, typer.Option(help="rules (free) or llm (OpenAI, cached)")] = "rules",
    model: Annotated[str | None, typer.Option(help="LLM model (default: question_model)")] = None,
    references: Annotated[Path, typer.Option(help="Folder of human reference JSON files")] = Path(
        "bench/diarization"
    ),
    transcripts: Annotated[
        Path, typer.Option(help="Folder of exported transcripts (ingest export-transcripts)")
    ] = Path("data/raw"),
    cache: Annotated[Path, typer.Option(help="LLM answer cache (JSON lines)")] = Path(
        "data/cache/question_labels.jsonl"
    ),
) -> None:
    """Score question-turn labelling (step 2f) against the annotated episodes. No database."""
    from datetime import datetime

    from raven.bench.question_turns import evaluate_question_turns, render_markdown
    from raven.llm import FileCachedJSON, OpenAIJSON, cost_usd

    if labeler not in ("rules", "llm"):
        raise typer.BadParameter("labeler must be 'rules' or 'llm'")
    paths = sorted(references.glob("*.json"))
    if not paths:
        raise typer.BadParameter(f"no reference JSON files in {references}")
    llm = None
    if labeler == "llm":
        if not get_settings().openai_api_key:
            raise typer.BadParameter("OPENAI_API_KEY is not set")
        llm = FileCachedJSON(OpenAIJSON(model), cache)
    ev = evaluate_question_turns(paths, transcripts, labeler, llm)
    cost_line = ""
    if llm is not None:
        cost = cost_usd(llm.model, llm.usage)
        cost_line = (
            f"model {llm.model}: {llm.misses} calls, {llm.hits} from cache, "
            f"{llm.usage.input_tokens} in / {llm.usage.output_tokens} out tokens"
            + (f", about ${cost:.3f}" if cost is not None else "")
        )
    report = render_markdown(ev, cost_line)
    typer.echo(report)
    out = Path("bench/results") / f"{datetime.now():%Y%m%d-%H%M%S}_questions_{labeler}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    typer.echo(f"report: {out}")


@speakers_app.command("profiles")
def speakers_profiles() -> None:
    """Check voice profiles: how alike each person's samples are, and who sounds closest."""
    with open_session() as session:
        checks = profile_consistency(session)
    if not checks:
        typer.echo("no people yet (run `raven speakers name`)")
        return

    def number(x: float | None) -> str:
        return "-" if x is None else f"{x:.2f}"

    width = max(len("name"), *(len(c.name) for c in checks))
    typer.echo(f"{'name':<{width}}  samples  mean_cosine  nearest_other (cosine)")
    for c in checks:
        nearest = f"{c.nearest_other} ({number(c.nearest_cosine)})" if c.nearest_other else "-"
        typer.echo(
            f"{c.name:<{width}}  {c.samples:>7}  {number(c.mean_pairwise_cosine):>11}  {nearest}"
        )


@speakers_app.command("rebuild-profiles")
def speakers_rebuild_profiles() -> None:
    """Recompute every person's voice profile from their verified samples (narrators get none)."""
    with open_session() as session:
        n = rebuild_voice_profiles(session)
    typer.echo(f"people_updated={n}")


@speakers_app.command("name")
def speakers_name(
    from_reference: Annotated[
        Path,
        typer.Option(
            "--from-reference", help="Human-annotated episode (JSON, see bench/diarization/)"
        ),
    ],
    merge_gap: Annotated[
        float, typer.Option(help="Join same-speaker turns separated by at most this many seconds")
    ] = MERGE_GAP_SECONDS,
) -> None:
    """Name a video's speakers from a human reference, build voice profiles, tag the chunks."""
    try:
        reference = load_reference(from_reference)
    except ReferenceFileError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    with open_session() as session:
        try:
            r = name_from_reference(session, reference, merge_gap)
        except NamingError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc
    for n in r.named:
        typer.echo(f"{n.label} -> {n.name} (coverage {n.coverage:.2f})")
    if r.unmapped:
        typer.echo(f"unmapped (left unknown): {', '.join(r.unmapped)}")
    typer.echo(f"chunks_tagged={r.chunks_tagged}")


@bench_app.command("diarization")
def bench_diarization(
    reference_dir: Annotated[
        Path, typer.Option(help="Folder of human-annotated episodes (*.json)")
    ] = Path("bench/diarization"),
    merge_gap: Annotated[
        float, typer.Option(help="Join same-speaker turns separated by at most this many seconds")
    ] = MERGE_GAP_SECONDS,
    out: Annotated[Path, typer.Option(help="Where to write the reports")] = Path("bench/results"),
) -> None:
    """Score pyannote's turns (raw and smoothed) against the human references."""
    from raven.bench.diarization import (
        load_references,
        render_text,
        run_diarization_benchmark,
        write_report,
    )

    try:
        references = load_references(reference_dir)
    except ReferenceFileError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    if not references:
        typer.echo(f"no reference files (*.json) in {reference_dir}", err=True)
        raise typer.Exit(1)
    with open_session() as session:
        result = run_diarization_benchmark(session, references, merge_gap)
    md_path, json_path = write_report(result, out)
    typer.echo(render_text(result))
    typer.echo(f"\nreport: {md_path}\njson:   {json_path}")


@bench_app.command("exchanges")
def bench_exchanges(
    reference_dir: Annotated[
        Path, typer.Option(help="Folder of human-annotated episodes with question labels")
    ] = Path("bench/diarization"),
    show: Annotated[
        bool, typer.Option(help="List each wrong / unknown asker and missed question")
    ] = False,
) -> None:
    """Score the stored exchanges (pyannote turns + names) against the gold question turns."""
    from datetime import datetime

    from raven.bench.question_turns import ExchangeScore, score_exchanges

    paths = sorted(reference_dir.glob("*.json"))
    lines = [
        "| episode | gold | exchanges | found P / R | asker right / wrong / unknown | "
        "asker acc | correct recall |",
        "|---|---|---|---|---|---|---|",
    ]

    def row(name: str, s: ExchangeScore) -> str:
        d = s.as_dict()
        return (
            f"| {name} | {s.gold} | {s.exchanges} | {d['precision']:.2f} / {d['recall']:.2f} | "
            f"{s.asker_right} / {s.asker_wrong} / {s.asker_unknown} | {d['asker_accuracy']:.2f} | "
            f"{d['correct_recall']:.2f} |"
        )

    total = ExchangeScore()
    sources: set[str] = set()
    errors: list[str] = []
    with open_session() as session:
        for path in paths:
            data = json.loads(path.read_text(encoding="utf-8"))
            v = session.scalar(select(Video).where(Video.youtube_video_id == data["video_id"]))
            if v is None:
                continue
            rows = session.scalars(select(ExchangeRow).where(ExchangeRow.video_id == v.id)).all()
            sources |= {r.source for r in rows}
            s = score_exchanges(
                [(r.question_start, r.question_end, r.asker) for r in rows], data["turns"]
            )
            total.add(s)
            lines.append(row(data["video_id"], s))
            if show and s.errors:
                errors.append(f"\n## {data['video_id']}\n")
                for outcome, gs, ge, gold_asker, asker in s.errors:
                    ex = session.scalars(
                        select(ExchangeRow).where(
                            ExchangeRow.video_id == v.id,
                            ExchangeRow.question_end >= gs - 3,
                            ExchangeRow.question_start <= ge + 3,
                        )
                    ).all()
                    near = "; ".join(
                        f"{format_timestamp(e.question_start)}-{format_timestamp(e.question_end)}"
                        f" {e.asker} -> {', '.join(e.answerers)}"
                        for e in ex
                    )
                    errors.append(
                        f"- {outcome}: gold {format_timestamp(gs)}-{format_timestamp(ge)} "
                        f"{gold_asker}"
                        + (f", exchange asker {asker}" if asker else "")
                        + (f" | nearby: {near}" if near else "")
                    )
    lines.append(row("**all**", total))
    report = f"# Exchanges vs gold questions (labeler: {', '.join(sorted(sources)) or '-'})\n\n"
    report += "\n".join(lines) + "\n" + "\n".join(errors) + ("\n" if errors else "")
    typer.echo(report)
    out = Path("bench/results") / f"{datetime.now():%Y%m%d-%H%M%S}_exchanges.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    typer.echo(f"report: {out}")


@bench_app.command("chunkers")
def bench_chunkers(
    questions: Annotated[Path, typer.Option(help="Golden questions (JSONL)")] = Path(
        "bench/chunking_questions.jsonl"
    ),
    k: Annotated[int, typer.Option(help="Top-k chunks scored per question")] = 5,
    budget: Annotated[int, typer.Option(help="Token budget for coverage@budget")] = 800,
    candidates: Annotated[int, typer.Option(help="Nearest chunks fetched per question")] = 50,
    chunker: Annotated[
        list[str] | None,
        typer.Option(
            help="Chunker to benchmark (repeatable; default: all with chunks). Retrieval "
            "variants: <chunker>@topics (chapter titles embedded with each chunk) or "
            "<chunker>@chapter<w> (query-time chapter fusion, e.g. turns_v2@chapter0.2)"
        ),
    ] = None,
    out: Annotated[Path, typer.Option(help="Where to write the reports")] = Path("bench/results"),
) -> None:
    """Compare chunkers on the golden questions (embeds missing chunks; costs OpenAI credits)."""
    from raven.bench.questions import QuestionFileError, load_questions
    from raven.bench.runner import (
        BenchmarkSetupError,
        main_table,
        run_chunker_benchmark,
        write_report,
    )
    from raven.embeddings import CachedEmbedder, OpenAIEmbedder, PostgresEmbeddingStore

    try:
        loaded = load_questions(questions)
    except (OSError, QuestionFileError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    if not loaded:
        typer.echo(f"no questions in {questions}", err=True)
        raise typer.Exit(1)
    with open_session() as session:
        if chunker:
            from raven.bench.runner import VariantError, parse_variant

            names = []
            for c in chunker:
                try:
                    check_chunker(parse_variant(c).chunker)
                except VariantError as exc:
                    typer.echo(str(exc), err=True)
                    raise typer.Exit(1) from exc
                names.append(c)
        else:
            names = list(
                session.scalars(select(TranscriptChunk.chunker).distinct().order_by("chunker"))
            )
        if not names:
            typer.echo("no chunks in the database (run `raven ingest chunk`)", err=True)
            raise typer.Exit(1)
        embed = CachedEmbedder(OpenAIEmbedder(), PostgresEmbeddingStore(session))
        try:
            result = run_chunker_benchmark(
                session, loaded, names, embed, k=k, token_budget=budget, candidates=candidates
            )
        except BenchmarkSetupError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc
    md_path, json_path = write_report(result, out)
    typer.echo(main_table(result))
    typer.echo(f"\nreport: {md_path}\njson:   {json_path}")
    typer.echo(f"embeddings: {embed.hits} from cache, {embed.misses} new (paid)")


@app.command("ask")
def ask(
    question: Annotated[str, typer.Argument(help="Your question")],
    video: Annotated[
        list[str] | None, typer.Option(help="Only these video ids (repeatable)")
    ] = None,
    speaker: Annotated[str | None, typer.Option(help="Only what this person said")] = None,
    validation: Annotated[
        str | None, typer.Option(help="off | on | auto (default: config answer_validation)")
    ] = None,
    as_json: Annotated[
        bool, typer.Option("--json", help="Print the full AskResponse JSON")
    ] = False,
) -> None:
    """Answer a question from the ingested videos, with cited moments (costs ~$0.002)."""
    from raven.answers.factory import build_agent
    from raven.traces import write_trace

    with open_session() as session:
        agent, embed, model = build_agent(session, validation=validation)
        response = agent.ask(question, video_ids=video or None, speaker=speaker)
        if agent.last_trace is not None:
            write_trace(session, agent.last_trace, "cli")
        session.commit()
    if as_json:
        typer.echo(response.model_dump_json(indent=2))
        return
    typer.echo(response.answer)
    if response.citations:
        typer.echo("")
    for c in response.citations:
        who = f"{c.speaker.name} ({c.speaker.attribution})" if c.speaker else "unknown speaker"
        typer.echo(f"[{c.id}] {who} {c.timestamp_label} {c.url}")
        typer.echo(f"    {c.video_title} ({c.channel})")
        if c.quote:
            typer.echo(f'    "{c.quote}"')
    u = response.usage
    typer.echo(
        f"\nvalidation: {response.validation.status} | {u.model} {u.input_tokens}+"
        f"{u.output_tokens} tokens, ${u.cost_usd:.4f}, {u.latency_ms} ms "
        f"(cache: {model.hits} hit, {model.misses} paid)",
        err=True,
    )


@bench_app.command("answers")
def bench_answers(
    validate: Annotated[
        str, typer.Option("--validate", help="off | on | auto: the citation validator")
    ] = "off",
    questions: Annotated[
        list[Path] | None,
        typer.Option(help="Golden questions (JSONL, repeatable; default: podcast + chunking)"),
    ] = None,
    unanswerable: Annotated[Path, typer.Option(help="Questions with no answer")] = Path(
        "bench/unanswerable_questions.jsonl"
    ),
    limit: Annotated[
        int | None, typer.Option(help="Only the first N questions of each set")
    ] = None,
    judge: Annotated[bool, typer.Option(help="Run the LLM judge (extra cost)")] = True,
    max_cost: Annotated[float, typer.Option(help="Stop when this many USD are spent")] = 1.0,
    label: Annotated[str, typer.Option(help="Report tag, e.g. the experiment name")] = "answers",
    out: Annotated[Path, typer.Option(help="Where to write the reports")] = Path("bench/results"),
) -> None:
    """Ask the agent every golden question and score the answers (costs OpenAI credits)."""
    from datetime import datetime

    from raven.answers.factory import build_agent
    from raven.answers.prompts import PROMPT_VERSION
    from raven.bench.answers import (
        load_unanswerable,
        render_markdown,
        run_answers_benchmark,
        write_report,
    )
    from raven.bench.questions import QuestionFileError, load_questions
    from raven.config import get_settings
    from raven.llm import DBCachedJSON, OpenAIJSON
    from raven.retrieval import tools

    paths = questions or [
        Path("bench/podcast_questions.jsonl"),
        Path("bench/chunking_questions.jsonl"),
    ]
    sets: dict = {}
    try:
        for p in paths:
            loaded = load_questions(p)
            sets[p.stem.removesuffix("_questions")] = loaded[:limit] if limit else loaded
        una = load_unanswerable(unanswerable)
        sets["unanswerable"] = una[:limit] if limit else una
    except (OSError, QuestionFileError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    settings = get_settings()
    with open_session() as session:
        agent, embed, model = build_agent(session, validation=validate)
        judge_model = DBCachedJSON(OpenAIJSON("gpt-4.1-mini"), session) if judge else None
        contexts: dict = {}

        def caption_text(video_id: str, start: float, end: float) -> str:
            if video_id not in contexts:
                contexts[video_id] = tools.load_context(session, video_id)
            ctx = contexts[video_id]
            if ctx is None:
                return ""
            return " ".join(s.text for s in ctx.segments if s.end > start - 2 and s.start < end + 2)

        def ask(question: str):
            response = agent.ask(question)
            session.commit()
            return response

        def progress(i: int, total: int, row) -> None:
            typer.echo(f"{i}/{total} {row.id}: {row.status}, ${row.cost_usd:.4f}", err=True)

        result = run_answers_benchmark(
            ask,
            sets,
            caption_text,
            judge_model,
            judge_usage=(lambda: judge_model.usage) if judge_model else None,
            max_cost_usd=max_cost,
            config={
                "validation": validate,
                "prompt_version": PROMPT_VERSION,
                "answer_model": settings.answer_model,
                "retrieval_method": settings.retrieval_method,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
            },
            progress=progress,
        )
        session.commit()
    path = write_report(result, out, label)
    typer.echo(render_markdown(result))
    typer.echo(f"report: {path}")
    typer.echo(
        f"cost: agent ${result.agent_cost_usd:.4f} + judge ${result.judge_cost_usd:.4f} = "
        f"${result.total_cost_usd:.4f}"
    )


@bench_app.command("retrieval")
def bench_retrieval(
    questions: Annotated[
        list[Path] | None,
        typer.Option(help="Golden questions (JSONL, repeatable; default: podcast + chunking)"),
    ] = None,
    method: Annotated[
        list[str] | None,
        typer.Option(
            help="dense, bm25, rrf, wrrf:<w_bm25>, split:<n>; add +dedupe for teaser dedupe "
            "(repeatable; default: the full grid, each with and without +dedupe)"
        ),
    ] = None,
    k: Annotated[int, typer.Option(help="Top-k scored per question")] = 5,
    budget: Annotated[int, typer.Option(help="Token budget for coverage@budget")] = 800,
    threshold: Annotated[float, typer.Option(help="Teaser dedupe threshold")] = 0.2,
    words: Annotated[int, typer.Option(help="Words per candidate shown to the reranker")] = 120,
    label: Annotated[str, typer.Option(help="Report tag")] = "retrieval",
    out: Annotated[Path, typer.Option(help="Where to write the reports")] = Path("bench/results"),
) -> None:
    """Compare retrieval methods across all videos. Embeds only the questions (~free); a
    `+rerank` method calls gpt-4.1-mini once per question (about $0.002, cached)."""
    from raven.bench.questions import QuestionFileError, load_questions
    from raven.bench.retrieval import (
        DEFAULT_METHODS,
        render_markdown,
        run_retrieval_benchmark,
        write_report,
    )
    from raven.embeddings import CachedEmbedder, OpenAIEmbedder, PostgresEmbeddingStore
    from raven.retrieval.search import MethodError, parse_method

    paths = questions or [
        Path("bench/podcast_questions.jsonl"),
        Path("bench/chunking_questions.jsonl"),
    ]
    sets = {}
    try:
        for p in paths:
            sets[p.stem.removesuffix("_questions")] = load_questions(p)
        methods = method or [m for base in DEFAULT_METHODS for m in (base, f"{base}+dedupe")]
        for m in methods:
            parse_method(m)
    except (OSError, QuestionFileError, MethodError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    with open_session() as session:
        from raven.llm import DBCachedJSON, OpenAIJSON
        from raven.retrieval.rerank import LLMReranker

        embed = CachedEmbedder(OpenAIEmbedder(), PostgresEmbeddingStore(session))
        reranker = None
        if any(parse_method(m).rerank for m in methods):
            reranker = LLMReranker(DBCachedJSON(OpenAIJSON("gpt-4.1-mini"), session), words)
        result = run_retrieval_benchmark(
            session, sets, methods, embed, k=k, token_budget=budget, dedupe_threshold=threshold,
            reranker=reranker,
        )  # fmt: skip
        if reranker is not None:
            lat = sorted(reranker.seconds)
            result.config["rerank"] = {
                "words": words,
                "calls": reranker.calls,
                "paid_cost_usd": round(reranker.cost_usd, 5),
                "paid_cost_per_call_usd": round(reranker.cost_usd / max(1, len(lat)), 5),
                "uncached_calls": len(lat),
                "latency_p50_s": round(lat[len(lat) // 2], 2) if lat else None,
                "latency_p95_s": round(lat[int(len(lat) * 0.95)], 2) if lat else None,
            }
        session.commit()
    path = write_report(result, out, label)
    typer.echo(render_markdown(result).split("## Questions that flip")[0])
    typer.echo(f"report: {path}")
    typer.echo(f"embeddings: {embed.hits} from cache, {embed.misses} new (paid)")


if __name__ == "__main__":
    app()


# ---------------------------------------------------------------------- briefs


@brief_app.command("build")
def brief_build(
    video: Annotated[
        list[str] | None, typer.Option(help="Only these video ids (repeatable)")
    ] = None,
    missing: Annotated[
        bool, typer.Option("--missing", help="Every video whose brief is missing or stale")
    ] = False,
    redo: Annotated[bool, typer.Option("--redo", help="Rebuild even a fresh brief")] = False,
    preanswer: Annotated[
        bool,
        typer.Option(
            "--preanswer/--no-preanswer",
            help="Ask each suggested question once (drops those the agent can't answer)",
        ),
    ] = True,
    max_cost: Annotated[
        float, typer.Option(help="Stop the whole run past this many dollars")
    ] = 1.0,
) -> None:
    """Build briefs (~$0.02-0.05 an episode with pre-answering; LLM answers are cached)."""
    from raven.answers.factory import build_agent
    from raven.briefs.build import BriefBuilder, build_and_store, videos_needing_briefs
    from raven.llm import DBCachedJSON, OpenAIJSON

    if not video and not missing:
        typer.echo("Give --video ID (repeatable) or --missing.", err=True)
        raise typer.Exit(2)
    settings = get_settings()
    total = 0.0
    with open_session() as session:
        model = DBCachedJSON(OpenAIJSON(settings.brief_model), session)
        answerer = None
        if preanswer:
            agent, _, _ = build_agent(session)

            def answerer(question: str, video_ids: list[str]):
                return agent.ask(question, video_ids=video_ids)

        builder = BriefBuilder(model, answerer)
        if video:
            targets = list(session.scalars(select(Video).where(Video.youtube_video_id.in_(video))))
            unknown = set(video) - {v.youtube_video_id for v in targets}
            for vid in sorted(unknown):
                typer.echo(f"{vid}: not in the database", err=True)
        else:
            targets = videos_needing_briefs(session, builder.model_name)
        for v in targets:
            if total > max_cost:
                typer.echo(f"stopped: ${total:.3f} spent (cap ${max_cost:.2f})", err=True)
                break
            state, row = build_and_store(session, v, builder, redo=redo)
            session.commit()
            if row is None or state != "built":
                typer.echo(f"{v.youtube_video_id}: {state}")
                continue
            total += row.cost_usd
            st = row.stats
            typer.echo(
                f"{v.youtube_video_id}: built, {len(row.points)} points, "
                f"{len(row.questions)} questions | sections {st.get('sections_read')}/"
                f"{st.get('sections')}, points valid {st.get('points_valid')} + salvaged "
                f"{st.get('points_salvaged')} of {st.get('points_drafted')}, questions answered "
                f"{st.get('questions_answered')} | ${row.cost_usd:.4f}"
            )
    typer.echo(f"total ${total:.4f}", err=True)


@brief_app.command("show")
def brief_show(video: Annotated[str, typer.Option(help="Video id")]) -> None:
    """Print a video's brief: headline, cited points, suggested questions."""
    from raven.models import EpisodeBrief

    with open_session() as session:
        v = session.scalar(select(Video).where(Video.youtube_video_id == video))
        row = session.get(EpisodeBrief, v.id) if v is not None else None
        if row is None:
            typer.echo(f"{video}: no brief (run `raven brief build --video {video}`)", err=True)
            raise typer.Exit(1)
        typer.echo(v.title)
        if row.headline:
            typer.echo(f"\n{row.headline}")
        typer.echo("")
        for i, p in enumerate(row.points, start=1):
            typer.echo(f"{i}. {p['text']}")
            for c in p["citations"]:
                who = c["speaker"]["name"] if c.get("speaker") else "unknown speaker"
                typer.echo(f"   {c['timestamp_label']} {who} {c['url']}")
                if c.get("quote"):
                    typer.echo(f'   "{c["quote"]}"')
        typer.echo("\nSuggested questions:")
        for q in row.questions:
            typer.echo(f"- {q['question']} ({format_timestamp(q['start'])})")
        typer.echo(f"\n{row.model}, {row.prompt_version}, ${row.cost_usd:.4f}", err=True)


# ---------------------------------------------------------------------- traces


@traces_app.command("list")
def traces_list(
    hours: Annotated[float, typer.Option(help="Look back this many hours")] = 24.0,
    limit: Annotated[int, typer.Option(help="At most this many, newest first")] = 20,
    source: Annotated[str | None, typer.Option(help="api | cli | bench")] = None,
) -> None:
    """Recent questions: when, outcome, validation, cost, latency."""
    from raven.models import Trace
    from raven.traces import since_hours

    with open_session() as session:
        query = select(Trace).where(Trace.created_at >= since_hours(hours))
        if source:
            query = query.where(Trace.source == source)
        rows = session.scalars(query.order_by(Trace.created_at.desc()).limit(limit))
        for r in rows:
            when = r.created_at.strftime("%m-%d %H:%M")
            who = (r.client_hash or "-")[:8]
            typer.echo(
                f"{r.id} {when} {r.source:5} {who:8} {r.status:9} {r.validation_status or '-':8} "
                f"${r.cost_usd:.4f} {r.latency_ms:>6} ms  {r.question[:60]}"
            )


@traces_app.command("show")
def traces_show(trace_id: Annotated[str, typer.Argument(help="Trace id (= answer_id)")]) -> None:
    """One trace in full: plan, steps with timings, citations, issues."""
    from raven.models import Trace

    with open_session() as session:
        r = session.get(Trace, trace_id)
        if r is None:
            typer.echo(f"{trace_id}: no such trace", err=True)
            raise typer.Exit(1)
        typer.echo(
            json.dumps(
                {
                    "id": r.id,
                    "created_at": r.created_at.isoformat(),
                    "source": r.source,
                    "question": r.question,
                    "video_ids": r.video_ids,
                    "speaker": r.speaker,
                    "status": r.status,
                    "validation_status": r.validation_status,
                    "model": r.model,
                    "prompt_version": r.prompt_version,
                    "tokens": [r.input_tokens, r.output_tokens],
                    "cost_usd": r.cost_usd,
                    "latency_ms": r.latency_ms,
                    "error": r.error,
                    **(r.detail or {}),
                },
                indent=2,
                ensure_ascii=False,
            )
        )


@traces_app.command("stats")
def traces_stats(
    hours: Annotated[float, typer.Option(help="Look back this many hours")] = 24.0,
) -> None:
    """Questions, clients, outcomes, cost, p50 / p95 latency and validation issues."""
    from raven.traces import since_hours
    from raven.traces import stats as trace_stats

    with open_session() as session:
        typer.echo(json.dumps(trace_stats(session, since_hours(hours)), indent=2))


# ---------------------------------------------------------------------- the home worker


@app.command("worker")
def worker(
    once: Annotated[bool, typer.Option(help="Run what is queued now, then stop")] = False,
    pause: Annotated[
        bool, typer.Option(help="Stop taking new jobs (the UI says so) and exit")
    ] = False,
    resume: Annotated[bool, typer.Option(help="Take jobs again and exit")] = False,
) -> None:
    """Run videos added from the UI (L5). Polls the database for jobs: outbound connections
    only, nothing listens on this machine. Ctrl-C stops it; an unfinished job is picked up again
    next time. Point it at the hosted database with DATABASE_URL=... in its environment."""
    from urllib.parse import urlparse

    from raven.jobs import set_paused
    from raven.worker import PipelineStages, Worker, preflight

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    if pause or resume:
        with open_session() as session:
            set_paused(session, settings.worker_name, pause)
            session.commit()
        typer.echo("paused: no new jobs will be taken" if pause else "resumed")
        return
    problems = preflight()
    if problems:
        for p in problems:
            typer.echo(p, err=True)
        raise typer.Exit(1)
    db = urlparse(settings.database_url)
    typer.echo(
        f"worker {settings.worker_name!r} on {db.hostname}/{db.path.lstrip('/')}: polling every "
        f"{settings.worker_poll_fast_s}-{settings.worker_poll_slow_s} s. Ctrl-C to stop."
    )
    w = Worker(open_session, PipelineStages(youtube_client()), settings.worker_name, __version__)
    try:
        w.loop(once=once)
    except KeyboardInterrupt:
        typer.echo("stopped")


@jobs_app.command("add")
def jobs_add(link: Annotated[str, typer.Argument(help="YouTube link or 11-character video id")]):
    """Queue a video yourself (no per-IP limit; the daily cap for everyone still applies)."""
    from raven.jobs import BadLink, submit

    with open_session() as session:
        try:
            r = submit(session, link, client_hash=None)
        except BadLink as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(2) from exc
        session.commit()
        job = f" job {r.job.id}" if r.job else ""
        typer.echo(f"{r.youtube_video_id}: {r.outcome}{job}. {r.message}")


@jobs_app.command("list")
def jobs_list(limit: Annotated[int, typer.Option(help="Newest first")] = 20) -> None:
    """Recent jobs: id, video, status, stage, when."""
    from raven.models import IngestJob

    with open_session() as session:
        rows = session.scalars(select(IngestJob).order_by(IngestJob.created_at.desc()).limit(limit))
        for j in rows:
            when = j.created_at.strftime("%m-%d %H:%M")
            stage = j.stage or "-"
            typer.echo(
                f"{j.id} {when} {j.youtube_video_id} {j.status:8} {stage:9} {j.message or ''}"
            )


@jobs_app.command("show")
def jobs_show(job_id: Annotated[str, typer.Argument(help="Job id")]) -> None:
    """One job as the UI will see it: each stage with its state and time."""
    from raven.jobs import job_view
    from raven.models import IngestJob

    with open_session() as session:
        job = session.get(IngestJob, job_id)
        if job is None:
            typer.echo(f"{job_id}: no such job", err=True)
            raise typer.Exit(1)
        view = job_view(session, job)
        if job.error:
            view["error"] = job.error
        typer.echo(json.dumps(view, indent=2))
