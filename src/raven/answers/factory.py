"""Wiring: the real agent over Postgres, OpenAI (cached) and the retrieval tools."""

from collections.abc import Callable

from sqlalchemy.orm import Session

from raven.answers.agent import Agent, DBToolbox
from raven.config import get_settings
from raven.embeddings import CachedEmbedder, OpenAIEmbedder, PostgresEmbeddingStore
from raven.llm import DBCachedJSON, FileCachedJSON, OpenAIJSON
from raven.retrieval.rerank import LLMReranker
from raven.retrieval.search import TeaserIndex, parse_method

_teasers: dict[float, TeaserIndex] = {}


def teaser_index(session: Session) -> TeaserIndex | None:
    """The teaser map of every video, built once per process (it only changes on ingestion)."""
    settings = get_settings()
    if not parse_method(settings.retrieval_method).dedupe:
        return None
    if settings.dedupe_threshold not in _teasers:
        _teasers[settings.dedupe_threshold] = TeaserIndex.build(session, settings.dedupe_threshold)
    return _teasers[settings.dedupe_threshold]


def build_agent(
    session: Session,
    validation: str | None = None,
    on_stage: Callable[[str], None] | None = None,
    cache_path: str | None = None,
    method: str | None = None,
) -> tuple[Agent, CachedEmbedder, DBCachedJSON | FileCachedJSON]:
    """(agent, embedder, model): the embedder and model expose hit / miss counts and usage.

    LLM answers are cached (Postgres `llm_cache`, or a JSON-lines file when `cache_path` is
    given), so re-asking the same question with the same prompts is free.
    """
    settings = get_settings()
    inner = OpenAIJSON(settings.answer_model)
    model = FileCachedJSON(inner, cache_path) if cache_path else DBCachedJSON(inner, session)
    embed = CachedEmbedder(OpenAIEmbedder(), PostgresEmbeddingStore(session))
    wants_rerank = parse_method(method or settings.retrieval_method).rerank
    # the reranker shares the agent's model, so its tokens count in the answer's usage and cost
    reranker = LLMReranker(model, settings.rerank_words) if wants_rerank else None
    toolbox = DBToolbox(session, embed, teaser_index(session), method, reranker)
    return Agent(model, toolbox, validation=validation, on_stage=on_stage), embed, model
