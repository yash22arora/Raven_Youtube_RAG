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

## Manual naming from a reference (exists)

`raven speakers name --from-reference FILE` (`name_from_reference` in `speakers/pipeline.py`):
each label that maps to a reference person gets `person_id`, attribution `verified`, method
`manual`, confidence = that person's coverage (rounded to 3). Labels that map to nobody go back
to `unknown` (an old manual name is dropped). People are created by exact name.

**Voice profile** (`people.voice_embedding`, `voice_samples`): the mean of the L2-normalised
embeddings of ALL the person's `verified` `video_speakers` rows that have an embedding;
`voice_samples` = how many rows went in. It is recomputed from the rows each time (re-running does
not double count) and is NULL / 0 when no row qualifies. **Roles** (name contains "narrator",
any case) always get NULL / 0: narrators differ per show and their words aren't evidence.
`raven speakers rebuild-profiles` recomputes everyone; `raven speakers profiles` shows, per person,
the mean pairwise cosine of their samples and the closest other person's profile.

**Exchanges** (`exchanges` table): question + answer spans derived from the smoothed turns with
names (raw label when unnamed), keyed by video and time, no link to chunks. Replaced per video
after `diarize`, `name` and `speakers exchanges`.

**Smoothing:** turns are merged (same label, pause at most 1.0 s, nobody else speaking) when read,
never in `diarizations.turns`; `speaking_seconds` comes from the raw turns.

Planned (Phase 2c): LLM name proposals, voice matching across episodes (using the profiles above),
confirm command. Update this file and SKILL.md when they land.
