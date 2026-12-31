API CONTRACT READY 30 Dec 2026 00:38 (agent A)

# Raven API contract

Shapes live in `src/raven/api/schemas.py` (pydantic); JSON examples of every response are in
`docs/api-examples/` (build mocks from them). Extend only by adding optional fields and note it in
the changelog below.

Run it: `uv run uvicorn raven.api.main:app --reload --port 8000` (Postgres up; `.env` with
`OPENAI_API_KEY`). CORS allows `http://localhost:5173`.

- **Real agent** (default): `/ask` and `/ask/stream` run the LangGraph agent
  (`raven.answers.agent`): about 3-10 s per question, about $0.001-0.002 (gpt-4.1-mini), cached
  per prompt, so asking the same question twice is instant and free. The first request after a
  start also builds the teaser map (1-2 s).
- **Fake agent**: `RAVEN_FAKE_AGENT=1` returns a fixed answer without OpenAI (a CIBIL answer with
  three citations; any question without a "cibil", "credit" or "score" word abstains), so the UI
  works offline. `/videos` always reads the real database.
- Env vars (read from the environment or `.env`): `DATABASE_URL`, `OPENAI_API_KEY`,
  `ANSWER_VALIDATION` (`off` | `on` | `auto`, default `auto`), `ANSWER_MODEL`,
  `RETRIEVAL_METHOD` (default `dense+dedupe`), `ANSWER_MAX_COST_USD` (default 0.01),
  `RAVEN_FAKE_AGENT`.
- `validation.status` is `skipped` until the citation validator (Yash's `TODO`) is implemented,
  then `passed` / `repaired` / `failed`. An `abstained` answer has no claims or citations and
  the text "This isn't discussed in the episodes I have."

## Endpoints

```
POST /ask                {question, video_ids?: [str], speaker?: str}  -> AskResponse
GET  /ask/stream?question=...&video_ids=a&video_ids=b&speaker=...      (server-sent events)
GET  /videos             -> [VideoSummary]
GET  /videos/{video_id}  -> VideoDetail (404 if unknown)
GET  /health             -> {status, db, version}
```

### AskResponse

```
answer_id: str, question: str,
status: "answered" | "abstained",
answer: str                       # markdown, citation markers like [1] [2]
claims: [{id: int, text: str, citation_ids: [int]}]
citations: [{
  id: int, video_id, video_title, channel,
  start: float, end: float, url: str, timestamp_label: str,     # "08:42"
  speaker: {name, attribution: "verified"|"probable"|"unknown", role: str|null} | null,
  quote: str | null,              # exact words, only when the claim quotes
  excerpt: str                    # the cited caption text, speaker-tagged lines
}]
validation: {status: "passed"|"repaired"|"skipped"|"failed", issues: [{claim_id, code, detail}]}
usage: {model, input_tokens, output_tokens, cost_usd, latency_ms}
```

An abstained answer has `claims: []` and `citations: []`. `validation.status = "skipped"` means
the citation validator was not run (it is not implemented yet); show the answer but do not claim
it was verified.

### /ask/stream events

```
event: status   data: {stage: "planning"|"searching"|"reading"|"drafting"|"validating"|"done"}
event: answer   data: {delta: str}        # only AFTER validation (never unvalidated text)
event: citation data: Citation
event: done     data: AskResponse
event: error    data: {message: str}      # then the stream ends
```

Order: `status` events as the agent moves, a final `status: done`, one `answer` event with the
whole text, one `citation` event per citation, then `done` with the full `AskResponse`. See
`docs/api-examples/ask-stream.txt`. Use `fetch` + a stream reader or `EventSource` (GET only).

### Videos

`VideoSummary`: `{video_id, title, channel, published_at (ISO 8601), duration (seconds),
thumbnail_url, diarized, speakers: [{name, role, attribution}]}`. Only named people
(`verified` / `probable`) are listed in `speakers`; an unknown voice never appears. `VideoDetail`
adds `chapters: [{start, title}]` (empty when the video has none) and `brief` (below). Only
videos with a fetched transcript are listed.

`brief` (null until `raven brief build` ran for the video): `{headline, points: [{text,
citations: [Citation]}], questions: [{question, start, end, url, timestamp_label}], created_at}`.
Citations are the same `Citation` objects as in `AskResponse` (speaker credit, quote, excerpt),
each checked by the citation validator when the brief was built. Every suggested question was
answered once by the agent while building, so sending it to `/ask` (with `video_ids: [id]`)
answers it and is served from the LLM cache. `VideoSummary.has_brief` says whether one exists.

### Traces

Every `/ask` and `/ask/stream` question is stored as a trace (`traces` table; see
`raven traces show <answer_id>`): the trace id is the response's `answer_id`, so a bug report
only needs that id. No response field changed. The caller is kept as a salted hash of the IP,
never the IP itself.

## Changelog (additive changes since the contract was published)

- 31 Dec 2026: `VideoDetail.brief` (episode summary + suggested questions) and
  `VideoSummary.has_brief`. Example: `docs/api-examples/video-detail.json`.
- 31 Dec 2026: no contract change; `answer_id` is now also the trace id (`raven traces show`).
