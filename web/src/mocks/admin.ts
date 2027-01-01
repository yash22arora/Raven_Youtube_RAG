import { http, HttpResponse } from 'msw'
import { API_URL } from '@/api/client'
import type { Review, VoicesView } from '@/api/types'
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

/** How many names the pipeline applied that wait to be confirmed (the public `unconfirmed_voices`). */
export const unconfirmedVoices = (videoId: string) =>
  videoId === detail.video_id ? (adminMock.view.probable?.length ?? 0) : 0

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

  http.get(`${API_URL}/admin/review`, ({ request }) => {
    const no = denied(request)
    if (no) return no
    const { view } = adminMock
    const review: Review = {
      probable: (view.probable ?? []).map((p) => ({
        ...p,
        video_id: view.video_id,
        title: view.title,
      })),
      unnamed: view.voices.length
        ? [{ video_id: view.video_id, title: view.title, voices: view.voices.length }]
        : [],
    }
    return HttpResponse.json(review)
  }),

  http.post(`${API_URL}/admin/videos/:id/voices/:label/:verdict`, ({ request, params }) => {
    const no = denied(request)
    if (no) return no
    const { view } = adminMock
    const found = (view.probable ?? []).find((p) => p.label === params.label)
    if (!found)
      return HttpResponse.json(
        { detail: 'this voice has no probable name to confirm' },
        { status: 409 },
      )
    view.probable = (view.probable ?? []).filter((p) => p.label !== params.label)
    if (params.verdict === 'confirm') {
      if (!view.named.includes(found.name)) view.named = [...view.named, found.name].sort()
    } else {
      // Rejected: unknown again, with the old guess offered.
      view.voices = [
        ...view.voices,
        {
          label: found.label,
          seconds: found.seconds,
          share: 0.05,
          clip: found.clip,
          suggested_name: found.name,
          reason: found.reason,
        },
      ]
    }
    return HttpResponse.json(view)
  }),
]
