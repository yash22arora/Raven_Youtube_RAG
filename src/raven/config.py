"""Settings, read from environment variables or a local .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# Fixed by the embedding model and baked into the first migration (vector(1536)).
# Changing the model to one with another size means a new migration + re-embedding.
EMBEDDING_DIM = 1536


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+psycopg://raven:raven@localhost:5433/raven"
    test_database_url: str = "postgresql+psycopg://raven:raven@localhost:5433/raven_test"

    youtube_api_key: str = ""
    openai_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"
    # Phase 2f: the small model that labels question turns (raven.speakers.questions)
    question_model: str = "gpt-4.1-mini"
    # Which labeler builds exchanges by default: host (2e), rules or llm (2f). The pipeline runs
    # it after diarize/naming, so the default stays free and offline; use the CLI for llm.
    question_labeler: str = "host"

    # Phase 3a: how search combines its legs (raven.retrieval.search: dense, bm25, rrf, wrrf:<w>,
    # split:<n>, each optionally +dedupe). Exp 1 / Exp 2 in docs/experiments/retrieval.md.
    retrieval_method: str = "dense+dedupe+rerank"
    dedupe_threshold: float = 0.2
    rerank_words: int = 90  # words of each candidate shown to the reranker (Exp 2)
    evidence_pad_seconds: float = 15.0  # extra transcript read around each hit (agent)

    # Phase 3e: the answering agent (raven.answers.agent). answer_validation: "off" = skip the
    # citation validator, "on" = run it (NotImplementedError is an error), "auto" = run it, but
    # when it is not implemented yet mark the answer "skipped" and carry on.
    answer_model: str = "gpt-4.1-mini"
    answer_validation: str = "auto"
    answer_max_cost_usd: float = 0.01  # abstain when one question has cost more than this
    # Episode briefs (raven.briefs): a cited summary + suggested questions per video
    brief_model: str = "gpt-4.1-mini"
    brief_points: int = 6  # summary points kept per episode
    brief_questions: int = 5  # suggested questions kept per episode
    brief_parallel: int = 6  # LLM calls in flight at once while building a brief (1 = in order)
    brief_max_cost_usd: float = 0.30  # stop building one episode's brief past this (a 4.5 h
    # episode needs ~3x an 80-min one, ~$0.15; below the cap the brief would miss its last hours)
    # Traces + rate limits (raven.traces)
    client_hash_salt: str = "raven-dev-salt"  # CLIENT_HASH_SALT; a secret one when deployed
    trust_proxy: bool = False  # read the client IP from X-Forwarded-For (only behind a proxy)
    # Limits (L3 / L5, decided 1 Jan 2027). A "day" starts at midnight in limits_timezone.
    rate_limits_enabled: bool = True  # RATE_LIMITS_ENABLED=false for local development
    admin_token: str = ""  # X-Admin-Token for /admin (the speaker check); empty = admin off
    # A speaker-check guess this sure, whose name is in the title / description / chapters, is
    # applied as `probable` (shown as "probably X"; the admin confirms or rejects it). A voice
    # matching a saved profile always is. 1.1 = never.
    auto_probable_confidence: float = 0.8
    limits_timezone: str = "Asia/Kolkata"
    questions_per_ip_day: int = 10  # questions that cost money; fully cached ones are free
    new_videos_per_ip_day: int = 1
    new_videos_per_day: int = 5  # for everyone together: protects the home machine's time
    daily_spend_cap_usd: float = 1.0
    max_video_minutes: int = 270  # 4.5 h (Yash, 1 Jan); long podcasts are the point
    # Home worker (L5)
    worker_name: str = "home"
    worker_poll_fast_s: int = 15  # after recent activity
    worker_poll_slow_s: int = 120  # when idle, so a sleeping hosted database can sleep
    worker_stale_minutes: int = 10  # a running job with no heartbeat this long was interrupted
    worker_online_minutes: int = 5  # last poll within this -> "online" in the UI

    # Phase 2: Hugging Face token for the pyannote models (optional until you diarize)
    hf_token: str = ""
    audio_dir: str = "data/audio"


@lru_cache
def get_settings() -> Settings:
    return Settings()
