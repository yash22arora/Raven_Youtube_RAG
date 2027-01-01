---
name: raven-speakers
description: Run Raven's Phase 2 speaker pipeline: download audio with yt-dlp, diarize with pyannote on the Mac, name speakers from a human-annotated reference, score diarization against it, tag chunks with speaker names, inspect speakers per video, rebuild question/answer exchanges, check voice profiles. Use for podcast/interview videos when asked who speaks when, or before speaker-filtered retrieval.
---

# Raven speakers (Phase 2)

Diarization finds anonymous speakers (`SPEAKER_00`...) and when they speak. The YouTube captions
stay the text; each caption line / chunk gets the speaker(s) whose turns overlap it.

## Prerequisites

`raven-setup` done, including `uv sync --extra diarize`, `brew install ffmpeg deno` and `HF_TOKEN`
(model terms accepted). Run diarizing commands as `uv run --extra diarize ...`: a plain
`uv run` re-syncs the environment and removes pyannote. Videos need a transcript first (`raven-ingest`). Find ids with
`raven-db-queries` (`scripts/q.sh videos nikhil`).

## Steps (one video first, then batches)

```bash
uv run raven speakers fetch-audio --video VIDEO_ID     # audio -> data/audio/VIDEO_ID.mp3 (48 kbps, 16 kHz mono, ~22 MB/h)
uv run --extra diarize raven speakers diarize --video VIDEO_ID   # pyannote turns + voice embeddings; tags chunks
uv run raven speakers show --video VIDEO_ID            # labels, speaking time, who (if named); "non-speech" = credited to nobody (X1)
```

`scripts/diarize_video.sh VIDEO_ID [VIDEO_ID...]` runs the three in order. If an audio download
fails (`raven` itself still exits 0 then) it prints the error and exits 1 before diarizing.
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
voice profile, re-tags the chunks, rebuilds the video's exchanges and re-chunks its existing
`turns_v2` chunks (their boundaries and `Q (<asker>): ...` headers come from the speakers;
`diarize` does the same). No manual `--rechunk` needed.

### Exchanges and voice profiles

```bash
uv run raven speakers exchanges --show            # [--video VIDEO_ID ...] rebuild who asked / who answered
uv run raven speakers profiles                    # is each voice profile consistent? who sounds closest?
uv run raven speakers eval-questions               # 2f: question turns vs gold, rules (free)
uv run raven speakers eval-questions --labeler llm # same with the LLM labeler (cached in data/cache/)
uv run raven speakers exchanges --labeler llm      # exchanges from LLM question labels (anyone asks; llm_cache)
uv run raven bench exchanges [--show]              # stored exchanges vs gold: asker right / wrong / unknown
uv run raven speakers export-turns data/turns      # turns, names, voice embeddings, chapters + llm_cache as JSON
uv run raven speakers eval-naming                  # automatic naming (2f+) leave-one-episode-out vs verified names
uv run raven speakers auto-name [--video ID] [--apply]  # name unknown voices: voice, then title/description (probable)
                                                   # "TO CHECK" lines: no transcript line ties the name to that voice; never written
uv run raven speakers set-name --video ID SPEAKER_04="Tanmay Bhat" ...  # name voices by ear (verified; feeds voice profiles)
                                                   # --same-person: one name on two labels (pyannote split one person by setup)
uv run raven speakers hosts --channel "Nikhil Kamath" --add "Nikhil Kamath" [--co-host]  # 2g host registry (lists it without --add)
uv run raven speakers roles [--video ID]               # 2g: role per voice, shown by `speakers show`
uv run raven speakers embed-clips --spans data/clips/spans.json --out data/clips/vectors.json  # Mac: embed short clips (voice check, measuring)
uv run raven speakers rebuild-profiles            # recompute all profiles (run once after this rule changed)
```

Exchanges are rebuilt automatically by `diarize` (per video) and `name`; run `exchanges` after
changing names or rules any other way. Rules: `src/raven/speakers/exchanges.py`. The host is the
channel's own person when they speak (name inside the channel name), else whoever most often hands
the floor to a long answer. Check `--show`: every `Q` line should read `<host> -> <guest>`; if the
guest appears as the asker, the host rule is wrong for that video.

After a change to the exchange or host rules, refresh both outputs:
`uv run raven speakers exchanges` and `uv run raven ingest chunk --chunker turns_v2 --rechunk`.
Diarizing, naming, or `speakers exchanges` (re)builds `turns_v2` chunks by itself; they bind
the stored exchanges' questions to their answers, whoever asked. So a manual re-chunk is only needed
after a rule change. Retrieval prefers `turns_v2` for diarized videos and `pause_v1` elsewhere
(`raven.ingest.chunking.preferred`).

## Naming voices from the UI (the speaker check)

Voices the pipeline can't name stay `unknown`. `auto-name` also stores a guess for each unknown
voice that speaks at least 20 s (`suggested_name`, `suggestion_reason`; never applied) and the
people the title / description / chapters name (`videos.people_mentioned`). A voice that matches
a saved profile (N1) is suggested by that ("Its voice matches X's saved voice profile"); only the
rest go to the LLM, which is told to judge by what the voice says, never by how long it speaks.
The same holds when the admin opens an older video for the first time. The admin (header
`X-Admin-Token` = `ADMIN_TOKEN`) listens to a clip on the episode page and names the voice:
`verified`, voice profile saved, chunks re-tagged, brief rebuilt. Prefer this over
`speakers set-name`; the CLI is still there for batches.

A strong guess is applied as `probable` without anyone: a voice-profile match, or a guess with
confidence >= 0.8 (`AUTO_PROBABLE_CONFIDENCE`; 1.1 switches it off) whose name is in the title,
description or chapters. Never a name found only in the transcript, never an unlinked one.
Probable names don't feed voice profiles. The admin confirms or rejects them at
`/admin/review`; verifying a voice also names that person's matching voice in other videos
(`spread_voice_profiles`). Contract: `docs/api.md`, "The speaker
check (admin)".

## Rules that matter

- **An unnamed voice is never shown as a name.** Chunks' `speakers` list only people whose label
  has a person AND attribution `probable` or `verified`. Until a video is named (above), `speakers`
  stays empty and `show` prints `unknown`.
- **Narrators have no voice profile.** A name containing "narrator" is a role, not a person:
  profile NULL, `voice_samples` 0, never an asker or answerer.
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
- exchanges: `videos=N exchanges=N`; `--show` lists per video
  `12:30-14:05  Q 12:30-12:41  Nikhil Kamath -> Nikesh Arora` (unnamed voices as `SPEAKER_03`).
  A podcast host should be the asker nearly everywhere.
- profiles: `name samples mean_cosine nearest_other (cosine)`. `mean_cosine` is `-` with one
  sample; a low mean for one person, or a very close `nearest_other`, suggests a wrong name or a
  mixed voice. Narrators are not listed.
- rebuild-profiles: `people_updated=N` (everyone recomputed)
- show: per video, `SPEAKER_00  42:10 speaking  unknown` lines, most speaking time first; a
  2-person podcast should show 2 labels with most of the time (a few short extra labels are normal:
  intros, clips, overlap).

More: `references/benchmark.md` (reference format, metrics), `references/attribution.md` (states,
tables, voice profiles), `references/troubleshooting.md`,
`docs/guides/phase-2.md`.

## Passing transcript to an LLM

Use `raven.speakers.passages.render_passage(segments, labels)`, never a speaker-free blob: one
`[Name] ...` line per speaker run, short cross-talk inline as `(Name: Right.)` with its words
kept, `[unknown]` for unlabelled speech, and a header with the main speaker and everyone's share.

