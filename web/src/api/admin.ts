import { toast } from 'sonner'
import { getAdminToken, setAdminToken } from '@/lib/admin'
import { API_URL, ApiError } from './client'
import type { Review, VoicesView } from './types'

/** Calls under `/admin` are the only ones that carry the token. */
async function adminFetch<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  const t = token ?? getAdminToken()
  let res: Response
  try {
    res = await fetch(`${API_URL}/admin${path}`, {
      ...init,
      headers: {
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        'X-Admin-Token': t ?? '',
      },
    })
  } catch {
    throw new ApiError('Could not reach the Raven API. Is the server running?', 0)
  }
  if (res.ok) return (await res.json()) as T
  let detail = `Request failed (${res.status})`
  try {
    const body = (await res.json()) as { detail?: unknown }
    if (typeof body.detail === 'string') detail = body.detail
  } catch {
    /* keep the generic text */
  }
  // A token that used to work and now doesn't: leave admin mode and say so.
  if (res.status === 401 && token === undefined && t) {
    setAdminToken(null)
    toast.error('The admin token was rejected, so admin mode is off.')
  }
  throw new ApiError(detail, res.status)
}

/** 200 means the token is right. */
export const checkAdminToken = (token: string) => adminFetch<{ admin: true }>('/check', {}, token)

export const fetchVoices = (videoId: string) =>
  adminFetch<VoicesView>(`/videos/${encodeURIComponent(videoId)}/voices`)

export const postVoiceName = (
  videoId: string,
  label: string,
  body: { name: string; same_person?: boolean },
) =>
  adminFetch<VoicesView>(
    `/videos/${encodeURIComponent(videoId)}/voices/${encodeURIComponent(label)}`,
    { method: 'POST', body: JSON.stringify(body) },
  )

export const fetchReview = () => adminFetch<Review>('/review')

/** The probable name is right (verified) or wrong (back to unknown). Both return the new view. */
export const postVoiceVerdict = (videoId: string, label: string, verdict: 'confirm' | 'reject') =>
  adminFetch<VoicesView>(
    `/videos/${encodeURIComponent(videoId)}/voices/${encodeURIComponent(label)}/${verdict}`,
    { method: 'POST' },
  )
