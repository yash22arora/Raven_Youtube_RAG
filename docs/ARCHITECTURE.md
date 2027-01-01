# How Raven works

One picture of the whole pipeline, from YouTube to an answer. **Keep it current**: whenever a
stage, table, command or rule changes, update this file in the same change (see `CLAUDE.md`).

Legend: solid boxes are **built**, dashed boxes are **planned**, the blue box is **next**.
Cylinders are Postgres tables. Commands are `raven ...` (Typer CLI, run with `uv run`).

```mermaid
flowchart TD
    %% ---------- sources ----------
    YT[("YouTube")]
    DAPI["YouTube Data API v3<br/>(key, quota)"]
    WATCH["Watch page via yt-dlp<br/>(home IP only; a bot check / 429 stops the run)"]
    YT --- DAPI
    YT --- WATCH

    %% ---------- Phase 1: ingestion ----------
    subgraph P1["Phase 1 - Ingestion and chunking (built)"]
        direction TB
        CH["channels add<br/>@handle -> channel + uploads playlist"]
        DISC["ingest discover<br/>pages uploads past Shorts (&lt;180 s skipped)"]
        TR["ingest transcripts<br/>captions: manual EN > auto EN > manual HI > auto HI"]
        CHAP["chapters<br/>1. parsed from description  2. YouTube's own via yt-dlp<br/>(3. LLM topics: parked)"]
        CLEAN["clean captions<br/>html, tags, fillers, whitespace<br/>split lines at >> speaker changes"]
        CHUNK["ingest chunk (auto)<br/>turns_v2 where diarized, else pause_v1<br/>also: time_window_v1, semantic_v1/v2"]
        TOPICS["topics per chunk<br/>chapters a chunk overlaps by >= 3 s"]
        CH --> DISC --> TR --> CLEAN --> CHUNK --> TOPICS
        TR --> CHAP --> TOPICS
    end
    DAPI --> CH & DISC
    WATCH --> TR & CHAP

    %% ---------- Phase 2: speakers ----------
    subgraph P2["Phase 2 - Speakers and conversation structure (built; closed for the MVP)"]
        direction TB
        AUDIO["speakers fetch-audio<br/>yt-dlp -> 48 kbps 16 kHz mono MP3"]
        DIAR["speakers diarize<br/>pyannote community-1 on the Mac<br/>turns + one voice embedding per label"]
        MERGE["merge same-speaker pauses <= 1 s<br/>drop non-speech labels (X1: turns average < 0.5 s,<br/>unless verified)<br/>(at read time; raw turns stay stored)"]
        NAME["speakers name --from-reference<br/>human annotation -> label = person (verified)<br/>or speakers set-name LABEL=NAME (by ear, verified)<br/>voice profile = mean of verified samples"]
        VMATCH["speakers auto-name, N1 voice<br/>cosine >= 0.70 and 0.15 clear of the next person -> probable"]
        LLMNAME["speakers auto-name, N2 LLM<br/>names from title / description / chapters / lines<br/>(must appear there as a phrase; confidence >= 0.8; one name per label)<br/>N4: written only if a line ties it to that voice (self-intro, hand-off, chapter)<br/>or it is the one guest left; else 'to check', not written<br/>probable names never feed voice profiles"]
        SPK["speakers on chunks<br/>people with >= 3 s inside the chunk<br/>(unnamed voices never shown as names)"]
        HOST["host per video<br/>registry host, else channel's own person, else most hand-offs"]
        QTURN["question turns (2f)<br/>hand-offs answered 3 s+ are candidates<br/>LLM labels question + kind from a tagged passage<br/>turns over 45 s need a question ending<br/>(rules = free fallback); asker = diarized speaker<br/>default for exchanges: host rules (LLM labeler: post-MVP)"]
        ROLES["speakers roles (2g)<br/>host / co-host / guest / role_voice / none / unknown<br/>registry (speakers hosts) > hand-offs > not host"]
        EXCH["exchanges (time-anchored)<br/>question span, asker, answerers, kind<br/>stop at conversation cuts (chapter where the people change)<br/>overlapped speech starts no run"]
        TURNS["turns_v2 chunks (default; turns_v1 kept for comparison)<br/>speaker change ends a chunk; question + start of answer together<br/>(questions from the stored exchanges: anyone can ask;<br/>--turns-questions host = old host rule, experiments only);<br/>later parts carry hidden context 'Q (asker): ...'<br/>rebuilt on diarize, naming, speakers exchanges<br/>turns_v2 = turns_v1 + T7: chunks under 40 tokens join a neighbour"]
        FACES["faces from video frames (2h)"]:::planned
        AUDIO --> DIAR --> MERGE --> SPK
        DIAR --> NAME --> SPK
        DIAR --> VMATCH & LLMNAME
        VMATCH --> SPK
        LLMNAME --> SPK
        MERGE --> HOST --> EXCH
        MERGE --> ROLES
        QTURN -.-> EXCH
        ROLES -.-> HOST
        EXCH --> TURNS
        FACES -.-> NAME
    end
    WATCH --> AUDIO
    TR --> TURNS

    %% ---------- storage ----------
    DB[("Postgres + pgvector<br/>channels, videos, transcripts (raw segments),<br/>transcript_chunks (text, context, topics[], speakers[], embedding, tsvector),<br/>diarizations, video_speakers (+ role), people, channel_hosts, exchanges (source: host / rules / llm),<br/>embedding_cache, llm_cache, episode_briefs, traces,<br/>ingest_jobs, worker_status")]
    TOPICS --> DB
    SPK --> DB
    EXCH --> DB
    ROLES --> DB
    TURNS --> DB
    EMB["embeddings<br/>text-embedding-3-small, cached by sha256(text)<br/>embedded text = context + text"]
    DB --> EMB --> DB

    %% ---------- evaluation ----------
    subgraph EVAL["Evaluation (built)"]
        direction TB
        BCH["bench chunkers<br/>golden time ranges -> recall, MAP, coverage@800 tokens<br/>finance set + podcast set (attribution, qa)<br/>+ speaker purity for named-speaker questions"]
        BDI["bench diarization<br/>human references -> DER, coverage, purity"]
        BQ["speakers eval-questions<br/>question turns vs gold (human turns): P / R / F1, kind"]
        BEX["bench exchanges<br/>stored exchanges vs gold, end to end:<br/>asker right / wrong / unknown"]
        BROLE["role accuracy (2g)"]:::planned
        BRET["bench retrieval (3a, 3b)<br/>BM25 / dense / RRF / weighted / split, +dedupe, +rerank,<br/>paired bootstrap"]
        BANS["bench answers (3f)<br/>citation hit / precision, attribution, quotes verbatim,<br/>abstention, LLM judge, cost, latency<br/>(trace one question: scripts/trace_ask.py)"]
    end
    DB --> BCH & BDI & BEX
    DB -.-> BROLE

    %% ---------- Phase 3: retrieval ----------
    subgraph P3["Phase 3 - Retrieval agent (built; MVP bars met, agent Exp 6)"]
        direction TB
        Q["user question<br/>raven ask / POST /ask / GET /ask/stream (SSE)"]
        AGENT["LangGraph agent (answers.agent)<br/>plan -> act (max 6 tool calls) -> draft -> validate -> repair once -> answer | abstain<br/>gpt-4.1-mini, claims + citations as JSON, cost guard $0.01"]
        T1["search(query, k, video_ids, speaker)<br/>dense + teaser dedupe -> LLM rerank of the top 30<br/>(BM25, RRF, weighted, split benchmarked: dense wins)<br/>speaker: only chunks tagged with that person, kept if they speak<br/>>= 30% or >= 15 s, then rerank (retrieval Exp 3)"]
        T2["get_exchange(video, t)<br/>the question / answer around a moment<br/>(stored exchanges are host-labeled: a guest's question<br/>to the host shows the host as asker)"]
        T3["get_context(video, start, end, pad)<br/>render_passage: [Name] lines, cross-talk inline"]
        T4["get_turns(video, speaker)"]
        VAL["citation validator V1-V6 (answers.validate, by Yash)<br/>after one repair: failing claims dropped,<br/>except quote-only (V3) failures: claim kept without the quote"]
        FILT["search filters: role, topic, channel, date (3c)"]:::planned
        Q --> AGENT
        AGENT --> T1 & T2 & T3 & T4
        AGENT --> VAL
        FILT -.-> T1
    end
    subgraph UI["web/ - React UI (built)"]
        direction TB
        WEB["Vite + React + Tailwind + shadcn/ui<br/>library, ask box, status line from the SSE stream,<br/>answer with citation chips -> source cards<br/>(speaker + attribution badge, quote, 'watch from 08:42'),<br/>YouTube player seeks to the moment, abstain state"]
        SCHECK["speaker-check modal (admin mode, /admin)<br/>clip + proposed name -> POST /admin/videos/{id}/voices/{label}"]
    end
    WEB --> Q

    %% ---------- MVP launch ----------
    subgraph L["MVP launch (branch milestones/mvp-launch)"]
        direction TB
        BRIEF["brief build (L1, built)<br/>sections = chapters or ~8 min windows, teaser left out<br/>per section: points + questions -> citation validator<br/>pick 6 points + 5 questions; each question pre-answered by the agent<br/>-> episode_briefs; served on GET /videos/{id}"]
        TRACE["traces (L2, built)<br/>per question: plan, timed steps, searches, evidence,<br/>verdicts, tokens, cost, latency, hashed IP -> traces table; raven traces list / show / stats"]
        RATE["rate limits (L3, built)<br/>per hashed IP per day: 10 paid questions, 1 new video;<br/>$1 daily budget + 5 new videos for everyone; counted from traces,<br/>episode_briefs + ingest_jobs; 429 / 503 + GET /limits"]
        JOBS["add a video (L5; jobs, worker, API built; UI next)<br/>POST /ingest -> ingest_jobs row -> home worker on the Mac polls (outbound only),<br/>claims with SKIP LOCKED, runs check -> captions -> audio -> diarize -> name<br/>-> chunks + embeddings -> chapters -> brief; progress over SSE to a UI stepper; raven worker, raven jobs add / list / show"]:::next
        CHECK["speaker check (admin)<br/>unknown voices: stored guess + a clip of only that voice;<br/>the admin names them in the UI -> verified, voice profile, brief rebuilt"]
        DEPLOY["live demo (L3)<br/>query side only: hosted Postgres + pgvector, API, web;<br/>ingestion stays on the Mac"]:::planned
        WRITE["write-ups (L4)<br/>README, case study, LinkedIn post, demo video, resume bullets"]:::planned
        TRACE --> RATE --> DEPLOY --> WRITE
        RATE --> JOBS
        JOBS --> CHECK
    end
    DB --> BRIEF --> DB
    AGENT --> BRIEF
    AGENT --> TRACE --> DB
    WEB -.-> DEPLOY
    WEB -.-> JOBS
    JOBS -.-> DB
    DB -.-> T1 & T2 & T3 & T4
    AGENT --> BANS
    DB --> BRET

    %% ---------- Phase 4-6: post-retrieval ----------
    subgraph P4["Phases 4-5 - Claims and recency (planned; reranker, abstention, answer cards moved into Phase 3; summaries into the MVP launch)"]
        direction TB
        CLAIMS["claims with speakers<br/>stance, relation; leading question -> 'agreed with the framing'"]:::planned
        RECENT["latest relevant view per speaker<br/>opinion timeline"]:::planned
        CLAIMS --> RECENT
    end
    AGENT -.-> CLAIMS
    DB -.-> CLAIMS

    classDef planned stroke-dasharray: 5 5,fill:#f6f6f6,color:#555
    classDef next fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
```

