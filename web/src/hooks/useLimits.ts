import { useQuery } from '@tanstack/react-query'
import { fetchLimits } from '@/api/client'

/**
 * What is left today. Purely informational: the server enforces the limits, so if this call
 * fails or says `enabled: false` the UI shows nothing and works as before.
 */
export function useLimits() {
  return useQuery({
    queryKey: ['limits'],
    queryFn: fetchLimits,
    staleTime: 30_000,
    retry: false,
    select: (l) => (l.enabled ? l : null),
  })
}
