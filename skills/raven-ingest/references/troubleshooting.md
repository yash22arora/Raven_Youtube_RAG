# Ingestion troubleshooting

| Symptom | Meaning | What to do |
|---|---|---|
| exit code 2, "YouTube is blocking requests from this IP" | IP flagged (bot check / 429) | stop; retry hours later with `--limit 5`; never add proxies or other work-arounds |
| `discover` finds `new=0 ... skipped_short=N` | newest uploads are Shorts | raise `--max-videos`; discovery pages up to 500 uploads |
| many `unavailable` | captions disabled for those videos | nothing to do; they're skipped |
| `(no chapters)` but YouTube shows chapters | YouTube's automatic chapters, not in the description | `ingest chapters --fetch-missing` |
| quota error from the Data API | daily quota used | wait for the reset (midnight Pacific) |
| semantic chunking is slow / costs money | embeds every caption segment | it's cached; prefer `pause_v1` |
