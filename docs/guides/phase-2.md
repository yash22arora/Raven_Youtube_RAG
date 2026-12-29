# Phase 2: speakers

Plumbing for steps 2a (audio), 2b (diarization) and 2d (speakers on chunks) of the plan in
[docs/PLAN.md](../PLAN.md). Naming from a human reference, turn smoothing and the diarization
benchmark are covered at the end, followed by exchanges and the turn-aware chunker (2e). LLM /
voice-match naming (2c) comes next; this guide gets updated then.

## What diarization is

Diarization answers "who speaks when", without knowing who anyone is. You give it the audio of an
episode and it gives back anonymous turns:

```
0.0 - 12.4   SPEAKER_00
12.1 - 30.0  SPEAKER_01
30.0 - 41.5  SPEAKER_00
```

Turns can overlap (people talk over each other) and leave gaps (silence, music). It also gives one
**voice embedding** per label: a list of numbers describing how that voice sounds. Two embeddings
of the same person are close to each other, which is how a later step can recognise the same
person in another episode.

## Why the captions stay the text

We do not transcribe the audio again. The YouTube captions stay the text, so chunk timestamps and
the chunking benchmark stay comparable with Phase 1, and diarization only adds the "who". The
audio is used for diarization only, which is why it is kept small (48 kbps, 16 kHz, mono MP3 under
`data/audio/`, about 22 MB per hour, gitignored; `diarize --delete-audio` removes each file once
its diarization is stored). `raven.speakers.turns` joins the two: it decides which label goes
with which caption segment, or with which chunk.

## Labels are not names

`SPEAKER_00` means "one voice in THIS episode". In another episode the host may be `SPEAKER_01`.
Turning a label into a person (`Nikhil Kamath`) is the naming step (2c, next). The tables already
support it:

| Table | What it holds |
|---|---|
| `diarizations` | one row per video: the model used and the turns (JSONB) |
| `video_speakers` | one row per (video, label): its voice embedding, speaking seconds, and who it is |
| `people` | named people, with a voice profile for matching across episodes |

Each `video_speakers` row has an **attribution** state:

- `unknown`: nobody assigned yet (every label starts here, and for now stays here)
- `probable`: a name was proposed (by an LLM or a voice match) but nobody confirmed it
- `verified`: confirmed by hand, or by a strong voice match with a confirmed profile

and a `method` (`manual`, `llm`, `voice`) and `confidence` for how the name was found.

**Rule: an unnamed voice is never shown with a name.** `transcript_chunks.speakers` only lists
people whose label has a person AND an attribution other than `unknown`. A label that is not
named is simply left out, it never appears as `SPEAKER_00`. Until naming exists, `speakers` is
empty everywhere; it fills in on the next `raven speakers diarize` (or when chunks are re-made)
after a label gets a name.

## The rules in `turns.py`

Segment labels (for the future turn chunker):

