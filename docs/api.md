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
POST /ingest             {url}  -> IngestResponse  (202 queued | 200 already in / already queued
                                                    | 400 not a YouTube video link | 429 limit)
GET  /ingest             -> [IngestJob]  (queued / running, plus ones that ended in the last 24 h)
GET  /ingest/{job_id}    -> IngestJob (404 if unknown)
GET  /ingest/{job_id}/events                                          (server-sent events)
GET  /limits             -> {enabled, questions_per_day, questions_left, new_videos_per_day,
                             new_videos_left, resting, resets_at}

Admin only (header X-Admin-Token; 401 wrong / missing, 503 when the server has no ADMIN_TOKEN):
GET  /admin/check                              -> {admin: true}
GET  /admin/videos/{video_id}/voices           -> VoicesView
POST /admin/videos/{video_id}/voices/{label}   {name, same_person?: bool} -> VoicesView
                                               (400 bad label, 409 name already on a voice)
POST /admin/videos/{video_id}/voices/{label}/confirm   -> VoicesView (409: no probable name)
POST /admin/videos/{video_id}/voices/{label}/reject    -> VoicesView
GET  /admin/review                             -> Review (everything waiting, all videos)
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

### Add a video (`/ingest`)

The hosted API only queues the video; the home worker runs it and writes progress to the job,
which the API reads back. Examples: `docs/api-examples/ingest-queued.json`,
`ingest-job-running.json`, `ingest-limited.json`, `ingest-stream.txt`.

```
IngestResponse {outcome: "queued"|"existing_job"|"existing_video"|"limited",
                youtube_video_id, message, job: IngestJob | null, retry_at: ISO | null}
IngestJob      {job_id, youtube_video_id, title | null, status: "queued"|"running"|"done"|
                "failed"|"rejected", stage | null, stage_progress: 0-1 | null, message | null,
                steps: [{name, label, state: "pending"|"running"|"done"|"skipped"|"failed"|
                "rejected", ms | null, started_at | null}], queue_position | null,
                worker_online: bool, worker_last_seen | null, video_id | null, created_at,
                started_at | null, finished_at | null}
```

- **Outcomes:** `existing_video` -> open `/videos/{youtube_video_id}` (no job, no count);
  `existing_job` -> follow that job; `limited` -> show `message` and when it resets (`retry_at`,
  also a `Retry-After` header). 400's `detail` is a sentence to show as is.
- **Limits:** 1 new video per IP per day and a daily cap for everyone (default 5); rejected
  videos and failures on our side don't count; the day resets at midnight IST.
- **Steps** always come in this order: check, captions, audio, diarize, name, chunks, topics,
  brief. `stage_progress` is set while diarizing (the long one: about 10 min in the first real
  run); otherwise null, show a spinner. `skipped` = work already there (a resumed job).
- **Elapsed time:** `ms` is set once a step is done; the running step carries `started_at` instead
  (ISO time), so the page can count up ("4:12") while diarization runs.
- **While queued:** show `queue_position` and whether the home machine is online
  (`worker_online`, `worker_last_seen`); processing only happens while it is awake.
- **Rejected** (`message` says why: private, live, too short, over 4.5 h, not English, no
  captions) vs **failed** (our side; `message` is generic).
- **`/ingest/{job_id}/events`:** `job` with the IngestJob whenever it changes (the server reads
  it every 2 s), then `done` with the final IngestJob once status is done, failed or rejected.
  The stream ends by itself after 15 min; `EventSource` reconnects, so a long job just keeps
  streaming. Put the job id in the page URL so a viewer can leave and come back.

### Rate limits

Per IP per day: **10 questions** that cost money (an answer served entirely from the caches, such
as a brief's suggested question, is free and doesn't count) and **1 new video**. For everyone
together: 5 new videos a day and a **$1 daily budget**. The day resets at midnight IST.

- Over this visitor's limit: **429** `{detail, retry_at}` + a `Retry-After` header (seconds), on
  `POST /ask`, `GET /ask/stream` (a JSON response instead of a stream) and `POST /ingest`
  (which answers `IngestResponse` with `outcome: "limited"` for the video limits).
- Budget spent: **503** `{detail, retry_at}` on `/ask`, `/ask/stream` and a *new* video on
  `/ingest` ("Raven ... is resting"). Videos already in Raven still open (`existing_video`).
