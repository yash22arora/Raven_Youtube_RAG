# Raven: execution plan

Source brief: Notion page "Youtube RAG - MVP (Raven)".

## Goal

Corpus-only, grounded Q&A over a hand-picked set of finance YouTube channels (English + Hinglish).
Answers must:

1. use only retrieved transcript evidence,
2. prefer each creator's **latest relevant** discussion,
3. show bullish / bearish / conditional arguments separately when creators disagree,
4. cite every substantive claim with a clickable `video + timestamp` link,
5. say so plainly when the corpus does not answer the question.

## Phases

| # | Phase | Done when |
|---|-------|-----------|
| 0 | **Scaffold**: uv, Postgres + pgvector, schema, migrations, test harness | `make test` green |
| 1 | **Ingestion + chunking** (deep phase): channel registry, uploads playlist, transcript fetch, clean-up, 3 chunking strategies compared on a small retrieval benchmark, YouTube chapters parsed from descriptions as chunk topics | chunks with exact timestamps for ~5 channels; experiment log names a winning chunker |
| 2 | **Basic hybrid RAG + basic UI**: embeddings, full-text search, Reciprocal Rank Fusion, cited answers, `raven ask`, `/ask`, minimal Next.js page | ask a question in the browser, get cited timestamp links |
| 3 | **Recency + creator diversification**: latest relevant video per creator, fallback when it's only a passing mention, per-creator caps | recency tests green on a fixture corpus |
| 4 | **Stance extraction**: structured per-chunk claim extraction at ingest, grouping into bull / bear / conditional | opposing views appear as separate groups |
| 5 | **Grounding**: citation validator, abstention, cross-encoder reranker | unsupported citations are caught and removed |
| 6 | **UI polish**: answer cards like the brief's mock (creator, date, stance, "watch from 08:42") | demo-ready |
| later | Golden set + LLM-as-judge eval harness (separate request) | |

## Workflow per phase

1. **Opus**: writes interfaces + *failing* tests for the phase, and marks the parts Yash writes with `# TODO(yash)`.
2. **Sonnet**: builds the plumbing and writes `docs/guides/phase-N.md`, which explains each `TODO(yash)` part: what it is, why it matters, hints, and which tests cover it.
3. **Yash**: implements the `TODO(yash)` parts until the tests pass.
4. **Opus**: reviews Yash's and Sonnet's code.
5. Nothing is committed or pushed until Yash approves the files and the message.

### Test policy ("sensible tests")

Test things that have one right answer: chunk boundaries keep timestamps, no transcript text is lost,
overlap is correct, fusion math, the recency fallback rule, URL building, citation validation,
DB constraints. Integration tests use a real Postgres. **No** asserting on LLM prose: that is what
the golden set + LLM-as-judge are for. LLM and YouTube calls are always behind an interface and
replaced with fakes or recorded fixtures in tests.

## Design decisions (and why)

