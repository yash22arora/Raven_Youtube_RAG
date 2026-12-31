"""The one shape every retrieval step passes around."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class Hit:
    """A retrieved chunk. `rank` is 1-based within the list it sits in; `score` is whatever the
    step that produced the list used (cosine, ts_rank_cd, fused score)."""

    chunk_id: int
    video_id: str  # YouTube id, not the database id
    start: float
    end: float
    tokens: int = 0
    score: float = 0.0
    rank: int = 0
    text: str = ""
    topics: tuple[str, ...] = field(default_factory=tuple)
    speakers: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class SpeakerRef:
    """A person who may be named in an answer. Only verified / probable people appear."""

    name: str
    attribution: str  # verified | probable
    role: str | None = None


@dataclass(frozen=True, slots=True)
class ExchangeView:
    """A question and its answer, by time. `asker` is None when the voice is not named."""

    video_id: str
    start: float
    end: float
    question_start: float
    question_end: float
    asker: str | None
    answerers: tuple[str, ...]
    kind: str
    question_text: str = ""
    answer_text: str = ""
