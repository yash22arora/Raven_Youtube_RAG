---
name: raven-speakers
description: Run Raven's Phase 2 speaker pipeline: download audio with yt-dlp, diarize with pyannote on the Mac, tag chunks with speaker names, inspect speakers per video. Use for podcast/interview videos when asked who speaks when, or before speaker-filtered retrieval.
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
uv run raven speakers fetch-audio --video VIDEO_ID     # audio -> data/audio/VIDEO_ID.<ext>, 16 kHz mono
uv run raven speakers diarize --video VIDEO_ID         # pyannote turns + voice embeddings; tags chunks
uv run raven speakers show --video VIDEO_ID            # labels, speaking time, who (if named)
```

`scripts/diarize_video.sh VIDEO_ID [VIDEO_ID...]` runs the three in order.
Batches: `fetch-audio --limit 5`, then `diarize` with no `--video` (all fetched, not yet diarized).

## Rules that matter

- **An unnamed voice is never shown as a name.** Chunks' `speakers` list only people whose label
  has a person AND attribution `probable` or `verified`. Until naming (step 2c) exists, `speakers`
  stays empty and `show` prints `unknown`.
- `diarize --redo` re-runs pyannote and **resets names** for that video (labels can change
  between runs); naming has to run again.
- Audio downloads hit YouTube: same block rule as captions (exit 2, stop, retry later, small limits).
- Speed: roughly 10-20 min per hour of audio on Apple silicon (GPU `mps` when available).

## Good output

- fetch-audio: `downloaded=N existing=N failed=N`
- diarize: `diarized=N speakers=N missing_audio=N` then `chunks_tagged=N (videos=N)`
- show: per video, `SPEAKER_00  42:10 speaking  unknown` lines, most speaking time first; a
  2-person podcast should show 2 labels with most of the time (a few short extra labels are normal:
  intros, clips, overlap).

More: `references/attribution.md` (states, tables), `references/troubleshooting.md`,
`docs/guides/phase-2.md`.
