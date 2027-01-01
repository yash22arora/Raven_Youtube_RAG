import { delay, http, HttpResponse } from 'msw'
import { API_URL } from '@/api/client'
import type { IngestJob, IngestResponse, JobStep, VideoSummary } from '@/api/types'
import { refused, spendVideo } from './limits'
import limited from './fixtures/ingest-limited.json'
import queued from './fixtures/ingest-queued.json'
import videos from './fixtures/videos.json'

/** How long each mock stage takes (ms) and how often the stream speaks. Tests shrink both. */
export const ingestMock = { speed: 1, tickMs: 1000 }

const STAGES: [name: string, label: string, ms: number][] = [
  ['check', 'Checking the video', 700],
  ['captions', 'Captions and chapters', 1200],
  ['audio', 'Downloading the audio', 2000],
  ['diarize', 'Finding who speaks when', 9000],
  ['name', 'Naming the voices', 1200],
  ['chunks', 'Chunks and embeddings', 1800],
  ['topics', 'Chapter topics', 600],
  ['brief', 'Episode summary', 2500],
]
const QUEUE_MS = 2500

/** Words in the pasted link pick a scenario, so every state can be seen without a backend. */
type Scenario = 'normal' | 'offline' | 'reject'
type MockJob = { created: number; scenario: Scenario; youtubeId: string }

// Kept in sessionStorage so a page reload does not lose the demo job (the mock lives in the tab).
const KEY = 'raven-mock-jobs'
const load = (): [string, MockJob][] => {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) ?? '[]') as [string, MockJob][]
  } catch {
    return []
  }
}
const jobs = new Map<string, MockJob>(load())
const save = () => {
  try {
    sessionStorage.setItem(KEY, JSON.stringify([...jobs]))
  } catch {
    /* private mode: the demo job just will not survive a reload */
  }
}

