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
  speakers: VideoSpeaker[]
}

export interface Chapter {
  start: number
  title: string
}

export interface VideoDetail extends VideoSummary {
  chapters: Chapter[]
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
