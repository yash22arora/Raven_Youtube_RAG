---
name: raven-speakers
description: Run Raven's Phase 2 speaker pipeline: download audio with yt-dlp, diarize with pyannote on the Mac, name speakers from a human-annotated reference, score diarization against it, tag chunks with speaker names, inspect speakers per video. Use for podcast/interview videos when asked who speaks when, or before speaker-filtered retrieval.
---

# Raven speakers (Phase 2)

Diarization finds anonymous speakers (`SPEAKER_00`...) and when they speak. The YouTube captions
stay the text; each caption line / chunk gets the speaker(s) whose turns overlap it.

## Prerequisites

`raven-setup` done, including `uv sync --extra diarize`, `brew install ffmpeg deno` and `HF_TOKEN`
(model terms accepted). Videos need a transcript first (`raven-ingest`). Find ids with
`raven-db-queries` (`scripts/q.sh videos nikhil`).

## Steps (one video first, then batches)

```bash
uv run raven speakers fetch-audio --video VIDEO_ID     # audio -> data/audio/VIDEO_ID.mp3 (48 kbps, 16 kHz mono, ~22 MB/h)
uv run raven speakers diarize --video VIDEO_ID         # pyannote turns + voice embeddings; tags chunks
uv run raven speakers show --video VIDEO_ID            # labels, speaking time, who (if named)
```

`scripts/diarize_video.sh VIDEO_ID [VIDEO_ID...]` runs the three in order.
Batches (bulk): `fetch-audio --limit 5`, then `diarize` with no `--video` (all fetched, not yet
diarized). Add `--delete-audio` to remove each file once its turns are stored; keep the audio
when you may `--redo` (re-downloading is another YouTube request). Older `.flac` downloads still work.

### Name the speakers from a human reference

A person annotates the episode (who speaks when, real names; format and how-to in
`references/benchmark.md`) and saves it as `bench/diarization/VIDEO_ID.json`:

```bash
uv run raven speakers name --from-reference bench/diarization/VIDEO_ID.json   # [--merge-gap 1.0]
uv run raven speakers show --video VIDEO_ID
uv run raven bench diarization                                                 # DER, coverage, purity
```

`scripts/name_from_reference.sh FILE` runs those three. Naming scores the video's smoothed turns
against the reference, maps each label to the person it matches best, stores
`verified` / `manual` with confidence = that person's coverage, rebuilds each touched person's
voice profile, and re-tags the chunks.

## Rules that matter

- **An unnamed voice is never shown as a name.** Chunks' `speakers` list only people whose label
  has a person AND attribution `probable` or `verified`. Until a video is named (above), `speakers`
  stays empty and `show` prints `unknown`.
- **Turns are smoothed when read, not when stored.** pyannote cuts a turn at every breath, so every
  reader (chunk speakers, naming, the benchmark) merges same-speaker turns that are at most
  `--merge-gap` 1.0 s apart with nobody else speaking in between (`video_turns` in
  `speakers/pipeline.py`). `diarizations.turns` and `video_speakers.speaking_seconds` stay raw.
- A label that matches no reference person stays `unknown`; naming again drops its old manual name.
- `diarize --redo` re-runs pyannote and **resets names** for that video (labels can change
  between runs); run `speakers name` again.
- Audio downloads hit YouTube: same block rule as captions (exit 2, stop, retry later, small limits).
- Speed: about 8 min for a 44-min episode on the Mac, including the first model load (GPU `mps` when available).

## Good output

- fetch-audio: `downloaded=N existing=N failed=N`
- diarize: `diarized=N speakers=N missing_audio=N` (+ `audio_deleted=N` with `--delete-audio`) then `chunks_tagged=N (videos=N)`
- name: one line per mapping `SPEAKER_06 -> Nikhil Kamath (coverage 0.88)`, maybe
  `unmapped (left unknown): ...`, then `chunks_tagged=N`. A host/guest label with coverage under
  about 0.7 means a split voice or a bad reference: check with `bench diarization`.
- bench diarization: per video a `raw` and a `merged(1s)` row (DER, missed, false_alarm, confusion,
  turns); merged DER should be clearly lower than raw. Then per person: label, minutes, coverage,
  purity. Videos not diarized yet are listed as `skipped`.
- show: per video, `SPEAKER_00  42:10 speaking  unknown` lines, most speaking time first; a
  2-person podcast should show 2 labels with most of the time (a few short extra labels are normal:
  intros, clips, overlap).

More: `references/benchmark.md` (reference format, metrics), `references/attribution.md` (states,
tables, voice profiles), `references/troubleshooting.md`,
`docs/guides/phase-2.md`.
