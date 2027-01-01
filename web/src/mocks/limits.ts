import { http, HttpResponse } from 'msw'
import { API_URL } from '@/api/client'
import type { Limits } from '@/api/types'

const tomorrow = () => {
  const d = new Date()
  d.setHours(24, 0, 0, 0)
  return d.toISOString()
}

const fresh = (): Limits => ({
  enabled: true,
  questions_per_day: 10,
  questions_left: 10,
  new_videos_per_day: 1,
  new_videos_left: 1,
  resting: false,
  resets_at: tomorrow(),
})

/** What is left today. The mock spends it as you ask and add, like the real server. */
export const limitsMock = { state: fresh() }
export const resetMockLimits = () => {
  limitsMock.state = fresh()
}
export const spendQuestion = () => {
  limitsMock.state.questions_left = Math.max(0, limitsMock.state.questions_left - 1)
}
export const spendVideo = () => {
  limitsMock.state.new_videos_left = Math.max(0, limitsMock.state.new_videos_left - 1)
}

/** 429 / 503 as the API sends them: a sentence and when it lifts. */
export const refused = (status: 429 | 503, detail: string) =>
  HttpResponse.json(
    { detail, retry_at: limitsMock.state.resets_at },
    { status, headers: { 'Retry-After': '3600' } },
  )

export const limitsHandlers = [
  http.get(`${API_URL}/limits`, () => HttpResponse.json(limitsMock.state)),
]
