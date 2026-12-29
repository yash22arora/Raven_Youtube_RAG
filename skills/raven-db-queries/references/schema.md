# Schema reference (as of migration 0006)

| Table | Key columns |
|---|---|
| `channels` | id, youtube_channel_id, name, uploads_playlist_id, enabled |
| `videos` | id, youtube_video_id, channel_id, title, description, published_at, duration_seconds, transcript_status (pending/fetched/unavailable/failed), chapters (JSONB), chapters_source (description/youtube/none/NULL) |
| `transcripts` | video_id, language, is_generated, source, segments (JSONB: text, start, duration) |
| `transcript_chunks` | video_id, chunker, chunk_index, text, context (embedded with text, never shown; turns_v1 only, else NULL), start_seconds, end_seconds, token_count, embedding vector(1536), topics text[], speakers text[], text_search tsvector ('simple') |
| `exchanges` | video_id, start_seconds, end_seconds, question_start, question_end, asker, answerers text[], kind (qa / follow_up / leading / challenge), source (host / rules / llm), confidence, created_at; index (video_id, start_seconds); no link to chunks |
| `llm_cache` | (model, prompt_hash) primary key, answer jsonb, created_at: every paid LLM answer (question labels) |
| `embedding_cache` | model, text_sha256, embedding |
| `diarizations` | video_id (unique), model, turns (JSONB: start, end, label) |
| `video_speakers` | video_id, label, person_id, attribution (verified/probable/unknown), method (manual/llm/voice), confidence, embedding, speaking_seconds |
| `people` | name (unique), voice_embedding, voice_samples |
| `chunk_claims` | chunk_id, entity, ticker, stance, topic, claim, evidence_type (Phase 4) |
| `query_logs` | question, parsed_query, retrieved, answer, latency_ms |

Filter examples: `where topics @> array['Q&A']`, `where speakers @> array['Nikhil Kamath']`
(both GIN-indexed). Update this file with every migration.
