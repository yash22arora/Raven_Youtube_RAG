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

Re-planned 19 Dec 2026 around `docs/ideas/conversation_aware_RAG.md`: answers attributed to a **person and a moment**. Speakers come before retrieval because they change what a chunk is (a turn, an exchange) and what retrieval can filter on.

| # | Phase | Done when |
|---|-------|-----------|
| 0 | **Scaffold**: uv, Postgres + pgvector, schema, migrations, test harness | done |
| 1 | **Ingestion + chunking**: channels, uploads, captions, clean-up, 3 chunkers benchmarked (`pause_v1` wins), chapters as chunk topics | done (merged, PR #1) |
| 2 | **Speaker diarization + attribution** (deep phase, below) | podcast chunks carry speaker names with an attribution state; a turn-aware chunker is in the benchmark |
| 3 | **Retrieval agent with speaker + topic filters**: BM25, dense and hybrid benchmarked separately on the golden set; a LangGraph agent with tools `search(query, speaker?, topic?, channel?, date?)`, `get_exchange(video, t)`, `get_context(video, start, end, pad)`, `get_turns(video, speaker, ...)`; cited answers, `raven ask`, `/ask`, minimal UI | "what did X say about Y" returns X's own words with timestamp links; "what was he responding to" is answered via `get_exchange` |
| 4 | **Claims with speakers**: per-chunk claims carrying speaker, stance and relation (agrees / challenges / clarifies); a claim's words always come from one speaker's own turn; a short "yes / agree" to a leading question is stored as "agreed with the framing" with both quotes, never as the answerer's words | disagreements between host and guest come out as separate, attributed claims; no answerer is quoted saying the host's words |
| 5 | **Cross-episode + recency**: latest relevant discussion per speaker, opinion timeline per speaker | "has X changed their view on Y" answers with dated evidence |
| 6 | **Grounding + UI**: citation validator, abstention, reranker, answer cards (speaker, attribution state, "watch from 08:42") | demo-ready. **Moved into Phase 3 (30 Dec):** the reranker, abstention, the validator hook and the React UI with answer cards are built; what's left here is polish once Phases 4-5 land |
| later | **Multimodal**: faces from video frames to confirm speaker names; charts and slides on screen | |
| later | LLM topics for videos with no chapters (parked) | |
| post-MVP | **Hindi / Hinglish videos** (Yash, 28 Dec 2026): build and evaluate everything on English videos first; multi-language support comes after the MVP. See "Post-MVP: Hindi / Hinglish" below | |

### Phase 2 plan: speaker diarization and attribution

| Step | What | Notes |
|---|---|---|
| 2a | **Podcast corpus** | Nikhil Kamath (WTF) plus more interview channels. Audio through yt-dlp (audio only, kept as small mono files under `data/audio/`, gitignored). Same stop-on-block rule as captions. |
| 2b | **Diarization with pyannote** on the Mac (`speaker-diarization-community-1`, free, Hugging Face token) | Output: speaker turns (start, end, label) and one voice embedding per label. No new transcription: the YouTube captions stay the text, and each caption segment gets the speaker whose turns overlap it most. |
| 2c | **Naming speakers** | Labels (`SPEAKER_00`) become people: (1) an LLM reads the title, description and the first minutes and proposes names, (2) voice match: a label whose embedding is close to a known person's voice profile gets that name, (3) confirming a name makes it `verified` and improves that person's profile. Attribution states: `verified`, `probable`, `unknown`; an unnamed voice is never shown with a name. |
| 2d | **Chunks with speakers** | `transcript_chunks.speakers` (names, GIN-indexed) next to `topics`. |
| 2e | **Conversation structure + 4th chunker `turns_v1`** | `exchanges` table derived from merged speaker turns, keyed by time (video, start, end, question span, asker, answerers, kind: qa now; challenge / follow_up later), rebuilt whenever turns or names change, no foreign keys to chunks. `turns_v1`: a speaker change ends a chunk, a short question stays with its answer, long answers split with the pause rules; later parts of a split answer carry a `Q (asker): ...` header in the embedded text only (quotes stay exact). Benchmarked against `pause_v1` with podcast questions (who said what, question + answer, "did X agree with Y"). Needs 2-3 human-annotated episodes first. |
| 2f | **Question turns + role-agnostic exchanges** (next) | **Decided 26 Dec: rules propose, an LLM decides.** Every hand-off that others answer for 3 s or more is a candidate. A small OpenAI model (`question_model`, default gpt-4.1-mini) reads a speaker-tagged passage around it and returns question / kind / confidence, at about $0.03 an episode, cached. Text rules (`?`, openers incl. Hinglish "kya / kaise / kyun", prompts) are the free baseline and fallback. The asker is always the diarized speaker, never the model's pick. Gate: keep the LLM only if it beats the rules by 0.10 F1 on the annotated episodes. Result (Exp 3): plain prompt v1 scored 0.78, missing the gate. With a long-turn guard (a run over 45 s counts as a question only if its ending reads like one) it scored 0.81 (0.80 leave-one-episode-out), against 0.69 for rules. Adopted, to be re-checked on non-Nikhil shows. **Exchanges default to the host rules (Yash, 26 Dec):** end to end the LLM labeler links 12 more questions to the right asker (99 vs 87, recall 0.80 vs 0.70) but has 4 wrong askers against 2, at about $0.04 an episode. It is re-checked at every trigger listed in `CLAUDE.md` ("Standing decision to re-check"), first when the voice check of short questions lands. Prompt v1 is frozen before the first run; any later prompt change is checked on non-Nikhil shows. Caption lines are split at `>>` speaker changes first. Exchanges are built from the labels (anyone can ask, Q6) via `speakers exchanges --labeler`, cached in `llm_cache`, and measured end to end with `bench exchanges` (asker right / wrong / unknown). An exchange is a question by ANYONE plus the other speakers' responses; the asker is whoever spoke the question. Kinds: `qa`, `follow_up`, `leading` (a claim asking for agreement, answered with agreement) and `challenge` (a claim or pushback answered with disagreement; in Nikhil's interviews it is twice as common as `leading`). Metric: asker accuracy, kind accuracy and leading-question recall against annotated turns (`"question": true`, `"question_kind"` in the reference JSON). |
| 2f+ | **Automatic naming v1** (proposed 25 Dec: after 2f, before 2g) | Built from 2c's parts. Known voices are named by voice profile. One-off guests get a name proposed from the title / description / intro by an LLM, matched to the unnamed label that speaks most. Below the voice-match threshold, or when the signals disagree, the label stays unnamed and is flagged for a human (see "UI notes"). Measured leave-one-out on the annotated episodes: build profiles from the others, name the held-out one, compare. Bar: about 95% of speaking time named correctly and no confident wrong names. |
| 2f+ status | **Automatic naming v1 built 26 Dec** | Leave-one-out 77% right, 0% wrong (naming Exp 2). `speakers auto-name` writes probable names only; probable names don't feed voice profiles (promotion to verified goes through the UI speaker check). Compilations get named once their source episodes' guests are verified. |
| 2g | **Roles per voice per video** | host / co-host / guest / role voice / unknown, with confidence and the deciding signal. Signals, strongest first: a `channel_hosts` registry (filled once per channel, matched by voice profile, the channel name only pre-fills it), recurrence (the voice in most of a channel's episodes is a host), behaviour (hand-offs, question rate, talk-time share), later the title ("X x Y", "ft. Y"). Below a margin the role stays `unknown`. One pipeline with per-format weights in config, not code forks per channel type. Metric: role accuracy. |
| 2g status | **Roles v1 built 28 Dec** | G1-G6 in `raven.speakers.roles`: non-speech -> none, role names -> role_voice, `channel_hosts` registry -> host / co-host, else a clear hand-off leader -> host, other voices with >= 3% of the speech -> guest, everything else unknown. Stored on `video_speakers` (role, role_confidence, role_signal; migration 0008), refreshed with names / exchanges. 6 episodes: 36 right, 0 wrong, 2 unknown, by behaviour alone (questions Exp 10). Co-hosts only via the registry; recurrence deferred. |
| 2h | **Faces** (later) | Match voices to the people on screen using video frames. |

**Phase 2 closed for the MVP (Yash, 29 Dec 2026).** The bar is practical: grounded answers,
citations at the right moment, and quoted claims credited to the right person. On 4 annotated
episodes (2 channels) merged DER is 0.090-0.150, the guests' answers are well attributed, and
exchanges have 116 right / 2 wrong askers; the remaining errors are mostly the host's short
questions (diarization Exp 4, questions Exp 11). **Post-MVP leftovers:** `>>`-guided turn splits
with a second check; ad-read detection; a name-based attribution score next to DER; the LLM
labeler re-check and the review of the 62 draft question labels on `YRCwfsryyLg`; N5 tested on a
second split-host episode; recurrence for co-hosts; faces (2h).

### Phase 3 plan: retrieval agent (drafted 28 Dec 2026, for Yash's review)

**Done when** (from the phase table): "what did X say about Y" returns X's own words with
timestamp links, and "what was he responding to" is answered via `get_exchange`. Measured, not
eyeballed: every step below has a benchmark or a test before the next one builds on it.

**Inputs we already have:** `turns_v2` chunks (diarized) and `pause_v1` (monologues) through
`chunking.preferred`; chunk `speakers[]`, `topics[]`, `context`, `tsvector` and embeddings;
`exchanges` keyed by time; voices with names, attribution and roles; 49 podcast + 31 monologue
golden questions with reference answers; the embedding and LLM caches; `citations.py`.

| Step | What | Measured by |
|---|---|---|
| 3a | **Retrieval legs, benchmarked separately** (`raven.retrieval`): BM25 on the `tsvector` ('simple'), dense on the stored vectors, dense on chapter title + context + text (`@topics`, Exp 6), and the ways to combine them, compared on the golden sets: RRF (k = 60), weighted RRF, and Yash's fixed split (top N from BM25, the rest from dense; he expects the legs to disagree on podcasts, where RRF gains least). **Teaser dedupe:** a chunk whose text recurs later in the same video (the cold-open montage, diarization Exp 4) gives way to the later, full occurrence. Each leg returns ranked chunk ids, so fusion and the benchmark treat them alike. Exact cosine in the benchmark, the HNSW index in production (checked to return the same top-k). | `bench chunkers` grows a `--retriever` option: hit@5, MRR, coverage@800, bootstrap CIs, on both golden sets. Targets from Exp 5-6: Banga's one-line fact (BM25), the IT-services answer (`@topics`). |
| 3b | **Reranker** over the fused top 50: reads chapter title + speaker + text. Two candidates: an LLM listwise reranker (gpt-4.1-mini, cached; no install, costs per query) or a local multilingual cross-encoder (e.g. bge-reranker-v2-m3; free, Hinglish-aware, needs the Mac or a GPU-less CPU budget). Decided by the benchmark plus cost and latency per query. | same metrics; cost and p50 / p95 latency per query |
| 3c | **Search tool with filters**: `search(query, speaker?, role?, topic?, channel?, date_from?, date_to?, k)`. A speaker filter keeps chunks where that person holds most of the chunk's speech (not merely appears), so "what did X say" doesn't return X's interviewer. Role filter (host / guest) from 2g; only `verified` or `probable` names ever match. Each hit carries video, start / end, a `youtube_timestamp_url`, speakers with their attribution state, topics and the exact text. | unit tests (filters, URL, attribution state); speaker questions' purity in the benchmark |
| 3d | **Conversation tools, all time-anchored**: `get_exchange(video, t)` (the exchange around t: question, asker, answer span and text), `get_context(video, start, end, pad)` (the surrounding talk, speaker-tagged), `get_turns(video, speaker, start?, end?)`. They read transcripts, turns and exchanges, never chunk ids, so they survive re-chunking. | integration tests on the annotated episodes (the Ranbir and Badshah reversed-role questions must come back with the right asker) |
| 3e | **Agent (LangGraph)**: plan (pick filters from the question: "what did X say" -> speaker filter; "what was he responding to" -> `get_exchange`) -> tool calls (max ~6) -> grounded answer with a citation on every claim -> validate -> answer or abstain. The validator checks that every citation points at retrieved evidence and that every quote's words sit in the cited speaker's own turn (attribution principle 1; leading questions per principle 3). Model configurable, gpt-4.1-mini by default. | 3f |
| 3f | **Answer evaluation**: per golden question, an LLM judge scores correctness against the reference answer and faithfulness to the cited evidence (judge prompt frozen, judged on a sample by Yash first); citation precision (the cited span overlaps the gold range); attribution accuracy (quotes credited to the gold speaker); abstention on ~10 unanswerable questions (to be written). Cost, tokens and latency per question. | `bench answers`, logged as `docs/experiments/agent.md` |
| 3g | **Interfaces**: `raven ask "..."` (CLI), `POST /ask` on the existing FastAPI app, and a minimal UI: question box, answer with cards (speaker, attribution badge, "watch from 08:42" link), and the speaker-check modal from "UI notes" (a 5-10 s clip, "who is this?", saved through `set_speaker_names`). | API tests; the modal's save path is the tested `set-name` path |
| 3h | **Traces**: every run writes its plan, tool calls, evidence ids, tokens, cost and latency (JSON lines first; OpenTelemetry spans if it earns its keep). Needed to debug the agent and for 3f's cost numbers. | a trace per `bench answers` question |

**Order and gates:** 3a -> 3b (retrieval quality is fixed before an agent sits on it) -> 3c / 3d
(tools with tests) -> 3e -> 3f (the loop: change, re-run `bench answers`, log) -> 3g, 3h alongside.
Each step lands with its experiment log entry and docs, like Phase 2.

**Decisions (Yash, 29 Dec 2026):** combining the legs is settled by experiment (RRF vs weighted
RRF vs fixed split, above); the reranker is **hosted** (an M1 Air CPU cross-encoder would add more
latency than a network call): gpt-4.1-mini listwise vs a hosted cross-encoder API, by the 3b
benchmark; the budget (gpt-4.1-mini, ~$0.01 a question, ~$10 for development) is fine, and lower
is better. **Proposed MVP scope (Claude, 29 Dec):** 3a, 3b, 3d, 3e with the validator, 3f, 3g (CLI
+ minimal UI); 3c filters and 3h traces after the MVP; summaries and suggested questions (the
teaser `spans` are the editor's own picks) right after.

**Decided (Yash, 29 Dec 2026), replacing "Still open":**
1. **Reranker = OpenAI only** (gpt-4.1-mini listwise, no cross-encoder).
2. **Fusion code by Claude**, compared by experiment (RRF vs weighted RRF vs fixed split).
3. **The citation validator is Yash's** (`TODO(yash)`, written from failing tests; guide in
   `docs/guides/phase-3.md`); the agent graph, `bench answers` and the API call it and run with
   validation `off` / `auto` until he implements it.
4. **API = FastAPI; UI = React** (`web/`, built by a second agent against `docs/api.md`).
5. **Budget ~$0.01 a question**, lower is better.
6. **MVP scope:** 3a, 3b, 3d, 3e (with the validator hook), 3f, 3g; a minimal `speaker` filter in
   `search` is in; 3c's full filters and 3h traces come after the MVP.

**Built overnight 29-30 Dec (Claude, unattended; Yash reviews):**

| Step | Status |
|---|---|
| 3a | Built: `raven.retrieval` (BM25 + dense legs, RRF / weighted RRF / fixed split, teaser dedupe), `bench retrieval`. Exp 1: nothing beats `dense` with a CI clear of zero; production is `dense+dedupe` (`retrieval_method`). `docs/experiments/retrieval.md`. |
| 3b | Built: `retrieval.rerank` (gpt-4.1-mini listwise over the top 30, cached). Exp 2: MRR +0.10 over dense (CI clear of zero), $0.00167 a query at 90 words; adopted (`dense+dedupe+rerank`); monologue hit@5 dipped 1.000 -> 0.903. |
| 3d | Built: `search(speaker=)`, `get_exchange`, `get_context`, `get_turns` in `raven.retrieval.tools`, integration-tested on a fixture cut from `YRCwfsryyLg`. **Fixed 30 Dec (retrieval Exp 3):** the speaker filter now searches only that person's tagged chunks, keeps those where they speak >= 30% or >= 15 s, then reranks (it used to filter the top 50 of everyone's chunks after the reranker, with a "more than half" rule, and missed Nikhil's answers on marriage). Agent Exp 4: citation hit 0.925, false abstentions 4 of 80. |
| 3e | Built: LangGraph agent `raven.answers.agent` (plan, act, draft, validate, repair once, abstain), prompts `answer_v2` (agent Exp 3), cost guard $0.01. **Validator written by Yash 31 Dec** (agent Exp 5); quote-only failures keep the claim without the quote (agent Exp 6). With validation on (agent Exp 7), every MVP bar is met and nothing is lost against validation off: citation hit 0.925, quotes verbatim 1.000, attribution 1.000, abstention 1.000, false abstentions 4 of 80. |
| 3f | Built: `bench answers` (citation hit / precision, attribution, quote verbatim, abstention, LLM judge, cost, latency) + 10 unanswerable questions. Results: `docs/experiments/agent.md`. |
| 3g | Built: `raven ask`, `POST /ask`, `GET /ask/stream` (SSE), `/videos`; contract in `docs/api.md`. UI: `web/` (agent B). |
| 3c / 3h | After the MVP. |

## MVP launch (branch `milestones/mvp-launch`, started 31 Dec 2026)

Decided by Yash (31 Dec): after Phase 3, make Raven usable and showable before Phases 4-5. Four
workstreams, in this order:

| # | What | Status / design |
|---|---|---|
| L1 | **Episode briefs at ingestion**: a cited summary and suggested questions per video, so a viewer can skip the 1-4 h episode and ask about what interests them | **Built 31 Dec; first run on 3 episodes in `docs/experiments/briefs.md` (Exp 1-3, ~$0.04 an episode on a first build; `brief_v2` makes questions complement the points; quotes over 30 words are trimmed to whole sentences, stray caption punctuation removed; good enough for the MVP. 1 Jan: section calls and pre-answers run 6 at a time (`brief_parallel`); the first real job's brief took 2 min 20 s one call after another)** (`raven.briefs`, `raven brief build / show`, `episode_briefs` via migration 0009, `VideoDetail.brief`). Sections = chapters, else ~8 min windows; teaser lines left out, the moments it highlights passed to the model as the channel's picks; per section up to 3 points + 2 questions; every point through the citation validator (failing points dropped, V3-only salvaged without the quote, no repair call); one pick call keeps 6 points + 5 questions + a headline; every question is answered once by the agent (dropped if it abstains, cached for when a viewer taps it). Inputs hash (lines + names + prompts + model) marks briefs stale. ~$0.02-0.05 an episode. **Next:** Yash builds briefs for 3 episodes and spot-checks; then the UI shows them (episode page: headline, cited points, question chips). |
| L2 | **Traces** (built 31 Dec) | A `traces` row per question (migration 0010): question, filters, plan, every graph step with its ms and what it decided (searches + hits, evidence read, draft size, verdicts per claim, repair), citations, validation status and issues, model, tokens, cost, latency, status, error, and a salted SHA-256 of the client IP (never the IP; `X-Forwarded-For` only with `TRUST_PROXY`). Written by the API (also on error) and `raven ask`; trace id = `answer_id`. `raven traces list / show / stats` (p50 / p95 latency, cost, issue codes). `questions_since` / `spend_since` are what L3 counts. JSON in Postgres; OpenTelemetry only if it earns its keep. |
| L3 | **Rate limits + live demo** (limits built 1 Jan; deploy next) | **Built:** `raven.limits` + `GET /limits`; 429 / 503 `{detail, retry_at}` + `Retry-After` on `/ask`, `/ask/stream`, `/ingest`; a fully cached answer costs nothing and isn't counted, but an IP at its limit waits for the reset even for those (a question can't be known to be free before it runs); `RATE_LIMITS_ENABLED=false` for local development (tests force it on). **Limits decided (Yash, 1 Jan):** per hashed IP per day, **10 questions** on existing videos and **1 new video**; plus global caps, since an IP limit is easy to dodge (phone hotspot, VPN) and a whole office or college shares one IP: a daily spend cap (default $1, from `traces` + brief costs) and a daily cap on new videos for everyone (default 5, it protects the Mac's time). A question answered entirely from the cache (e.g. a brief's suggested question) costs nothing and does not count. The day resets at midnight IST. Over a limit: HTTP 429 with when it resets; spend cap: 503 "the demo is resting until tomorrow". IP from `X-Forwarded-For` only behind a trusted proxy; hashed with a secret salt, never stored raw. Deploy the query side only (ingestion stays on the Mac: YouTube blocks cloud IPs): hosted Postgres + pgvector loaded from a dump of the demo corpus (including `llm_cache`, so briefs' questions are instant), the API, the web app; CORS for the web origin; secrets server-side. Hosting picked by Yash from a researched shortlist (free tiers vs a few dollars a month). |
| L5 | **Add a video from the UI, with live pipeline progress** (Yash, 31 Dec; queue decided 1 Jan) | Design below ("L5 design"). The hosted site only writes a job row; the Mac's `raven worker` pulls jobs when it is awake, runs the existing pipeline stage by stage and writes progress back; the UI streams that progress. Nothing on the Mac is reachable from outside. |
| L6 | **A video link in the chat** (later) | A deterministic router before the agent: a YouTube link in the question -> already ingested: answer restricted to that video; not yet: start an L5 job, stream its progress in the chat, answer when it is done. No LLM decides this. |
| L4 | **Write-ups** | README (what it does, live link, the architecture graph, how to run), a case study for Medium (the evaluation story: chunker experiments, diarization error, the speaker-filter bug, the validator's before/after), a short LinkedIn post, a 60-90 s demo video script, resume bullets. After the demo is live. |

### L5 design: job queue, home worker, progress (1 Jan 2027)

**Flow.** `POST /ingest {url}` on the hosted API -> a row in `ingest_jobs` -> the worker on the
Mac claims it (`SELECT ... FOR UPDATE SKIP LOCKED`), runs the stages, updates the row after each
one -> the UI reads the row through `GET /ingest/{job}` and an SSE stream.

**Pull, not push: the Mac polls.** The worker makes outbound connections only (the database,
YouTube, OpenAI, Hugging Face). It opens no port, no tunnel and no webhook, so there is nothing
on the Mac for the internet to call. Polling rather than a subscription (Postgres
`LISTEN / NOTIFY`): a sleeping Mac drops a long-lived connection anyway, pooled hosted Postgres
endpoints usually don't support `LISTEN`, and polling picks up whatever queued while the Mac was
asleep with no special case. Interval: 15 s after recent activity, backing off to 2 min when idle
(a serverless database that sleeps when idle shouldn't be kept awake all day for nothing). Up to
2 min of extra wait is nothing next to a diarization that takes many minutes.

**The worker writes straight to the hosted database** (its own `DATABASE_URL` for the worker
process), so a processed video is live on the demo the moment it is done; local development keeps
its own database.

**Job row (`ingest_jobs`).** id, youtube_video_id, client_hash, status (queued / running / done /
failed / rejected), stage, stage_progress (0-1 where a stage can tell, e.g. diarization), message,
error, attempts, per-stage timings (JSONB), created_at, started_at, finished_at, heartbeat_at,
video_id once known. Plus `worker_status` (one row: last_seen_at, version, current job), touched
on every poll, so the UI can say whether the home machine is online.

**Stages** (each is an existing, idempotent pipeline step): check (metadata: public, not live,
English captions, <= 4.5 h, Shorts refused) -> captions + chapters -> audio -> diarize -> name
voices (`auto-name`; unknown stays unknown) -> exchanges + `turns_v2` chunks + embeddings ->
chapters -> brief. A failed stage stores its error and stops; a re-run resumes, because every
step skips what is already done.

**Progress the viewer sees.** A stepper in the current UI style (like the ask stream's stages):
done stages ticked with their time, the running one with its progress, the rest grey. While
queued: queue position and "processing runs on a home machine; it is online / offline (last seen
3 h ago), your video starts when it is back". The job id is in the URL, so the viewer can leave
and come back; the library shows the video as "processing" until done. A running job whose
heartbeat is older than 10 min was interrupted (Mac slept or quit): it goes back to the queue
once, then fails with "interrupted".

**Submitting.** The API parses the link (watch, youtu.be, shorts, embed URLs) down to the 11-char
id and refuses anything else. Already ingested -> the video's page, no job, no count. Already
queued by anyone -> that job. Limits from L3: 1 new video per IP per day, a global daily cap;
rejected links and failures on our side don't count.

**No remote execution on the Mac.** A job carries data, never code:
1. The only field the worker acts on is `youtube_video_id`, checked against
   `^[A-Za-z0-9_-]{11}$` by the API **and again by the worker** before anything happens (a row
   could be written by anyone with database access). The id also names audio files, so the check
   stops path tricks (`../`).
2. The worker builds the YouTube URL itself from the id; the submitted link never reaches
   yt-dlp. yt-dlp runs as a library with fixed options and `allowed_extractors=["youtube"]`;
   no job field chooses a stage, a command, an option, a path or a model.
3. No shell anywhere in the pipeline: no `subprocess`, `os.system` or `shell=True` (a test
   enforces it; ffmpeg is called by yt-dlp's own post-processor with fixed arguments).
4. Separate database roles: the hosted API can insert jobs and read; only the worker's role
   writes content. Worker secrets stay on the Mac. Worst case if the hosted side is compromised:
   someone queues public YouTube videos, within the caps.
5. The worker runs as Yash's normal user, only when he starts it (`raven worker`, `--once`,
   Ctrl-C), and `raven worker --pause` stops claiming jobs.
6. Honest residual risk: a bug in yt-dlp or ffmpeg parsing a hostile media file. Keep both
   updated; for more isolation the worker can later run in a Docker container with only `data/`
   mounted.

**Built in this order:** migration + `raven.jobs` (validate, enqueue with limits, claim, stage
updates, heartbeat, reclaim) -> `raven worker` -> API (`POST /ingest`, `GET /ingest/{job}`, SSE)
-> UI stepper -> L6 (a link in the chat).

**Part 1 built (1 Jan):** migration 0011 (`ingest_jobs`, `worker_status`; a CHECK constraint
on the id and one live job per video), `raven.jobs` (`parse_video_id`, `submit` with the per-IP
and global limits, `claim` with `SKIP LOCKED` that fails a bad id instead of running it,
`start_stage` / `progress` / `finish` / `reject` / `fail`, `reclaim_stale`, `job_view` for the
stepper), `tests/unit/test_no_shell.py` (no subprocess, `os.system`, `shell=`, `eval` or `exec`
anywhere in `src/`). The tests found a real hole: Python's `$` matches before a trailing
newline, so ids are checked with `fullmatch`.

**Part 2 built (1 Jan):** `raven.worker` + `raven worker [--once] [--pause|--resume]` and
`raven jobs add / list / show`. The worker re-checks the id, runs `jobs.STAGES` (a constant) with
the existing pipeline functions limited to the one video, commits after every stage, heartbeats
on a separate connection during long stages (diarization), backs off 30 min after a YouTube
block, and queues its own unfinished jobs again at start-up. The check stage reads the video's
metadata (`YouTubeDataClient.video_details`, 1 quota unit) and rejects private, live, too short,
over 4.5 h and non-English videos before any download. A video from a channel not in the corpus
is accepted: its channel is added with `enabled=False`, which only means `ingest discover` won't
pull the rest of that channel's catalogue (search, the API and briefs ignore the flag).
`fetch_transcripts(video_ids=...)` and `embed_missing_chunks(video_ids=...)` limit those steps to
one video; yt-dlp now loads only its YouTube extractor (`allowed_extractors`). Limits raised
by Yash: videos up to 4.5 h; any channel is accepted (its channel is added with `enabled=False`,
which only stops `ingest discover` following it).

**First real run (1 Jan, `docs/experiments/ingest-jobs.md`):** 12 min 49 s of work for one video,
diarization 76%, brief 18%. pyannote's progress hook now feeds the stepper.

**Part 3 built (1 Jan): the API.** `POST /ingest` (202 queued, 200 already in or already queued,
400 not a video link, 429 over the limit with `Retry-After`), `GET /ingest` (recent),
`GET /ingest/{job}`, `GET /ingest/{job}/events` (SSE: `job` on every change, then `done`; short
sessions per read, ends after 15 min and `EventSource` reconnects). Contract and examples in
`docs/api.md`. **Next:** the UI (an "add a video" box, the stepper page, processing cards in the
library).

**Speaker check (1 Jan, Yash):** MCIfQhwsfpY (a clip with four guests in its description) left
its main guest unknown: no line ties a name to the voice and he has no voice profile yet, so
naming rightly didn't guess. Yash names voices from the UI instead of the CLI, **admin only**
(`ADMIN_TOKEN`, `X-Admin-Token`): anyone else naming voices could poison voice profiles, which
spread a name to every later episode. Built: migration 0012 (`suggested_name`,
`suggestion_reason` on `video_speakers`; `videos.people_mentioned`); `auto-name` stores a guess
for each unknown voice of 20 s or more (an unlinked LLM name, or one extra guess call limited to
names in the metadata); `voice_clip` picks a few seconds of only that voice from its longest turn
(played through YouTube; no audio is kept); `/admin/check`, `GET /admin/videos/{id}/voices`,
`POST /admin/videos/{id}/voices/{label}` (verified, profile, re-tag, brief rebuilt in the
background); `VideoDetail.unnamed_voices`. UI: handoff section 6.

**Less manual naming (1 Jan, Yash):** face recognition is dropped for good (it can't name a face
without a reference either, vision models won't identify people, and it would duplicate voice
profiles); reading on-screen name captions is post-MVP. Built instead: a strong suggestion is
applied as `probable` (a voice-profile match, or a guess with confidence >= 0.8 whose name is
in the title / description / chapters; migration 0013 `suggestion_confidence`); the admin
confirms or rejects probable names at `/admin/review` (one click each); verifying a voice names
the same person's matching voice in other videos (`spread_voice_profiles`). UI: handoff 6b.

### Observability: own traces vs Langfuse (1 Jan 2027)

Our `traces` table stays either way: rate limits and the spend cap read it on every request, in
the same database and transaction, which a hosted observability service can't do. Langfuse adds
what ours doesn't have: a UI with the nested span tree and every prompt / completion, dashboards,
scores and user feedback, LLM-as-judge on live traffic, datasets and prompt versions. Plan: after
the demo is live, an **optional exporter** to Langfuse Cloud's free tier (on only when its keys
are set): agent nodes as spans, each OpenAI call as a generation, bench judge scores as scores.
Not self-hosted (it needs ClickHouse, Redis and S3, more than the whole demo).

**Open for Yash:** the demo corpus (which channels and episodes, ~20-30 English podcast episodes,
diarized and named); the global caps (defaults $1 and 5 new videos a day); hosting budget; a
domain (e.g. a subdomain of `servatom.com`).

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

## Attribution principles (agreed 25 Dec 2026)

Credibility means every quoted word is credited to the person who actually said it.

1. **Words are attributed from the diarized turn they sit in** (label -> person -> attribution
   state), never from a role. Host/guest roles add context (who asked, who answered) only.
2. **Questions are decided per turn from what was said**, by anyone; the host role is a prior.
3. **Leading questions are a separate case**: a claim phrased by the asker and confirmed with a
   short yes is "agreed with the framing", quoting both, never the answerer's own words.
4. **Unknown beats wrong**: a voice, a role or a question below its confidence margin stays
   `unknown` and is shown as such.
5. **Measure before generalizing**: role accuracy, asker accuracy and leading-question recall on
   annotated episodes from several formats (interview, co-hosted, panel, third-party clips,
   compilation), not only Nikhil Kamath's channels.

## UI notes (for Phase 3's minimal UI and Phase 6)

- **Speaker check for flagged voices (Yash, 25 Dec 2026).** When a voice is unnamed, or named
  below the confidence margin, the UI plays a 5-10 s clip of the actual video at a moment where
  only that voice speaks (YouTube embed with start/end). It asks in a modal "who is this?",
  offering the proposed name, the episode's other people, "someone else (type a name)" and
  "not sure". Saving goes through the normal naming path: the label becomes `verified` with
  method `manual`, the person's voice profile updates, and the video's exchanges, `turns_v2`
  chunks and chunk speakers are rebuilt, so one answer fixes every chunk of that voice in that
  episode. "Not sure" keeps it `unknown`.
  - **Pick the clip carefully:** the label's longest turn with no overlapping speech, avoiding
    the first and last second of the turn. Offer a second clip if the first one is unclear.
  - **Keep a record:** store who confirmed it and when, so a wrong manual name can be traced
    and undone.
  - **Spread it:** after a confirmation, re-match that voice in the person's other unnamed
    episodes and flag the new matches instead of naming them silently.

## Design decisions (and why)

| Decision | Why |
|---|---|
| **Ingestion runs on the laptop**, only the query side gets deployed | YouTube blocks most cloud-provider IPs for transcript fetching; a home IP works. Transcript source sits behind an interface so a paid transcript API can be swapped in later. |
| Store **raw caption segments** (`transcripts.segments` JSONB) separately from chunks | Re-chunk with a new strategy without fetching from YouTube again (slow, rate-limited). |
| `transcript_chunks.chunker` column | Several chunking strategies coexist in the DB, so Phase 1 can compare them on the same questions. |
| Full-text search with the `'simple'` config | English stemming/stopwords would mangle romanised Hindi; `simple` = lowercase + split. Revisit if English recall suffers. |
| `text-embedding-3-small`, `vector(1536)`, HNSW cosine index | OpenAI-only stack; handles Hinglish reasonably; the size is frozen in migration 0001. |
| `published_at` only; `claim_context_date` deferred | Extracting "what date is this claim about" reliably is hard; revisit after evals exist. |
| No Celery/Redis in the MVP | `raven ingest` CLI (cron later) is enough for ~10 channels. |
| **Diarization with pyannote, locally; captions stay the text** | OpenAI's only speaker-labelling model (`gpt-4o-transcribe-diarize`) is deprecated and shuts down on 26 Feb 2027, and its replacement documents no speaker labels. pyannote is free, open source and gives voice embeddings for cross-episode matching. Keeping the YouTube captions as the text keeps chunk timestamps and the existing benchmark comparable; diarization only adds "who". |
| **Merge same-speaker turns with gaps <= 1.0 s, at read time** | pyannote cuts a turn at every breath (749 turns for 77 human turns on the first episode). Merging short same-speaker pauses with no one else speaking cut DER from 17.3% to 9.7% (missed speech 14.3% -> 6.6%; confusion stays 1.4%). Raw turns stay stored, so the gap can be re-tuned without re-running pyannote. `docs/experiments/diarization.md`, Exp 1. |
| **Human-annotated episodes are the diarization gold set** (`bench/diarization/<video_id>.json`) | Scores pyannote (DER, per-person coverage and purity) and names that episode's voices as `verified`, which seeds the voice profiles for cross-episode matching. |
| **Audio as 48 kbps, 16 kHz mono MP3** (was FLAC) | YouTube's audio is already lossy, so a lossless copy gained nothing and cost ~3x the disk (~60 vs ~22 MB per hour). 48 kbps keeps speech detail for voice embeddings; lower bitrates risk blurring them. Old `.flac` files still work; `diarize --delete-audio` frees disk after storing turns. |
| **No `linked_chunk_id`; conversation structure is time-anchored and fetched by the agent** | Chunk ids change on every re-chunk and differ per chunker, an answer can span several chunks and follow-ups refer back, so a stored chunk-to-chunk pointer breaks and covers one use case. `exchanges` keyed by (video, time) survive re-chunking and serve every chunker; the Phase 3 agent calls `get_exchange` / `get_context` when it needs the question or surrounding talk. |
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

## Direction: conversation-aware RAG (agreed 19 Dec 2026)

Source: `docs/ideas/conversation_aware_RAG.md`. The aim is answers attributed to a **person and a moment**: who said it, what exactly, when, in what exchange, and whether others agreed. What we have and what it maps to:

| Idea-doc piece | Where Raven stands | Proposed next step |
|---|---|---|
| Topic-based navigation and `topic` filters | Done: chapters on every chunk (Phase 1) | `topics` as a retrieval filter and on answer cards (Phase 3) |
| Timestamp-exact citations | Done: chunk times come from caption segments | Keep; add citation precision to the eval set |
| BM25 + vector, benchmarked separately | `tsvector` column exists; benchmark harness exists | Phase 3: benchmark BM25, dense and hybrid with the golden set |
| Speaker diarization and identity mapping | Phase 2: audio, pyannote turns and voice embeddings, speakers on chunks built | Naming (LLM guess from the intro, voice match across episodes), three attribution states (verified / probable / unknown); faces later |
| Conversation-aware chunks (question + answer, claim + counterclaim) | Pause chunker keeps exchanges whole better than the others | Needs speaker turns; a turn-aware chunker becomes a new entry in the chunking benchmark |
| Claims, stances, agreement | Phase 4 (`chunk_claims` table exists) | Extend claims with speaker + relation (agrees / challenges) |
| Opinion over time, cross-episode | `published_at` on every chunk | Per-speaker claim timeline once claims carry speakers |

## Post-MVP: Hindi / Hinglish (bookmarked 28 Dec 2026)

Decided by Yash: the MVP is English-first; Hindi and Hinglish ingestion is post-MVP. Until then,
new benchmark and annotation episodes are English. What it will need, from what we already know:
the Devanagari caption question below, Hinglish question openers (already in the 2f text rules),
a multilingual reranker (3b), and naming / question-labeler re-checks on Hindi episodes.

Bookmarked episodes for when it starts:
- https://www.youtube.com/watch?v=w-9tTQZm1Zk : mostly English, a few Hindi sentences (a gentle
  first test).
- https://www.youtube.com/watch?v=9jd2F0ghNSw : bookmarked by Yash on 1 Jan 2027 (title and
  language mix not checked yet).
- Yash has more that are mostly Hindi; add them here when the work starts.

## Open questions for Phase 1

- Hinglish captions: Hindi auto-captions are in Devanagari ("NVIDIA" -> "एनवीडिया"), so keyword search won't match Latin-script queries. Keep as-is (current), use YouTube's auto-translated English track, transliterate, or LLM-rewrite entity names? Decide with real samples + the chunking benchmark.
- "Latest *relevant* video" rule: what counts as a real discussion rather than a passing mention (chunk count over a score threshold? share of the video?). Decided in Phase 3 against the eval set.
- Final channel list (5 to 10).
