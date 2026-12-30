import { createContext, useCallback, useContext, useMemo, useState } from 'react'

export interface PlayerTarget {
  videoId: string
  start: number
  /** Bumps on every seek, so seeking to the same time twice still fires. */
  nonce: number
  /** False until someone presses play or seeks: shows a poster first. */
  active: boolean
}

interface PlayerCtx {
  target: PlayerTarget | null
  /** Load a video at a time and play it. */
  seek: (videoId: string, start: number) => void
  /** Show a video without playing (poster). */
  show: (videoId: string, start?: number) => void
}

const Ctx = createContext<PlayerCtx | null>(null)

export function PlayerProvider({
  children,
  onSeek,
}: {
  children: React.ReactNode
  /** Called on every seek; handy for tests. */
  onSeek?: (videoId: string, start: number) => void
}) {
  const [target, setTarget] = useState<PlayerTarget | null>(null)

  const seek = useCallback(
    (videoId: string, start: number) => {
      setTarget((t) => ({ videoId, start, nonce: (t?.nonce ?? 0) + 1, active: true }))
      onSeek?.(videoId, start)
    },
    [onSeek],
  )
  const show = useCallback((videoId: string, start = 0) => {
    setTarget((t) => (t ? t : { videoId, start, nonce: 0, active: false }))
  }, [])

  const value = useMemo(() => ({ target, seek, show }), [target, seek, show])
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function usePlayer(): PlayerCtx {
  const v = useContext(Ctx)
  if (!v) return { target: null, seek: () => {}, show: () => {} }
  return v
}
