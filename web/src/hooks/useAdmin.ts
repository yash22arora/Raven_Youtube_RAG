import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { fetchVoices, postVoiceName } from '@/api/admin'
import { useAdminToken } from '@/lib/admin'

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
