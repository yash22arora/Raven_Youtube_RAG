---
name: raven-db-queries
description: Look things up in Raven's local Postgres (video ids per channel, transcript/chapter/diarization status, chunk topics and speakers, question/answer exchanges) with ready-made read-only queries. Use when you need YouTube video ids for --video options or want to check pipeline coverage.
---

# Raven database queries

The database runs in Docker (`raven-db`, user/db `raven`). All queries here are **read-only**.

## Use the script

```bash
skills/raven-db-queries/scripts/q.sh videos [channel]     # ids, transcript status, minutes, title
skills/raven-db-queries/scripts/q.sh ready [channel]      # ids with a transcript (ready for audio/diarize)
skills/raven-db-queries/scripts/q.sh coverage             # per channel: transcripts, chapters by source, diarized
skills/raven-db-queries/scripts/q.sh speakers [video_id]  # labels, speaking time, person, attribution
skills/raven-db-queries/scripts/q.sh chunks VIDEO_ID [chunker]  # chunk times, topics, speakers, ctx (has context)
skills/raven-db-queries/scripts/q.sh exchanges VIDEO_ID   # question/answer times, asker, answerers
skills/raven-db-queries/scripts/q.sh sql "select ..."     # anything else
```

`[channel]` is a case-insensitive part of the channel name (e.g. `nikhil`).

## Notes

- A YouTube video id is also the part after `watch?v=` in a video link.
- Table and column reference: `references/schema.md`.
- Never run `update`/`delete` here; changes go through `raven` commands so reports and rules apply.
