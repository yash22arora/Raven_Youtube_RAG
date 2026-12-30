import { readSse } from './sse'
import type { AskRequest, StreamEvent, VideoDetail, VideoSummary } from './types'

export const API_URL: string = (import.meta.env.VITE_API_URL ?? 'http://localhost:8000').replace(
  /\/$/,
  '',
)

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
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
  if (!res.ok) throw new ApiError(`Request failed (${res.status})`, res.status)
  await readSse(res, onEvent, signal)
}