## Stages in one line each

| Stage | Code | Output |
|---|---|---|
| Discover | `raven.youtube.data_api`, `ingest.pipeline.discover_videos` | `videos` (long uploads only) |
| Captions | `raven.youtube.transcripts`, `ingest.pipeline.fetch_transcripts` | `transcripts.segments` (raw, never edited) |
| Chapters | `ingest.chapters`, `youtube.chapters` | `videos.chapters`, `chapters_source` |
| Clean + chunk | `ingest.clean`, `ingest.chunking.*`; `chunking.preferred` picks turns_v2 (diarized) else pause_v1 | `transcript_chunks` per chunker |
| Audio + diarize | `youtube.audio`, `speakers.diarize`, `speakers.pipeline` | `diarizations`, `video_speakers` |
| Names | `speakers.reference`, `speakers.evaluate`, `speakers.pipeline.name_from_reference`, `set_speaker_names` | `video_speakers.person_id`, `people.voice_embedding` |
| Structure | `speakers.turns`, `speakers.exchanges`, `speakers.questions` (candidates, rule / LLM labels), `llm` | `exchanges` (+ `source`, `confidence`), `llm_cache`, chunk `speakers` |
| Embeddings | `embeddings`, `bench.runner` | `transcript_chunks.embedding`, `embedding_cache` |
| Retrieval | `retrieval.legs` (speaker pre-filter), `retrieval.fusion`, `retrieval.dedupe`, `retrieval.rerank`, `retrieval.search`, `retrieval.tools` | ranked hits, `get_exchange` / `get_context` / `get_turns` results |
| Answers | `answers.agent` (LangGraph), `answers.prompts`, `answers.validate` (Yash), `answers.evidence`, `api.*` | `AskResponse` (claims, citations, validation, usage), SSE stream |
| Briefs | `briefs.sections`, `briefs.build`, `briefs.prompts`; `raven brief build / show` | `episode_briefs` (headline, cited points, suggested questions) |
| Traces | `answers.agent` (`last_trace`: timed steps), `traces` (hash the client, store, count, stats); written by `api.deps` and `raven ask`; `raven traces list / show / stats` | `traces` (one row per question; `detail` JSONB holds plan, steps, citations, issues) |
| UI | `web/` (Vite + React + TypeScript, Tailwind, shadcn/ui, TanStack Query, MSW mocks) | the ask / answer / episode screens over `/ask/stream` and `/videos` |
| Evaluation | `bench.metrics`, `bench.runner`, `bench.retrieval`, `bench.answers`, `bench.diarization`, `bench.question_turns` | `bench/results/*`, `docs/experiments/*` |

Runbooks for each stage: `skills/`. Plan and decisions: `docs/PLAN.md`. Where work stands:
`docs/NEXT.md`.