const youtubeId = (url: string) =>
  /(?:v=|youtu\.be\/|^)([A-Za-z0-9_-]{11})(?:[?&#/]|$)/.exec(url.trim())?.[1] ?? null

export function resetMockJobs() {
  jobs.clear()
  save()
}

/** The job as it looks `now`, derived from how long ago it was created. */
export function jobView(jobId: string, now = Date.now()): IngestJob | null {
  const j = jobs.get(jobId)
  if (!j) return null
  const base = (queued as unknown as IngestResponse).job!
  const t = ((now - j.created) * ingestMock.speed) | 0
  const common = {
    ...base,
    job_id: jobId,
    youtube_video_id: j.youtubeId,
    created_at: new Date(j.created).toISOString(),
    worker_last_seen:
      j.scenario === 'offline' ? new Date(j.created - 25 * 60_000).toISOString() : null,
  }
  const pending = (): JobStep[] =>
    STAGES.map(([name, label]) => ({ name, label, state: 'pending', ms: null, started_at: null }))

  if (j.scenario === 'offline' || t < QUEUE_MS) {
    return {
      ...common,
      status: 'queued',
      steps: pending(),
      queue_position: 1,
      worker_online: j.scenario !== 'offline',
    }
  }
  let at = t - QUEUE_MS
  const steps: JobStep[] = []
  let title: string | null = null
  for (const [i, [name, label, ms]] of STAGES.entries()) {
    const real = ms
    if (j.scenario === 'reject' && i === 0 && at >= real) {
      steps.push({ name, label, state: 'rejected', ms: null, started_at: null })
      steps.push(...pending().slice(1))
      return {
        ...common,
        status: 'rejected',
        stage: name,
        message: 'This video is a live stream. Raven only takes finished videos.',
        steps,
        queue_position: null,
        worker_online: true,
        started_at: new Date(j.created + QUEUE_MS).toISOString(),
        finished_at: new Date(now).toISOString(),
      }
    }
    if (at >= real) {
      steps.push({ name, label, state: 'done', ms: real, started_at: null })
      at -= real
      if (i === 0) title = 'An example episode, added from the mock API'
      continue
    }
    steps.push({
      name,
      label,
      state: 'running',
      ms: null,
      started_at: new Date(now - at / ingestMock.speed).toISOString(),
    })
    steps.push(...pending().slice(i + 1))
    const running = name === 'diarize'
    return {
      ...common,
      title,
      status: 'running',
      stage: name,
      stage_progress: running ? Math.min(0.99, at / real) : null,
      message: running
        ? 'The slow part: pyannote is speed-listening to the whole episode, far faster than any human could.'
        : null,
      steps,
      queue_position: null,
      worker_online: true,
      started_at: new Date(j.created + QUEUE_MS).toISOString(),
    }
  }
  return {
    ...common,
    title: 'An example episode, added from the mock API',
    status: 'done',
    stage: 'brief',
    message: 'Ready.',
    steps,
    queue_position: null,
    worker_online: true,
    video_id: 'YRCwfsryyLg',
    started_at: new Date(j.created + QUEUE_MS).toISOString(),
    finished_at: new Date(now).toISOString(),
  }
}

const sse = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`
const ended = (j: IngestJob) =>
  j.status === 'done' || j.status === 'failed' || j.status === 'rejected'

export const ingestHandlers = [
  http.post(`${API_URL}/ingest`, async ({ request }) => {
    await delay(ingestMock.tickMs ? 400 : 0)
    const { url } = (await request.json()) as { url: string }
    if (/shorts\//.test(url))
      return HttpResponse.json(
        { detail: "Shorts aren't supported. Paste a link to a full video." },
        { status: 400 },
      )
    const yt = youtubeId(url)
    if (!yt)
      return HttpResponse.json({ detail: 'That is not a YouTube video link.' }, { status: 400 })
    if (/resting/i.test(url)) return refused(503, "Raven has used today's budget and is resting.")
    if (/limit/i.test(url))
      return HttpResponse.json(limited as unknown as IngestResponse, { status: 429 })
    if ((videos as unknown as VideoSummary[]).some((v) => v.video_id === yt))
      return HttpResponse.json({
        outcome: 'existing_video',
        youtube_video_id: yt,
        message: 'Already in Raven.',
        job: null,
        retry_at: null,
      } satisfies IngestResponse)
    const existing = jobs.get(yt)
    if (!existing)
      jobs.set(yt, {
        created: Date.now(),
        youtubeId: yt,
        scenario: /offline/i.test(url) ? 'offline' : /reject|live/i.test(url) ? 'reject' : 'normal',
      })
    save()
    if (!existing) spendVideo()
    return HttpResponse.json(
      {
        outcome: existing ? 'existing_job' : 'queued',
        youtube_video_id: yt,
        message: existing ? 'Already queued.' : 'Queued.',
        job: jobView(yt),
        retry_at: null,
      } satisfies IngestResponse,
      { status: existing ? 200 : 202 },
    )
  }),

  http.get(`${API_URL}/ingest`, () => {
    const list = [...jobs.keys()].map((id) => jobView(id)!)
    return HttpResponse.json(list)
  }),

  http.get(`${API_URL}/ingest/:id`, ({ params }) => {
    const view = jobView(String(params.id))
    return view ? HttpResponse.json(view) : HttpResponse.json({ detail: 'no job' }, { status: 404 })
  }),

  http.get(`${API_URL}/ingest/:id/events`, ({ params }) => {
    const id = String(params.id)
    if (!jobView(id)) return HttpResponse.json({ detail: 'no job' }, { status: 404 })
    const enc = new TextEncoder()
    let timer: ReturnType<typeof setInterval> | undefined
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        const tick = () => {
          const view = jobView(id)
          if (!view) return
          controller.enqueue(enc.encode(sse('job', view)))
          if (ended(view)) {
            controller.enqueue(enc.encode(sse('done', view)))
            clearInterval(timer)
            controller.close()
          }
        }
        tick()
        timer = setInterval(tick, ingestMock.tickMs || 10)
      },
      cancel() {
        clearInterval(timer)
      },
    })
    return new HttpResponse(stream, {
      headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' },
    })
  }),
]
