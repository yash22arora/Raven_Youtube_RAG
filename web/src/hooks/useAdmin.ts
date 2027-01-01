import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { fetchReview, fetchVoices, postVoiceName, postVoiceVerdict } from '@/api/admin'
import { useAdminToken } from '@/lib/admin'

/** The brief is rebuilt in the background after a name; it is ready about this long after. */
export const BRIEF_REBUILD_MS = 30_000

const refreshing = new Map<string, ReturnType<typeof setTimeout>>()

/** Look at the episode once more when its rebuilt brief should have landed. */
export function refreshBriefLater(qc: QueryClient, videoId: string) {
  const pending = refreshing.get(videoId)
  if (pending) clearTimeout(pending)
  refreshing.set(
    videoId,
    setTimeout(() => {
      refreshing.delete(videoId)
      void qc.invalidateQueries({ queryKey: ['video', videoId] })
    }, BRIEF_REBUILD_MS),
  )
}

/** True in admin mode. Visitors never are. */
export const useIsAdmin = () => useAdminToken() !== null

/** The voices still to name in one episode. The first open of an older video can take a few seconds. */
export function useVoices(videoId: string | undefined, enabled = true) {
  const admin = useIsAdmin()
  return useQuery({
    queryKey: ['voices', videoId],
    queryFn: () => fetchVoices(videoId!),
    enabled: !!videoId && admin && enabled,
    retry: false,
    staleTime: 0,
    gcTime: 0,
  })
}

export function useNameVoice(videoId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { label: string; name: string; same_person?: boolean }) =>
      postVoiceName(videoId, v.label, { name: v.name, same_person: v.same_person }),
    onSuccess: (view) => {
      qc.setQueryData(['voices', videoId], view)
      // Names changed: the speakers list and the unnamed count follow.
      void qc.invalidateQueries({ queryKey: ['video', videoId] })
      void qc.invalidateQueries({ queryKey: ['videos'] })
    },
  })
}

/** Everything waiting for the admin: names to confirm and episodes with voices to name. */
export function useReview() {
  const admin = useIsAdmin()
  return useQuery({
    queryKey: ['review'],
    queryFn: fetchReview,
    enabled: admin,
    retry: false,
    staleTime: 0,
  })
}

/** Confirm or reject the name the pipeline applied to one voice. */
export function useVoiceVerdict(videoId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { label: string; verdict: 'confirm' | 'reject'; name: string }) =>
      postVoiceVerdict(videoId, v.label, v.verdict),
    onSuccess: (view, v) => {
      qc.setQueryData(['voices', videoId], view)
      void qc.invalidateQueries({ queryKey: ['review'] })
      void qc.invalidateQueries({ queryKey: ['video', videoId] })
      void qc.invalidateQueries({ queryKey: ['videos'] })
      refreshBriefLater(qc, videoId)
      toast.success(
        v.verdict === 'confirm'
          ? `Confirmed ${v.name}. The summary is being rebuilt.`
          : `Marked ${v.name} as wrong. The voice is back under “Who is this?”.`,
      )
    },
  })
}
