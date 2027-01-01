import { delay, http, HttpResponse } from 'msw'
import { API_URL } from '@/api/client'
import type { AskResponse, VideoDetail, VideoSummary } from '@/api/types'
import answered from './fixtures/ask-answered.json'
import abstained from './fixtures/ask-abstained.json'
import videos from './fixtures/videos.json'
import videoDetail from './fixtures/video-detail.json'
import { adminHandlers, unconfirmedVoices, unnamedVoices } from './admin'
import { ingestHandlers } from './ingest'
import { limitsHandlers, refused, spendQuestion } from './limits'

/** Pause between stream events. Tests set this to 0. */
export const mockConfig = { stageDelayMs: 650 }

const isAnswerable = (q: string) => /cibil|credit|score/i.test(q)

function pick(question: string): AskResponse {
  const base = (isAnswerable(question) ? answered : abstained) as unknown as AskResponse
  return { ...base, question }
}

const sse = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`

export const handlers = [
  ...ingestHandlers,
  ...limitsHandlers,
  ...adminHandlers,

  http.get(`${API_URL}/health`, () =>
    HttpResponse.json({ status: 'ok', db: 'mock', version: 'mock' }),
  ),

  http.get(`${API_URL}/videos`, async () => {
    await delay(mockConfig.stageDelayMs ? 450 : 0)
    return HttpResponse.json(videos as unknown as VideoSummary[])
  }),

  http.get(`${API_URL}/videos/:id`, async ({ params }) => {
    await delay(mockConfig.stageDelayMs ? 300 : 0)
    const found = (videos as unknown as VideoSummary[]).find((v) => v.video_id === params.id)
    if (!found) return HttpResponse.json({ detail: 'not found' }, { status: 404 })
    const detail = videoDetail as unknown as VideoDetail
    return HttpResponse.json({
      ...(detail.video_id === found.video_id ? detail : { ...found, chapters: [] }),
      unnamed_voices: unnamedVoices(found.video_id),
      unconfirmed_voices: unconfirmedVoices(found.video_id),
    })
  }),

  http.post(`${API_URL}/ask`, async ({ request }) => {
    const body = (await request.json()) as { question: string }
    return HttpResponse.json(pick(body.question))
  }),

  http.get(`${API_URL}/ask/stream`, ({ request }) => {
    const question = new URL(request.url).searchParams.get('question') ?? ''
    // Words in the question pick a scenario, like the add-a-video box does.
    if (/\blimit\b/i.test(question))
      return refused(429, 'You have used your 10 questions for today.')
    if (/\bresting\b/i.test(question))
      return refused(503, "Raven has used today's budget and is resting.")
    spendQuestion()
    if (/\bfail\b|error/i.test(question)) {
      return new HttpResponse(sse('error', { message: 'The mock agent failed on purpose.' }), {
        headers: { 'Content-Type': 'text/event-stream' },
      })
    }
    const final = pick(question)
    const enc = new TextEncoder()
    const stages = ['planning', 'searching', 'reading', 'drafting', 'validating', 'done']
    const stream = new ReadableStream<Uint8Array>({
      async start(controller) {
        const wait = () => new Promise((r) => setTimeout(r, mockConfig.stageDelayMs))
        const send = (event: string, data: unknown) =>
          controller.enqueue(enc.encode(sse(event, data)))
        for (const stage of stages) {
          send('status', { stage })
          await wait()
        }
        send('answer', { delta: final.answer })
        for (const c of final.citations) {
          send('citation', c)
          if (mockConfig.stageDelayMs) await new Promise((r) => setTimeout(r, 120))
        }
        send('done', final)
        controller.close()
      },
    })
    return new HttpResponse(stream, {
      headers: { 'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache' },
    })
  }),
]
