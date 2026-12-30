import { Play } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { formatTimestamp } from '@/api/format'
import { Skeleton } from '@/components/ui/skeleton'
import { usePlayer } from '@/lib/player'

interface Props {
  title?: string
  thumbnailUrl?: string
  /** Chapter heading shown under the video. */
  chapterTitle?: string | null
}

/**
 * Thin YouTube embed. The first seek loads the iframe at that time; later seeks
 * go through the iframe's postMessage API, so no script is loaded from YouTube.
 */
export function YouTubePlayer({ title, thumbnailUrl, chapterTitle }: Props) {
  const { target, seek } = usePlayer()
  const frame = useRef<HTMLIFrameElement>(null)
  const [src, setSrc] = useState<string | null>(null)
  const [imgFailed, setImgFailed] = useState(false)
  const loadedVideo = useRef<string | null>(null)
  const lastNonce = useRef(0)

  const videoId = target?.videoId ?? null
  const active = target?.active ?? false
  const nonce = target?.nonce ?? 0
  const start = target?.start ?? 0

  useEffect(() => {
    if (!videoId || !active || nonce === lastNonce.current) return
    lastNonce.current = nonce
    if (loadedVideo.current === videoId && frame.current?.contentWindow) {
      frame.current.contentWindow.postMessage(
        JSON.stringify({ event: 'command', func: 'seekTo', args: [start, true] }),
        '*',
      )
      frame.current.contentWindow.postMessage(
        JSON.stringify({ event: 'command', func: 'playVideo', args: [] }),
        '*',
      )
      return
    }
    loadedVideo.current = videoId
    // Setting the iframe URL is a response to an external seek request.
    setSrc(
      `https://www.youtube-nocookie.com/embed/${videoId}?start=${Math.floor(start)}&autoplay=1&enablejsapi=1&rel=0&modestbranding=1&playsinline=1`,
    )
  }, [videoId, active, nonce, start])

  const poster = thumbnailUrl ?? (videoId ? `https://i.ytimg.com/vi/${videoId}/hqdefault.jpg` : '')

  return (
    <figure>
      <div className="bg-muted relative aspect-video overflow-hidden rounded-xl border">
        {src && active ? (
          <iframe
            ref={frame}
            src={src}
            title={title ?? 'YouTube video player'}
            className="absolute inset-0 size-full"
            allow="autoplay; encrypted-media; picture-in-picture; fullscreen"
            referrerPolicy="strict-origin-when-cross-origin"
            allowFullScreen
          />
        ) : videoId ? (
          <button
            type="button"
            onClick={() => seek(videoId, start)}
            className="group focus-visible:ring-ring absolute inset-0 flex items-center justify-center focus-visible:ring-[3px] focus-visible:outline-none"
            aria-label={`Play ${title ?? 'video'} from ${formatTimestamp(start)}`}
          >
            {poster && !imgFailed ? (
              <img
                src={poster}
                alt=""
                onError={() => setImgFailed(true)}
                className="absolute inset-0 size-full object-cover opacity-90 transition-opacity group-hover:opacity-100"
              />
            ) : (
              <Skeleton className="absolute inset-0 rounded-none" />
            )}
            <span className="bg-background/90 text-foreground relative flex size-14 items-center justify-center rounded-full shadow-sm backdrop-blur transition-transform group-hover:scale-105">
              <Play className="ml-0.5 size-6 fill-current" aria-hidden />
            </span>
          </button>
        ) : (
          <Skeleton className="absolute inset-0 rounded-none" />
        )}
      </div>
      {(title || chapterTitle) && (
        <figcaption className="mt-3 space-y-0.5">
          {chapterTitle && <p className="text-primary text-xs font-medium">{chapterTitle}</p>}
          {title && <p className="text-muted-foreground line-clamp-2 text-sm">{title}</p>}
        </figcaption>
      )}
    </figure>
  )
}
