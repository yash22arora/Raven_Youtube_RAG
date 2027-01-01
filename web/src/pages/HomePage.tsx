import { Search } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import { useMemo, useState } from 'react'
import { useNavigate } from 'react-router'
import { AddVideoBox } from '@/components/AddVideoBox'
import { AskBox } from '@/components/AskBox'
import { EpisodeCard, EpisodeCardSkeleton } from '@/components/EpisodeCard'
import { ErrorState } from '@/components/ErrorState'
import { LimitsNote } from '@/components/LimitsNote'
import { JobCard } from '@/components/JobCard'
import { useJobs } from '@/hooks/useJobs'
import { useVideos } from '@/hooks/useVideos'
import { EXAMPLE_QUESTIONS } from '@/lib/examples'
import { cn } from '@/lib/utils'

export function HomePage() {
  const navigate = useNavigate()
  const reduce = useReducedMotion()
  const { data: videos, isLoading, error, refetch } = useVideos()
  const { data: allJobs } = useJobs()
  const processing = (allJobs ?? []).filter((j) => j.status === 'queued' || j.status === 'running')
  const [channel, setChannel] = useState<string | null>(null)
  const [search, setSearch] = useState('')

  const channels = useMemo(
    () => [...new Set((videos ?? []).map((v) => v.channel))].sort(),
    [videos],
  )
  const shown = useMemo(() => {
    const q = search.trim().toLowerCase()
    return (videos ?? []).filter(
      (v) => (!channel || v.channel === channel) && (!q || v.title.toLowerCase().includes(q)),
    )
  }, [videos, channel, search])

  const ask = (q: string) => navigate(`/ask?q=${encodeURIComponent(q)}`)

  return (
    <div className="space-y-16">
      <motion.section
        initial={reduce ? false : { opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5, ease: 'easeOut' }}
        className="mx-auto max-w-2xl pt-4 text-center sm:pt-10"
      >
        <h1 className="font-serif text-4xl leading-tight font-medium tracking-tight text-balance sm:text-5xl">
          Ask anything about these episodes
        </h1>
        <p className="text-muted-foreground mx-auto mt-4 max-w-lg text-pretty">
          Every answer cites the moment it came from, credited to the person who said it.
        </p>
        <div className="mt-8 text-left">
          <AskBox onSubmit={ask} />
          <div className="mt-2 px-1">
            <LimitsNote />
          </div>
        </div>
        <ul className="mt-5 flex flex-wrap justify-center gap-2" aria-label="Example questions">
          {EXAMPLE_QUESTIONS.map((q) => (
            <li key={q}>
              <button
                type="button"
                onClick={() => ask(q)}
                className="bg-secondary text-secondary-foreground hover:bg-accent focus-visible:ring-ring rounded-full px-3.5 py-1.5 text-sm transition-colors focus-visible:ring-[3px] focus-visible:outline-none"
              >
                {q}
              </button>
            </li>
          ))}
        </ul>
      </motion.section>

      <section aria-labelledby="library-h">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h2 id="library-h" className="font-serif text-2xl font-medium">
              Episode library
            </h2>
            {videos && (
              <p className="text-muted-foreground tabular mt-1 text-sm">
                {videos.length} {videos.length === 1 ? 'episode' : 'episodes'}
              </p>
            )}
          </div>
          <div className="relative w-full sm:w-72">
            <Search
              className="text-muted-foreground pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2"
              aria-hidden
            />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search titles"
              aria-label="Search episode titles"
              className="bg-card focus-visible:border-ring focus-visible:ring-ring/30 h-10 w-full rounded-full border pr-4 pl-9 text-sm outline-none focus-visible:ring-[3px]"
            />
          </div>
        </div>

        {channels.length > 1 && (
          <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Filter by channel">
            {[null, ...channels].map((c) => (
              <button
                key={c ?? 'all'}
                type="button"
                aria-pressed={channel === c}
                onClick={() => setChannel(c)}
                className={cn(
                  'focus-visible:ring-ring rounded-full border px-3 py-1 text-sm transition-colors focus-visible:ring-[3px] focus-visible:outline-none',
                  channel === c
                    ? 'bg-primary text-primary-foreground border-primary'
                    : 'text-muted-foreground hover:text-foreground',
                )}
              >
                {c ?? 'All channels'}
              </button>
            ))}
          </div>
        )}

        <div className="mt-6">
          <AddVideoBox />
        </div>

        <div className="mt-6">
          {error ? (
            <ErrorState
              title="Could not load the library"
              message={error instanceof Error ? error.message : 'Unknown error'}
              onRetry={() => void refetch()}
            />
          ) : isLoading ? (
            <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3" aria-busy>
              {[0, 1, 2].map((i) => (
                <EpisodeCardSkeleton key={i} />
              ))}
            </div>
          ) : shown.length === 0 && processing.length === 0 ? (
            <p className="text-muted-foreground rounded-2xl border border-dashed p-10 text-center text-sm">
              {videos?.length
                ? 'No episodes match that filter.'
                : 'No episodes have been ingested yet.'}
            </p>
          ) : (
            <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
              {processing.map((j) => (
                <li key={j.job_id} className="flex">
                  <div className="flex w-full flex-col [&>a]:flex-1">
                    <JobCard job={j} />
                  </div>
                </li>
              ))}
              {shown.map((v) => (
                <li key={v.video_id} className="flex">
                  <div className="flex w-full flex-col [&>a]:flex-1">
                    <EpisodeCard video={v} />
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  )
}