- **G1** a segment gets the label with the most overlap with it (all of that label's turns added up)
- **G2** ties go to the label whose first overlapping turn starts first
- **G3** if the best overlap is under 30% of the segment, it gets no label (music, silence, a miss)

Chunk speakers (what is stored on `transcript_chunks.speakers`):

- **P1** every label that speaks at least 3 seconds inside the chunk (the whole chunk, if it is
  shorter than 3 seconds)
- **P2** most speaking time first; ties go to the label whose first overlapping turn starts first

A small example. Turns: `SPEAKER_00` 0-10 s and 14-30 s, `SPEAKER_01` 10-14 s.

| Question | Answer | Why |
|---|---|---|
| Label of the segment 8-13 s | `SPEAKER_01` | 00 overlaps 2 s, 01 overlaps 3 s (G1) |
| Label of the segment 9-11 s | `SPEAKER_00` | 1 s each, tie: 00's first turn starts earlier (G2) |
| Label of the segment 40-42 s | none | no overlap, under 30% (G3) |
| Speakers of the chunk 5-20 s | `SPEAKER_00`, `SPEAKER_01` | 00: 5 + 6 = 11 s, 01: 4 s; both over 3 s, most time first (P1, P2) |
| Speakers of the chunk 11-13 s | `SPEAKER_01` | the span is 2 s, so a label must cover all 2 s (P1) |

## Running it on the Mac

One-time setup:

```bash
brew install ffmpeg deno          # ffmpeg converts the audio; recent yt-dlp may need deno
uv sync --extra diarize           # pyannote.audio + soundfile (pulls in torch, about 1-2 GB)
uv run alembic upgrade head       # migrations 0005, 0006
```

Then a Hugging Face token, once: create a read token at huggingface.co/settings/tokens, open
huggingface.co/pyannote/speaker-diarization-community-1 and accept the model terms, and put the
token in `.env` as `HF_TOKEN=...`. The model downloads on the first run (a few hundred MB) and
is cached.

Order of the commands (the first three are Phase 1):

```bash
uv run raven channels add @NikhilKamathWTF
uv run raven ingest discover
uv run raven ingest transcripts
uv run raven speakers fetch-audio --limit 3     # yt-dlp, from a home connection; stops on a block
uv run raven speakers diarize --video VIDEO_ID  # pyannote, local; then tags the chunks
uv run raven speakers show                      # labels, speaking time, names
```

`fetch-audio` and `diarize` are idempotent: files already downloaded and videos already
diarized are skipped; `diarize --redo` runs the model again and resets every label to unknown (label ids can change
between runs, so an old name could land on the wrong voice); name the voices again afterwards.

**Time:** roughly 10-20 minutes per hour of audio on Apple silicon (it uses the GPU through
`mps` when available, else the CPU, which is slower). It depends on the machine, so start with
one short episode and time it before queuing a whole channel. Audio is about 60 MB per hour.

## Smoothing, naming from a reference, and the benchmark

**Smoothing.** pyannote cuts a turn at every breath, so its raw turns are far choppier than what a
person hears. When turns are READ (chunk speakers, naming, the benchmark), same-label turns at most
1.0 s apart, with nobody else speaking in the gap, are merged (`merge_turns`, via `video_turns` in
`speakers/pipeline.py`). A chunk that sits inside a short pause therefore still gets the speaker.
Nothing is migrated: `diarizations.turns` and `video_speakers.speaking_seconds` stay raw (real
speech time).

**Human reference.** Annotate an episode (who speaks when, real names) and save it as
`bench/diarization/VIDEO_ID.json` (format: `skills/raven-speakers/references/benchmark.md`).
Then:

```bash
uv run raven speakers name --from-reference bench/diarization/VIDEO_ID.json
# SPEAKER_06 -> Nikhil Kamath (coverage 0.88)
```

Each label is matched to the reference person it agrees with most (`score_diarization`); it gets
that person, attribution `verified`, method `manual`, confidence = the person's coverage. Labels
that match nobody stay unknown. Each person's voice profile is the mean of the normalised
embeddings of all their verified labels across episodes (`voice_samples` = how many), the base for
voice matching later. Chunks are re-tagged at the end.

**Benchmark.** `uv run raven bench diarization` scores raw and merged turns against every reference
whose video is diarized: DER (missed + false alarm + confusion, 0.25 s collar) and, per person,
coverage and purity. Reports go to `bench/results/<timestamp>_diarization.md` / `.json`.

## Exchanges and turns_v1 (2e)

An **exchange** is a host's question and the answer that follows it. They are built from the
smoothed turns with names (`raven.speakers.exchanges`):

- the host is the channel's own person when they speak (e.g. "Nikhil Kamath" on "Nikhil Kamath Clips"),
  otherwise the speaker who most often hands the floor to someone who then talks at length
  (not "most runs": pyannote cuts a long answer at every "right, right", which made the guest
  look like the host on the first real episode)
- a host run of at most 45 s followed by someone else starts an exchange; the answer is everything
  until the host speaks again or a narrator cuts in
- a longer host run is the host explaining, not asking
- interjections of at most 1.5 s ("Hm.", "Right.") do not split a speaker's run
- narrators are not people: never asker or answerer, and no voice profile

**turns_v1** cuts chunks with the same ideas: a speaker change ends a chunk, a short question stays
with the start of its answer, and long answers are split with the pause rules (no overlap). Later
parts of an answer carry `Q (asker): question` in `context`. It is embedded with the chunk, so a
search phrased like the question finds every part, but quotes stay the exact captions. Without a
diarization it uses the plain pause rules.

**Why time-anchored:** chunk ids change on every re-chunk and differ per chunker, and an answer can
span several chunks. `exchanges` rows store only video and times, so they survive re-chunking and
serve every chunker; the Phase 3 agent can look up the question around any chunk's time.

```bash
uv run raven speakers exchanges --show
uv run raven ingest chunk                                # auto: turns_v1 where diarized, else pause_v1
# diarize / name create and refresh a video's turns_v1 chunks on their own
uv run raven speakers rebuild-profiles                   # once, to drop old narrator profiles
uv run raven speakers profiles
```
