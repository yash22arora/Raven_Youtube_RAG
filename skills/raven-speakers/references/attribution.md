# Speakers: tables and attribution

| Table | Holds |
|---|---|
| `diarizations` | one row per video: model, turns (JSONB list of {start, end, label}) |
| `video_speakers` | one row per (video, label): voice embedding, speaking_seconds, person_id, attribution, method, confidence |
| `people` | named people, voice profile (mean embedding) and how many samples built it |
| `transcript_chunks.speakers` | names on each chunk (GIN-indexed), most speaking time first |

Attribution states (from `docs/ideas/conversation_aware_RAG.md`):

- `unknown`: no person (default; never shown as a name)
- `probable`: proposed by an LLM (intro/title) or a voice match, not confirmed
- `verified`: confirmed

`method`: `llm`, `voice`, `manual`. Rules for which speakers a chunk gets: `src/raven/speakers/turns.py`
(G1-G3 for caption lines, P1-P2 for chunks: at least 3 s of speech inside the chunk).

Planned (Phase 2c): LLM name proposals, voice matching across episodes, confirm command. Update
this file and SKILL.md when they land.
