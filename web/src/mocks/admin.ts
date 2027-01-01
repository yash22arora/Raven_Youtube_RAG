import { http, HttpResponse } from 'msw'
import { API_URL } from '@/api/client'
import type { VoicesView } from '@/api/types'
import detail from './fixtures/video-detail.json'
import voices from './fixtures/voices.json'

/** In mock mode the admin token is this word. */
export const MOCK_ADMIN_TOKEN = 'letmein'

const fresh = () => structuredClone(voices) as unknown as VoicesView
export const adminMock = { view: fresh() }
export const resetMockAdmin = () => {
  adminMock.view = fresh()
}
/** How many voices of the episode still wait (the public `unnamed_voices`). */
export const unnamedVoices = (videoId: string) =>
  videoId === detail.video_id ? adminMock.view.voices.length : 0

const denied = (req: Request) =>
  req.headers.get('X-Admin-Token') === MOCK_ADMIN_TOKEN
    ? null
    : HttpResponse.json({ detail: 'Wrong or missing admin token.' }, { status: 401 })

export const adminHandlers = [
  http.get(
    `${API_URL}/admin/check`,
    ({ request }) => denied(request) ?? HttpResponse.json({ admin: true }),
  ),

  http.get(
    `${API_URL}/admin/videos/:id/voices`,
    ({ request }) => denied(request) ?? HttpResponse.json(adminMock.view),
  ),

  http.post(`${API_URL}/admin/videos/:id/voices/:label`, async ({ request, params }) => {
    const no = denied(request)
    if (no) return no
    const body = (await request.json()) as { name: string; same_person?: boolean }
    const { view } = adminMock
    if (view.named.includes(body.name) && !body.same_person)
      return HttpResponse.json(
        { detail: `'${body.name}' is already on SPEAKER_00 in ${view.video_id}` },
        { status: 409 },
      )
    view.voices = view.voices.filter((v) => v.label !== params.label)
    if (!view.named.includes(body.name)) view.named = [...view.named, body.name].sort()
    return HttpResponse.json(view)
  }),
]
