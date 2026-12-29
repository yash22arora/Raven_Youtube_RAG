# Diarization benchmark and references

A **reference** is one episode annotated by a human: who really speaks when, with real names.
It is used to (1) score pyannote and (2) name its anonymous labels.

## File format

One file per episode in `bench/diarization/VIDEO_ID.json` (committed):

```json
{"schema_version": 1, "video_id": "CoolKWgGMiE", "title": "...", "url": "...",
 "duration": 2630.781, "updated_at": "...",
 "turns": [{"id": "...", "start": 6.247, "end": 29.522, "label": "Nikhil Kamath"}]}
```

Required: `video_id` (YouTube id), `turns` non-empty, each with `start` < `end` (seconds) and
`label` = the person's real name. Everything else is optional. Loader: `speakers/reference.py`.
Optional extras kept by the loader and the tool: `spans` (`[{kind, start, end}]`, kind = teaser /
channel_promo / intro / outro), `notes` (free text) and a per-turn `note` (why a turn was added or moved).

## How to annotate an episode

1. Play the episode with the annotation tool; add one turn per stretch of one person talking
   (breaths and short pauses inside a sentence do not need a new turn).
2. Use the same exact name every time for the same person (names become `people.name`).
   Short interjections that carry an answer, a claim or a question get their own turn ("Phone.",
   "So not change, just continue."); bare backchannels (hmm, okay, interesting) do not. Files
   before 29 Dec 2026 (the Nikhil episodes) predate this rule.
3. Note the teaser, channel promo, intro and outro times; they go in `spans`.
4. Where people talk over each other, overlapping turns are fine. Music, clips and AI narration
   can be their own "person" (e.g. `AI Narrator`); they simply stay unmapped if pyannote misses them.
5. Export the JSON to `bench/diarization/VIDEO_ID.json`. The video must already be diarized for
   scoring or naming to work.

## Running

```bash
uv run raven bench diarization [--reference-dir bench/diarization] [--merge-gap 1.0] [--out bench/results]
```

Per video: `raw` and `merged(1s)` rows with `DER missed false_alarm confusion turns`, then per
person: `name label minutes coverage purity` (merged scores). Writes
`bench/results/<timestamp>_diarization.md` and `.json` (json is gitignored). Videos without a
diarization are listed as skipped. Code: `raven/bench/diarization.py`; scoring rules E1-E4 in
`speakers/evaluate.py`.

## What the numbers mean

Scoring runs on 10 ms frames. A **collar** of 0.25 s on each side of every reference turn boundary
is not scored (humans disagree by a few hundred ms on where a turn starts).

| Metric | Meaning |
|---|---|
| DER | (missed + false alarm + confusion) / reference speech; lower is better |
| missed | reference speech where pyannote has fewer speakers than the human (as a share of speech) |
| false alarm | pyannote speech where the human has fewer speakers (silence, music) |
| confusion | speech given to the wrong person under the best label -> name mapping |
| coverage | share of a person's speech that landed on their matched label (1.0 = nothing lost) |
| purity | share of that label's speech that really is that person (1.0 = no one else mixed in) |

Mapping label -> person is the one-to-one assignment with the most agreeing time. Low coverage with
high purity = pyannote split the person over several labels or missed speech; low purity = two
people merged into one label.

**Why `merged(1s)`:** most "missed speech" in `raw` is pyannote cutting turns at every breath;
merging same-speaker turns at most 1.0 s apart (when read) removes it. Compare the two rows.
