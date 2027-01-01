// Hand-written from docs/api.md (the contract). Extend only with optional fields.
export type Attribution = 'verified' | 'probable' | 'unknown'

export interface CitationSpeaker {
  name: string
  attribution: Attribution
  role: string | null
}

export interface Citation {
  id: number
  video_id: string
  video_title: string
  channel: string
  start: number
  end: number
  url: string
  timestamp_label: string
  speaker: CitationSpeaker | null
  quote: string | null
  excerpt: string
}

export interface Claim {
  id: number
  text: string
  citation_ids: number[]
}

export interface ValidationIssue {
  claim_id: number
  code: string
  detail: string
}

export interface Validation {
  status: 'passed' | 'repaired' | 'skipped' | 'failed'
  issues: ValidationIssue[]
}

export interface Usage {
  model: string
  input_tokens: number
  output_tokens: number
  cost_usd: number
  latency_ms: number
}

export interface AskResponse {
  answer_id: string
  question: string
  status: 'answered' | 'abstained'
  answer: string
  claims: Claim[]
  citations: Citation[]
  validation: Validation
  usage: Usage
}

export interface VideoSpeaker {
  name: string
  role: string | null
  attribution: Attribution
}

export interface VideoSummary {
  video_id: string
  title: string
  channel: string
  published_at: string
  duration: number
  thumbnail_url: string
  diarized: boolean
  has_brief?: boolean
  speakers: VideoSpeaker[]
}

export interface Chapter {
  start: number
  title: string
}

export interface BriefPoint {
  text: string
  citations: Citation[]
}

export interface SuggestedQuestion {
  question: string
  start: number
  end: number
  url: string
  timestamp_label: string
}

export interface EpisodeBrief {
  headline: string
  points: BriefPoint[]
  questions: SuggestedQuestion[]
  created_at: string
}

export interface VideoDetail extends VideoSummary {
  chapters: Chapter[]
  brief?: EpisodeBrief | null
  /** Voices still unknown that speak enough to ask about (the admin's "Who is this?"). */
  unnamed_voices?: number
  /** Names the pipeline applied on its own that the admin has not confirmed yet. */
  unconfirmed_voices?: number
}

export type JobStatus = 'queued' | 'running' | 'done' | 'failed' | 'rejected'
export type StepState = 'pending' | 'running' | 'done' | 'skipped' | 'failed' | 'rejected'

export interface JobStep {
  name: string
  label: string
  state: StepState
  ms: number | null
  started_at: string | null
}

export interface IngestJob {
  job_id: string
  youtube_video_id: string
  title: string | null
  status: JobStatus
  stage: string | null
  stage_progress: number | null
  message: string | null
  steps: JobStep[]
  queue_position: number | null
  worker_online: boolean
  worker_last_seen: string | null
  video_id: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface IngestResponse {
  outcome: 'queued' | 'existing_job' | 'existing_video' | 'limited'
  youtube_video_id: string
  message: string
  job: IngestJob | null
  retry_at: string | null
}

export type StreamStage = 'planning' | 'searching' | 'reading' | 'drafting' | 'validating' | 'done'

export interface AskRequest {
  question: string
  video_ids?: string[]
  speaker?: string
}

export type StreamEvent =
  | { event: 'status'; data: { stage: StreamStage } }
  | { event: 'answer'; data: { delta: string } }
  | { event: 'citation'; data: Citation }
  | { event: 'done'; data: AskResponse }
  | { event: 'error'; data: { message: string } }

/** Events on GET /ingest/{job_id}/events: the same SSE framing as /ask/stream, other payloads. */
export type JobEvent = { event: 'job' | 'done'; data: IngestJob }

export interface Limits {
  enabled: boolean
  questions_per_day: number
  questions_left: number
  new_videos_per_day: number
  new_videos_left: number
  /** Raven's shared daily budget is spent: no new questions or videos for everyone. */
  resting: boolean
  resets_at: string
}

/** The speaker check (admin only): voices the pipeline left unknown. */
export interface VoiceToCheck {
  label: string
  seconds: number
  /** Of all the speech in the video, 0-1. */
  share: number
  /** A few seconds of only this voice. */
  clip: { start: number; end: number } | null
  suggested_name: string | null
  reason: string | null
}

export interface VoicesView {
  video_id: string
  title: string
  /** Everyone the title, description and chapters name. */
  people: string[]
  /** Already on a voice of this video. */
  named: string[]
  voices: VoiceToCheck[]
  /** Named by the pipeline: confirm or reject. */
  probable?: ProbableVoice[]
}

/** A name applied without a person: Confirm makes it verified, Wrong sends it back to unknown. */
export interface ProbableVoice {
  label: string
  name: string
  /** `voice`: a saved voice profile matched. `llm`: a guess the pipeline was sure of. */
  method: 'voice' | 'llm' | null
  confidence: number | null
  reason: string | null
  seconds: number
  clip: { start: number; end: number } | null
}

export interface ReviewItem extends ProbableVoice {
  video_id: string
  title: string
}

/** Everything waiting for the admin, across episodes. */
export interface Review {
  probable: ReviewItem[]
  unnamed: { video_id: string; title: string; voices: number }[]
}
