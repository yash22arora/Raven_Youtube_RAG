# Experiments: adding a video through the job queue (MVP launch L5)

## Run 1: first real job end to end (1 Jan 2027, Yash's Mac, local database)

**Setup:** `raven jobs add` for v4GN1q7HX1Y (a video not in the corpus), then
`uv run --extra diarize raven worker --once`; `raven jobs show` during and after.

| stage | time | share |
|---|---|---|
| check (video metadata) | 0.4 s | 0% |
| captions + chapters | 1.3 s | 0% |
| audio download | 28 s | 4% |
| diarize (pyannote) | 9 min 49 s | 76% |
| name the voices | 5.3 s | 1% |
| exchanges, chunks, embeddings | 5.0 s | 1% |
| chapter topics | 0.2 s | 0% |
| brief | 2 min 20 s | 18% |
| **total** | **12 min 49 s** | |

From submit (20:25:48 UTC) to ready (20:43:36 UTC) was 17 min 48 s; the first ~5 min were the
job waiting in the queue before the worker started.

**What I read from it:**
- **It worked end to end** on the first try: every stage done, `Ready.`, the video id and job
  view right, the worker shown online during the run (its heartbeat kept `worker_last_seen`
  fresh through the 10-minute diarization) and offline afterwards (`--once` had exited).
- **Diarization is three quarters of the time**, and the stepper had nothing to show for it
  (`stage_progress: null` for ten minutes).
- **The brief is the second cost: 2 min 20 s.** Its LLM calls run one after another: one per
  section, the pick, then one full agent run per suggested question.

**Changes:**
- pyannote's progress hook now feeds `stage_progress` (segmentation 0-25%, embeddings
  25-95%), so the stepper can show a bar for diarization. If a pyannote version doesn't take a
  hook, it runs without one as before. To check on the next run.
- Not changed yet: running the brief's section calls and pre-answers in parallel would likely
  cut most of its 2 min 20 s. It needs one database session per thread, so it waits until the
  worker and UI are done.

## Run 2: through the web UI, with parallel brief calls (1 Jan 2027, Yash's Mac)

**Setup:** MCIfQhwsfpY added from the web app's add-a-video box (built by the web agent from the
handoff), run by the worker after `7ff19db` (brief calls 6 at a time). Times from the finished
progress page.

| stage | time |
|---|---|
| check | 2 s |
| captions + chapters | 6 s |
| audio download | 7 s |
| diarize (pyannote) | 2 min 18 s |
| name the voices | 5 s |
| chunks + embeddings | 4 s |
| chapter topics | 35 ms |
| brief | 29 s |
| **total** | **about 3 min 11 s** |

**What I read from it:**
- **The whole flow works from the browser:** submit, live stepper, "Ready", "Open the episode".
- **The brief took 29 s, against 2 min 20 s in Run 1.** Not a clean comparison: a different
  episode, and both lengths unknown here. The shorter diarization (2 min 18 s vs 9 min 49 s)
  suggests this episode is a lot shorter, which alone makes its brief cheaper. To compare fairly:
  the `sections` count in each brief's stats (`raven brief show` prints the brief; the job's
  episode length from `raven jobs show` / the video page), or rebuild Run 1's video with
  `raven brief build --video v4GN1q7HX1Y --redo` (its section prompts are cached now, so that
  would only time the pick and the pre-answers).
