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

    # Phase 2: Hugging Face token for the pyannote models (optional until you diarize)
    hf_token: str = ""
    audio_dir: str = "data/audio"


@lru_cache
def get_settings() -> Settings:
    return Settings()
