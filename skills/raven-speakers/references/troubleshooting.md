# Speakers troubleshooting

| Symptom | What to do |
|---|---|
| `diarize` prints the `uv sync --extra diarize` message, exit 1 | install the extra; set `HF_TOKEN`; accept the model terms |
| 401/403 / "gated repo" from Hugging Face | token missing/invalid or terms not accepted for speaker-diarization-community-1 |
| `missing_audio=N` | run `speakers fetch-audio` for those videos first |
| fetch-audio exit 2 (blocked) | stop; retry later with `--limit 2` |
| yt-dlp: ffmpeg / JavaScript runtime errors | `brew install ffmpeg deno` |
| far more labels than people | normal for intros/music/clips; tiny labels have little speaking time. If big labels split one person, note it for the naming step |
| pyannote output has no `speaker_diarization` / `speaker_embeddings` | pyannote API changed: fix `PyannoteDiarizer.diarize` in `src/raven/speakers/diarize.py` |
| very slow | check it runs on `mps`; long episodes take 10-20 min per hour of audio |
