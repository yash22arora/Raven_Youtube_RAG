import { ArrowLeft } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { formatDate, formatDuration, formatTimestamp } from '@/api/format'
import { ApiError } from '@/api/client'
import { AskBox } from '@/components/AskBox'
import { BriefSection } from '@/components/BriefSection'
import { AttributionBadge } from '@/components/AttributionBadge'
import { ErrorState } from '@/components/ErrorState'
import { PersonAvatar } from '@/components/PersonAvatar'
import { ConfirmNamesDialog } from '@/components/ConfirmNamesDialog'
import { SpeakerCheckFlow } from '@/components/SpeakerCheckFlow'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { YouTubePlayer } from '@/components/YouTubePlayer'
import { useIsAdmin } from '@/hooks/useAdmin'
import { useVideo } from '@/hooks/useVideos'
import { PlayerProvider, usePlayer } from '@/lib/player'

export function EpisodePage() {
  return (
    <PlayerProvider>
      <EpisodeView />
    </PlayerProvider>
  )
}

function EpisodeView() {
  const { videoId } = useParams()
  const navigate = useNavigate()
  const { data: v, isLoading, error, refetch } = useVideo(videoId)
  const { target, show, seek } = usePlayer()
  const admin = useIsAdmin()
  const [params] = useSearchParams()
  // A link from the job page (?check) opens the speaker check straight away.
  const [checking, setChecking] = useState(() => params.has('check'))
  const [confirming, setConfirming] = useState(false)

  useEffect(() => {
    if (videoId) show(videoId, 0)
  }, [videoId, show])

  if (isLoading) {
    return (
      <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_22rem]" aria-busy>
        <div className="space-y-4">
          <Skeleton className="aspect-video w-full rounded-xl" />
          <Skeleton className="h-8 w-3/4" />
          <Skeleton className="h-4 w-1/3" />
        </div>
        <Skeleton className="h-64 w-full rounded-xl" />
      </div>
    )
  }
  if (error || !v) {
    const notFound = error instanceof ApiError && error.status === 404
    return (
      <ErrorState
        title={notFound ? 'Episode not found' : 'Could not load the episode'}
        message={
          notFound
            ? 'This episode is not in the library.'
            : ((error as Error | null)?.message ?? 'Unknown error')
        }
        onRetry={notFound ? undefined : () => void refetch()}
      />
    )
  }

  const t = target?.start ?? 0
  const currentChapter = [...v.chapters].reverse().find((c) => c.start <= t)?.title ?? null

  return (
    <div className="space-y-10">
      <Link
        to="/"
        className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 text-sm"
      >
        <ArrowLeft className="size-3.5" aria-hidden /> Library
      </Link>
      <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="space-y-6">
          <YouTubePlayer thumbnailUrl={v.thumbnail_url} chapterTitle={currentChapter} />
          <div className="space-y-2">
            <h1 className="font-serif text-3xl leading-tight font-medium text-balance sm:text-4xl">
              {v.title}
            </h1>
            <p className="text-muted-foreground tabular text-sm">
              {v.channel} {'·'} {formatDate(v.published_at)} {'·'} {formatDuration(v.duration)}
            </p>
          </div>
          {v.brief && (
            <BriefSection
              brief={v.brief}
              onCite={(c) => seek(c.video_id, c.start)}
              onAsk={(q) =>
                navigate(`/ask?q=${encodeURIComponent(q)}&v=${encodeURIComponent(v.video_id)}`)
              }
            />
          )}
          <section aria-labelledby="ask-ep" className="space-y-3">
            <h2
              id="ask-ep"
              className="text-muted-foreground text-xs font-semibold tracking-wide uppercase"
            >
              Ask about this episode
            </h2>
            <AskBox
              size="md"
              placeholder="Ask about this episode"
              onSubmit={(q) =>
                navigate(`/ask?q=${encodeURIComponent(q)}&v=${encodeURIComponent(v.video_id)}`)
              }
              label="Question about this episode"
            />
          </section>
        </div>

        <div className="space-y-8">
          <section aria-labelledby="speakers-h" className="space-y-3">
            <h2
              id="speakers-h"
              className="text-muted-foreground text-xs font-semibold tracking-wide uppercase"
            >
              Speakers
            </h2>
            {v.speakers.length === 0 ? (
              <p className="text-muted-foreground text-sm">No speakers have been identified yet.</p>
            ) : (
              <ul className="space-y-3">
                {v.speakers.map((s) => (
                  <li key={s.name} className="flex items-center gap-3">
                    <PersonAvatar name={s.name} className="size-9 text-xs" />
                    <div className="min-w-0 flex-1">
                      <p className="text-sm font-medium">{s.name}</p>
                      {s.role && (
                        <p className="text-muted-foreground text-xs capitalize">{s.role}</p>
                      )}
                    </div>
                    <AttributionBadge attribution={s.attribution} />
                  </li>
                ))}
              </ul>
            )}
            {admin && (v.unnamed_voices ?? 0) > 0 && (
              <div className="bg-muted flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5">
                <p className="text-sm">
                  {v.unnamed_voices === 1 ? '1 voice needs' : `${v.unnamed_voices} voices need`} a
                  name
                </p>
                <Button size="sm" className="rounded-full" onClick={() => setChecking(true)}>
                  Who is this?
                </Button>
              </div>
            )}
            {admin && (v.unconfirmed_voices ?? 0) > 0 && (
              <div className="bg-muted flex items-center justify-between gap-3 rounded-xl border px-3 py-2.5">
                <p className="text-sm">
                  {v.unconfirmed_voices === 1
                    ? '1 name to confirm'
                    : `${v.unconfirmed_voices} names to confirm`}
                </p>
                <Button
                  size="sm"
                  variant="outline"
                  className="rounded-full"
                  onClick={() => setConfirming(true)}
                >
                  Confirm names
                </Button>
              </div>
            )}
          </section>

          <section aria-labelledby="chapters-h" className="space-y-3">
            <h2
              id="chapters-h"
              className="text-muted-foreground text-xs font-semibold tracking-wide uppercase"
            >
              Chapters
            </h2>
            {v.chapters.length === 0 ? (
              <p className="text-muted-foreground text-sm">This episode has no chapters.</p>
            ) : (
              <ol className="-mx-2 space-y-0.5">
                {v.chapters.map((c) => (
                  <li key={c.start}>
                    <button
                      type="button"
                      onClick={() => seek(v.video_id, c.start)}
                      className="hover:bg-accent focus-visible:ring-ring flex w-full items-baseline gap-3 rounded-md px-2 py-1.5 text-left text-sm transition-colors focus-visible:ring-[3px] focus-visible:outline-none"
                    >
                      <span className="text-primary tabular w-12 shrink-0 text-xs font-medium">
                        {formatTimestamp(c.start)}
                      </span>
                      <span>{c.title}</span>
                    </button>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
      </div>
      {admin && (
        <ConfirmNamesDialog
          videoId={v.video_id}
          open={confirming}
          onClose={() => setConfirming(false)}
        />
      )}
      {admin && (
        <SpeakerCheckFlow
          videoId={v.video_id}
          videoTitle={v.title}
          open={checking}
          onClose={() => setChecking(false)}
        />
      )}
    </div>
  )
}
