# Schema reference (as of migration 0013)

| Table | Key columns |
|---|---|
| `channels` | id, youtube_channel_id, name, uploads_playlist_id, enabled |
| `videos` | id, youtube_video_id, channel_id, title, description, published_at, duration_seconds, transcript_status (pending/fetched/unavailable/failed), chapters (JSONB), chapters_source (description/youtube/none/NULL), people_mentioned (JSONB: people the title / description / chapters name, for the speaker check; NULL = not worked out) |
| `transcripts` | video_id, language, is_generated, source, segments (JSONB: text, start, duration) |
| `transcript_chunks` | video_id, chunker, chunk_index, text, context (embedded with text, never shown; turns_v1 only, else NULL), start_seconds, end_seconds, token_count, embedding vector(1536), topics text[], speakers text[], text_search tsvector ('simple') |
| `exchanges` | video_id, start_seconds, end_seconds, question_start, question_end, asker, answerers text[], kind (qa / follow_up / leading / challenge), source (host / rules / llm), confidence, created_at; index (video_id, start_seconds); no link to chunks |
| `llm_cache` | (model, prompt_hash) primary key, answer jsonb, created_at: every paid LLM answer (labels, plans, drafts, reranks, briefs) |
| `embedding_cache` | model, text_sha256, embedding |
| `diarizations` | video_id (unique), model, turns (JSONB: start, end, label) |
| `video_speakers` | video_id, label, person_id, attribution (verified/probable/unknown), method (manual/llm/voice), confidence, embedding, speaking_seconds, role (host / guest / ...), role_confidence, role_signal, suggested_name + suggestion_reason + suggestion_confidence (the speaker check's guess; a strong one is also applied as `probable`) |
| `channel_hosts` | (channel_id, person_id) primary key, role (default host), created_at: who hosts a channel (role rules) |
| `people` | name (unique), voice_embedding, voice_samples |
| `chunk_claims` | chunk_id, entity, ticker, stance, topic, claim, evidence_type (Phase 4) |
| `query_logs` | question, parsed_query, retrieved, answer, latency_ms: from 0001, never written; superseded by `traces` |
| `episode_briefs` | video_id primary key, headline, points jsonb (text + rendered citations), questions jsonb (question, start, end, url, timestamp_label), prompt_version, model, inputs_hash (stale when it changes), stats jsonb, cost_usd, created_at |
| `traces` | id = the answer's `answer_id`, created_at, source (api / cli), client_hash (salted SHA-256 of the IP, never the IP), question, video_ids text[], speaker, status (answered / abstained / error), validation_status, model, prompt_version, input_tokens, output_tokens, cost_usd, latency_ms, detail jsonb (plan, steps with ms, citations, issues), error; indexes created_at, (client_hash, created_at) |
| `ingest_jobs` | id, youtube_video_id (CHECK: 11 chars of `A-Za-z0-9_-`), client_hash, status (queued / running / done / failed / rejected), stage, stage_progress, message, error, attempts, stages jsonb ({stage: {ms}}), video_id, worker, created_at, started_at, finished_at, heartbeat_at; at most one queued or running job per video (partial unique index) |
| `worker_status` | name primary key, last_seen_at (online in the UI if within 5 min), version, current_job, paused |

Filter examples: `where topics @> array['Q&A']`, `where speakers @> array['Nikhil Kamath']`
(both GIN-indexed). Update this file with every migration.
