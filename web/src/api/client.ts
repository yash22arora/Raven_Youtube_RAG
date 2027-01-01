import { readSse } from './sse'
import type {
  AskRequest,
  IngestJob,
  IngestResponse,
  JobEvent,
  Limits,
  StreamEvent,
  VideoDetail,
  VideoSummary,
} from './types'

export const API_URL: string = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(
  /\/$/,
  '',
)

export class ApiError extends Error {
  status: number
  /** When a limit (429) or the daily budget (503) lifts, as an ISO time. */
  retryAt: string | null
  constructor(message: string, status: number, retryAt: string | null = null) {
    super(message)
    this.status = status
    this.retryAt = retryAt
  }
  /** True for the two "not now" answers: this visitor's limit, or Raven's spent budget. */
  get isLimit() {
    return this.status === 429 || this.status === 503
  }
}

/** 429 / 503 carry `{detail, retry_at}`: a sentence for people and when it lifts. */
async function limitError(res: Response): Promise<ApiError> {
  try {
    const body = (await res.json()) as { detail?: unknown; retry_at?: unknown }
    return new ApiError(
      typeof body.detail === 'string' ? body.detail : `Request failed (${res.status})`,
      res.status,
      typeof body.retry_at === 'string' ? body.retry_at : null,
    )
  } catch {
    return new ApiError(`Request failed (${res.status})`, res.status)
  }
}

async function getJson<T>(path: string): Promise<T> {
  let res: Response
  try {
    res = await fetch(`${API_URL}${path}`)
  } catch {
    throw new ApiError('Could not reach the Raven API. Is the server running?', 0)
  }
  if (!res.ok)
    throw new ApiError(
      res.status === 404 ? 'Not found' : `Request failed (${res.status})`,
      res.status,
    )
  return (await res.json()) as T
}

export const fetchVideos = () => getJson<VideoSummary[]>('/videos')
export const fetchVideo = (id: string) => getJson<VideoDetail>(`/videos/${encodeURIComponent(id)}`)

export function streamUrl(req: AskRequest): string {
  const p = new URLSearchParams({ question: req.question })
  for (const id of req.video_ids ?? []) p.append('video_ids', id)
  if (req.speaker) p.set('speaker', req.speaker)
  return `${API_URL}/ask/stream?${p.toString()}`
}

/** Open the SSE stream for a question. Resolves when the stream ends. */
export async function askStream(
  req: AskRequest,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response
  try {
    res = await fetch(streamUrl(req), { headers: { Accept: 'text/event-stream' }, signal })
  } catch {
    if (signal?.aborted) return
    throw new ApiError('Could not reach the Raven API. Is the server running?', 0)
  }
  if (res.status === 429 || res.status === 503) throw await limitError(res)
  if (!res.ok) throw new ApiError(`Request failed (${res.status})`, res.status)
  await readSse(res, onEvent, signal)
}

export const fetchLimits = () => getJson<Limits>('/limits')
export const fetchJobs = () => getJson<IngestJob[]>('/ingest')
export const fetchJob = (id: string) => getJson<IngestJob>(`/ingest/${encodeURIComponent(id)}`)

/** Queue a video. 400's `detail` is written for people, so it becomes the error message as is. */
export async function postIngest(url: string): Promise<IngestResponse> {
  let res: Response
  try {
    res = await fetch(`${API_URL}/ingest`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
    })
  } catch {
    throw new ApiError('Could not reach the Raven API. Is the server running?', 0)
  }
  // 202 queued, 200 already there, 429 limited: all carry an IngestResponse.
  if (res.ok || res.status === 429) return (await res.json()) as IngestResponse
  if (res.status === 503) throw await limitError(res)
  let detail = `Request failed (${res.status})`
  try {
    const body = (await res.json()) as { detail?: unknown }
    if (typeof body.detail === 'string') detail = body.detail
  } catch {
    /* keep the generic text */
  }
  throw new ApiError(detail, res.status)
}

/** Follow a job's `job` / `done` events. Resolves when the stream ends. */
export async function jobStream(
  jobId: string,
  onEvent: (e: JobEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  let res: Response
  try {
    res = await fetch(`${API_URL}/ingest/${encodeURIComponent(jobId)}/events`, {
      headers: { Accept: 'text/event-stream' },
      signal,
    })
  } catch {
    if (signal?.aborted) return
    throw new ApiError('Could not reach the Raven API. Is the server running?', 0)
  }
  if (!res.ok) throw new ApiError(res.status === 404 ? 'Not found' : 'Request failed', res.status)
  await readSse(res, (e) => onEvent(e as unknown as JobEvent), signal)
}
