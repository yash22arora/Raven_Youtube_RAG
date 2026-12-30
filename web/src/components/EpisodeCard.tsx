import { Link } from 'react-router'
import { useState } from 'react'
import { formatDate, formatDuration } from '@/api/format'
import type { VideoSummary } from '@/api/types'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Skeleton } from '@/components/ui/skeleton'

const MAX_AVATARS = 4

export function EpisodeCard({ video: v }: { video: VideoSummary }) {
  const [failed, setFailed] = useState(false)
  return (
    <Link
      to={`/episodes/${v.video_id}`}
      className="group bg-card focus-visible:ring-ring hover:border-foreground/25 flex flex-col overflow-hidden rounded-2xl border transition-colors focus-visible:ring-[3px] focus-visible:outline-none"
    >
      <div className="bg-muted relative aspect-video overflow-hidden">
        {failed ? (
          <div className="text-muted-foreground flex size-full items-center justify-center text-xs">
            No thumbnail
          </div>
        ) : (
          <img
            src={v.thumbnail_url}
            alt=""
            loading="lazy"
            onError={() => setFailed(true)}
            className="size-full object-cover transition-transform duration-500 group-hover:scale-[1.02]"
          />
        )}
        <span className="tabular absolute right-2 bottom-2 rounded-md bg-black/75 px-1.5 py-0.5 text-[11px] font-medium text-white">
          {formatDuration(v.duration)}
        </span>
      </div>
      <div className="flex flex-1 flex-col gap-3 p-4">
        <h3 className="line-clamp-2 text-[0.95rem] leading-snug font-semibold">{v.title}</h3>
        <p className="text-muted-foreground text-xs">
          {v.channel} {'·'} {formatDate(v.published_at)}
        </p>
        <div className="mt-auto flex items-center gap-2 pt-1">
          <div className="flex -space-x-1.5">
            {v.speakers.slice(0, MAX_AVATARS).map((s) => (
              <Tooltip key={s.name}>
                <TooltipTrigger asChild>
                  <span>
                    <PersonAvatar name={s.name} />
                  </span>
                </TooltipTrigger>
                <TooltipContent>
                  {s.name}
                  {s.role ? ` (${s.role})` : ''}
                  {s.attribution === 'probable' ? ', probable' : ''}
                </TooltipContent>
              </Tooltip>
            ))}
          </div>
          <span className="text-muted-foreground line-clamp-1 text-xs">
            {v.speakers
              .slice(0, 2)
              .map((s) => s.name)
              .join(', ')}
            {v.speakers.length > 2 ? ` +${v.speakers.length - 2}` : ''}
          </span>
        </div>
      </div>
    </Link>
  )
}

export function EpisodeCardSkeleton() {
  return (
    <div className="bg-card overflow-hidden rounded-2xl border">
      <Skeleton className="aspect-video rounded-none" />
      <div className="space-y-3 p-4">
        <Skeleton className="h-4 w-11/12" />
        <Skeleton className="h-4 w-2/3" />
        <Skeleton className="h-3 w-1/2" />
        <Skeleton className="size-7 rounded-full" />
      </div>
    </div>
  )
}