| Decision | Why |
|---|---|
| **Ingestion runs on the laptop**, only the query side gets deployed | YouTube blocks most cloud-provider IPs for transcript fetching; a home IP works. Transcript source sits behind an interface so a paid transcript API can be swapped in later. |
| Store **raw caption segments** (`transcripts.segments` JSONB) separately from chunks | Re-chunk with a new strategy without fetching from YouTube again (slow, rate-limited). |
| `transcript_chunks.chunker` column | Several chunking strategies coexist in the DB, so Phase 1 can compare them on the same questions. |
| Full-text search with the `'simple'` config | English stemming/stopwords would mangle romanised Hindi; `simple` = lowercase + split. Revisit if English recall suffers. |
| `text-embedding-3-small`, `vector(1536)`, HNSW cosine index | OpenAI-only stack; handles Hinglish reasonably; the size is frozen in migration 0001. |
| `published_at` only; `claim_context_date` deferred | Extracting "what date is this claim about" reliably is hard; revisit after evals exist. |
| No Celery/Redis/Whisper in the MVP | `raven ingest` CLI (cron later) is enough for ~10 channels. |
| **Shorts skipped** (videos under 180 s are not stored) | Short clips rarely contain real analysis and would add noise chunks. Threshold is a parameter of `discover_videos`. |
| **Transcript language order**: manual EN, auto EN, manual HI, auto HI. No translation | Provisional. Keeps the creator's own words. Hindi auto-captions are used as they are (Devanagari) and left to the multilingual embedding model; see the open question below before trusting keyword search on them. |
| **`TranscriptBlocked` stops the whole run** and leaves videos `pending` | A block (IP ban, rate limit, PO token) is not the video's fault; marking videos failed would poison the data. Re-run later or from a home connection. |
| **Commit per video** (fetch and chunk) | Partial progress survives a block, a crash or Ctrl-C. All stages are idempotent. |
| **YouTube chapters as chunk topics** | Creator-written, timestamped topic labels for free: topic filters at retrieval time, chapter headings on answer cards, a topic layer for the conversation-aware direction below. Stored per video (`videos.chapters`) and on every chunk (`transcript_chunks.topics`, GIN-indexed). Videos without chapters get no topic. |
| **Chapter sources, in order: description, then YouTube's own chapters (yt-dlp), then LLM topics (parked)** | Many videos (Nikhil Kamath's especially) show YouTube's *automatic* chapters, which are not in the description and not in the Data API. yt-dlp reads them from the watch page: one request per video, during `ingest transcripts` or `ingest chapters --fetch-missing`, with the same stop-on-block rule. `videos.chapters_source` records where they came from. LLM-generated topics only if real gaps remain at the end. |
| **`pause_v1` is the default chunker** | Chunking benchmark, golden set v2 (`docs/experiments/chunking.md`, Exp 2): best recall@5 and coverage@800; beats both semantic chunkers with bootstrap intervals clear of zero; ties `time_window_v1` on coverage@800 but with no overlap duplication and natural boundaries. `time_window_v1` stays as the baseline. |
| **Discovery pages past Shorts** (`max_videos` = newest *long* videos; `max_scan` = 500 uploads) | Nikhil Kamath's 10 newest uploads were all Shorts, so "newest 10 uploads" found nothing. Discovery now reads the uploads playlist page by page until it has enough long videos, capped so a Shorts-only channel can't page forever. |
| **`semantic_v2`** (95th percentile) next to `semantic_v1` (90th) | On the first real ingestion v1 made 2-2.4x more chunks than the other chunkers (~80 tokens, ~20 s each): the percentile rule cuts at the top 10% of meaning jumps even inside one topic. v2 cuts at the top 5% only. Both stay, so the benchmark decides. |
| **Embedding cache** (`embedding_cache`, key = model + sha256 of the exact text) | Every text sent to OpenAI is stored with its vector, so re-chunking, tuning and re-running the benchmark only pay for texts never seen before. Keyed by model because vectors from different models aren't comparable. Committed together with the chunks that used it. |
| Stances: bullish, bearish, neutral, conditional, uncertain | Ambiguous statements shouldn't be forced into bull/bear (per the brief). |

## Direction: conversation-aware RAG (proposal, 19 Dec 2026, to agree before Phase 2)

Source: `docs/ideas/conversation_aware_RAG.md`. The aim is answers attributed to a **person and a moment**: who said it, what exactly, when, in what exchange, and whether others agreed. What we have and what it maps to:

| Idea-doc piece | Where Raven stands | Proposed next step |
|---|---|---|
| Topic-based navigation and `topic` filters | Chapters on every chunk (this phase) | Use `topics` as a retrieval filter and on answer cards (Phase 2) |
| Timestamp-exact citations | Done: chunk times come from caption segments | Keep; add citation precision to the eval set |
| BM25 + vector, benchmarked separately | `tsvector` column exists; benchmark harness exists | Phase 2: benchmark BM25, dense and hybrid with the golden set |
| Speaker diarization and identity mapping | Not started; captions have no speakers | yt-dlp audio for podcast-style videos, WhisperX + pyannote, manual speaker mapping first, three attribution states (verified / probable / unknown) |
| Conversation-aware chunks (question + answer, claim + counterclaim) | Pause chunker keeps exchanges whole better than the others | Needs speaker turns; a turn-aware chunker becomes a new entry in the chunking benchmark |
| Claims, stances, agreement | Phase 4 (`chunk_claims` table exists) | Extend claims with speaker + relation (agrees / challenges) |
| Opinion over time, cross-episode | `published_at` on every chunk | Per-speaker claim timeline once claims carry speakers |

## Open questions for Phase 1

- Hinglish captions: Hindi auto-captions are in Devanagari ("NVIDIA" -> "एनवीडिया"), so keyword search won't match Latin-script queries. Keep as-is (current), use YouTube's auto-translated English track, transliterate, or LLM-rewrite entity names? Decide with real samples + the chunking benchmark.
- "Latest *relevant* video" rule: what counts as a real discussion rather than a passing mention (chunk count over a score threshold? share of the video?). Decided in Phase 3 against the eval set.
- Final channel list (5 to 10).
