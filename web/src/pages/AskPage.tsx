import { useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { fetchVideo } from '@/api/client'
import type { Citation } from '@/api/types'
import { AbstainedState } from '@/components/AbstainedState'
import { AnswerBody } from '@/components/AnswerBody'
import { UsageLine, ValidationNote } from '@/components/AnswerExtras'
import { formatRetry } from '@/api/format'
import { AskBox } from '@/components/AskBox'
import { LimitsNote } from '@/components/LimitsNote'
import { ErrorState } from '@/components/ErrorState'
import { SourceCard } from '@/components/SourceCard'
import { StatusLine } from '@/components/StatusLine'
import { Skeleton } from '@/components/ui/skeleton'
import { YouTubePlayer } from '@/components/YouTubePlayer'
import { useAsk } from '@/hooks/useAsk'
import { useVideos } from '@/hooks/useVideos'
import { PlayerProvider, usePlayer } from '@/lib/player'

const shorten = (m: string) => (m.length > 200 ? `${m.slice(0, 200)}\u2026` : m)

export function AskPage() {
  return (
    <PlayerProvider>
      <AskView />
    </PlayerProvider>
  )
}

function AskView() {
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const reduce = useReducedMotion()
  const question = params.get('q')?.trim() || null
  const videoIds = useMemo(() => params.getAll('v'), [params])
  const [attempt, setAttempt] = useState(0)
  const state = useAsk(question, videoIds, undefined, attempt)
  const { target, seek, show } = usePlayer()
  const [highlight, setHighlight] = useState<number | null>(null)
  const { data: videos } = useVideos()

  // Show the first cited video as a poster until someone presses play.
  const firstVideo = state.citations[0]?.video_id
  useEffect(() => {
    if (firstVideo) show(firstVideo, state.citations[0].start)
  }, [firstVideo, show, state.citations])

  const activeVideoId = target?.videoId
  const { data: detail } = useQuery({
    queryKey: ['video', activeVideoId],
    queryFn: () => fetchVideo(activeVideoId!),
    enabled: !!activeVideoId,
  })
  const summary = videos?.find((v) => v.video_id === activeVideoId)
  const chapterTitle = useMemo(() => {
    const chapters = detail?.chapters ?? []
    const t = target?.start ?? 0
    return [...chapters].reverse().find((c) => c.start <= t)?.title ?? null
  }, [detail, target?.start])

  useEffect(() => {
    if (state.phase === 'done' || state.phase === 'error')
      void qc.invalidateQueries({ queryKey: ['limits'] })
  }, [state.phase, qc])

  useEffect(() => {
    if (state.phase === 'error' && state.error && !state.limit) toast.error(shorten(state.error))
  }, [state.phase, state.error, state.limit])

  const select = useCallback(
    (c: Citation) => {
      setHighlight(c.id)
      seek(c.video_id, c.start)
      document
        .getElementById(`source-${c.id}`)
        ?.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'center' })
    },
    [seek, reduce],
  )

  if (!question) {
    return (
      <div className="mx-auto max-w-2xl space-y-6 py-8 text-center">
        <h1 className="font-serif text-3xl">What would you like to know?</h1>
        <AskBox onSubmit={(q) => navigate(`/ask?q=${encodeURIComponent(q)}`)} autoFocus />
        <LimitsNote />
      </div>
    )
  }

  const streaming = state.phase === 'streaming'
  const abstained = state.result?.status === 'abstained'
  const hasAnswer = state.answer.length > 0
  const showSources = state.citations.length > 0

  return (
    <div className="grid gap-x-12 gap-y-2 lg:grid-cols-[minmax(0,1fr)_25rem] lg:grid-rows-[auto_1fr]">
      <div className="order-1 space-y-3 lg:col-start-1">
        <Link
          to="/"
          className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 text-sm"
        >
          <ArrowLeft className="size-3.5" aria-hidden /> Library
        </Link>
        <h1 className="font-serif text-3xl leading-tight font-medium text-balance sm:text-4xl">
          {question}
        </h1>
        {videoIds.length > 0 && (
          <p className="text-muted-foreground text-sm">
            Searching {videoIds.length === 1 ? 'one episode' : `${videoIds.length} episodes`} only.
          </p>
        )}
        {streaming && <StatusLine stage={state.stage} />}
      </div>

      {/* Player and sources: a sticky right column on desktop, interleaved on mobile. */}
      <aside className="contents lg:sticky lg:top-20 lg:col-start-2 lg:row-span-2 lg:row-start-1 lg:block lg:space-y-6 lg:self-start">
        {showSources && (
          <div className="bg-background order-2 lg:sticky lg:top-14 lg:z-10 lg:order-none lg:pt-6 lg:pb-2">
            <YouTubePlayer
              title={
                summary?.title ??
                state.citations.find((c) => c.video_id === activeVideoId)?.video_title
              }
              thumbnailUrl={summary?.thumbnail_url}
              chapterTitle={chapterTitle}
            />
          </div>
        )}
        {showSources && (
          <section aria-labelledby="sources-h" className="order-4 space-y-3">
            <h2
              id="sources-h"
              className="text-muted-foreground text-xs font-semibold tracking-wide uppercase"
            >
              Sources
            </h2>
            {state.citations.map((c) => (
              <motion.div
                key={c.id}
                initial={reduce ? false : { opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.35, delay: Math.min(c.id, 6) * 0.06 }}
              >
                <SourceCard citation={c} highlighted={highlight === c.id} onSeek={select} />
              </motion.div>
            ))}
          </section>
        )}
      </aside>

      <div className="order-3 space-y-6 pt-4 lg:col-start-1">
        {state.phase === 'error' && state.limit ? (
          // Not a failure: asking again now would be refused, so no retry button.
          <ErrorState
            title={state.limit.status === 503 ? 'Raven is resting' : 'Daily limit reached'}
            message={`${shorten(state.error ?? '')}${
              state.limit.retryAt ? ` You can ask again ${formatRetry(state.limit.retryAt)}.` : ''
            }`}
          />
        ) : state.phase === 'error' ? (
          <ErrorState
            title="Could not get an answer"
            message={shorten(state.error ?? 'Something went wrong.')}
            onRetry={() => setAttempt((a) => a + 1)}
          />
        ) : abstained ? (
          <AbstainedState answer={state.answer} />
        ) : hasAnswer ? (
          <AnswerBody answer={state.answer} citations={state.citations} onSelect={select} />
        ) : (
          <div className="space-y-3" aria-hidden>
            <Skeleton className="h-5 w-full" />
            <Skeleton className="h-5 w-11/12" />
            <Skeleton className="h-5 w-4/5" />
          </div>
        )}

        {state.result && (
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t pt-4">
            <ValidationNote validation={state.result.validation} />
            <UsageLine usage={state.result.usage} />
          </div>
        )}

        {state.phase === 'done' && (
          <div className="pt-4">
            <p className="text-muted-foreground mb-2 text-sm">Ask a follow-up</p>
            <AskBox
              size="md"
              onSubmit={(q) =>
                navigate(
                  `/ask?q=${encodeURIComponent(q)}${videoIds.map((v) => `&v=${encodeURIComponent(v)}`).join('')}`,
                )
              }
              placeholder="Ask another question"
              label="Follow-up question"
            />
            <div className="mt-2">
              <LimitsNote />
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