- `detail` is a sentence to show as is; show `retry_at` in the viewer's local time.
- `GET /limits` tells the UI what's left, to show quietly (e.g. "7 questions left today") and to
  disable the add-a-video box when `new_videos_left` is 0. `enabled: false` means no limits
  (local development, `RATE_LIMITS_ENABLED=false`).

### The speaker check (admin)

Voices the pipeline couldn't name stay "unknown" (a wrong name is worse than none). The admin
listens to a short clip and names them from the UI. `VideoDetail.unnamed_voices` (public) is how
many voices are still waiting, so the episode page knows when to offer "Who is this?".

```
VoicesView    {video_id, title, people: [str], named: [str], voices: [VoiceToCheck],
               probable: [ProbableVoice]}
VoiceToCheck  {label: "SPEAKER_00", seconds, share: 0-1, clip: {start, end} | null,
               suggested_name | null, reason | null}
ProbableVoice {label, name, method: "voice"|"llm", confidence: 0-1, reason | null, seconds,
               clip: {start, end} | null}
Review        {probable: [ProbableVoice + {video_id, title}],
               unnamed: [{video_id, title, voices: int}]}
```

- **Applied without you ("probable"):** a voice matching a saved voice profile, or a guess the
  pipeline is sure of (confidence >= 0.8, `AUTO_PROBABLE_CONFIDENCE`) whose name is in the title,
  description or chapters, is named `probable` straight away. It shows publicly as a probable
  name (like any probable name today) and never feeds a voice profile. It is listed in
  `probable` for you: **confirm** (-> verified, the voice profile is saved) or **reject** (-> back
  to unknown; the name stays offered as `suggested_name`, no longer applied). Both rebuild the
  brief. `VideoDetail.unconfirmed_voices` (public) counts them, for an admin "Confirm names".
- **Verify once, named everywhere:** naming or confirming a voice saves that person's voice
  profile and names clearly matching unknown voices in other videos (`probable`, method voice);
  their briefs are rebuilt too.
- **`GET /admin/review`** is the one place to work through: every probable name across videos
  (newest first) and the videos that still have voices to name.

- `voices`: unknown voices that speak at least 20 s, longest first. `clip` is a few seconds of
  only that voice: play it with the YouTube player (`start` / `end` in seconds); the audio itself
  isn't kept.
- `suggested_name` + `reason`: the pipeline's best guess, for the admin to confirm or correct
  (a voice matching a saved profile first, else the LLM from what the voice says, not how long).
  Never shown to the public, never used in answers. `people`: everyone the title, description
  and chapters name (the other choices); `named`: people already on a voice of this video.
- The first open of an older video works the guesses out (one LLM call, a few seconds).
- `POST` names the voice `verified`: the person's voice profile is saved (so later videos name
  them automatically), chunks and exchanges are re-tagged, and the episode's brief is rebuilt in
  the background (about half a minute). It returns the new VoicesView. A name already on
  another voice is a 409; if pyannote split one person into two voices, send it again with
  `same_person: true`. "Not sure" = don't send anything.

### Traces

Every `/ask` and `/ask/stream` question is stored as a trace (`traces` table; see
`raven traces show <answer_id>`): the trace id is the response's `answer_id`, so a bug report
only needs that id. No response field changed. The caller is kept as a salted hash of the IP,
never the IP itself.

## Changelog (additive changes since the contract was published)

- 31 Dec 2026: `VideoDetail.brief` (episode summary + suggested questions) and
  `VideoSummary.has_brief`. Example: `docs/api-examples/video-detail.json`.
- 31 Dec 2026: no contract change; `answer_id` is now also the trace id (`raven traces show`).
- 1 Jan 2027: `POST /ingest`, `GET /ingest`, `GET /ingest/{job_id}`, `GET /ingest/{job_id}/events`
  (add a video, with live pipeline progress); `started_at` on the job and on the running step.
- 1 Jan 2027: rate limits: 429 / 503 `{detail, retry_at}` on `/ask`, `/ask/stream`, `/ingest`;
  `GET /limits`.
- 1 Jan 2027: the speaker check: `/admin/...` (X-Admin-Token) and `VideoDetail.unnamed_voices`.
- 1 Jan 2027: probable names from strong guesses; `/admin/.../confirm`, `/reject`, `/admin/review`;
  `VideoDetail.unconfirmed_voices`; `VoicesView.probable`.
