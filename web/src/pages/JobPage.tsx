import { ArrowLeft, Check } from 'lucide-react'
import { motion, useReducedMotion } from 'motion/react'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { formatAgo, ordinal } from '@/api/format'
import type { IngestJob } from '@/api/types'
import { Dither } from '@/components/Dither'
import { JobStepper } from '@/components/JobStepper'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useIsAdmin } from '@/hooks/useAdmin'
import { useJob } from '@/hooks/useJobs'
import { useVideo } from '@/hooks/useVideos'
import { currentStep, jobThumb, queueLabel } from '@/lib/jobs'
import { NotFoundPage } from '@/pages/NotFoundPage'

export function JobPage() {
  const { jobId } = useParams()
  const { job, notFound, error, mode } = useJob(jobId)
  if (notFound) return <NotFoundPage />
  if (!job) {
    return (
      <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_21rem]" aria-busy>
        <Skeleton className="h-96 w-full rounded-2xl" />
        <Skeleton className="h-64 w-full rounded-2xl" />
      </div>
    )
  }
  return <JobView job={job} error={error} polling={mode === 'poll'} />
}

function JobView({
  job,
  error,
  polling,
}: {
  job: IngestJob
  error: string | null
  polling: boolean
}) {
  const reduce = useReducedMotion()
  const [thumbFailed, setThumbFailed] = useState(false)
  const step = currentStep(job)
  const done = job.status === 'done'
  const stopped = job.status === 'failed' || job.status === 'rejected'

  return (
    <div className="space-y-8">
      <Link
        to="/"
        className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 text-sm"
      >
        <ArrowLeft className="size-3.5" aria-hidden /> Library
      </Link>

      <motion.div
        initial={reduce ? false : { opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4, ease: 'easeOut' }}
        className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_21rem]"
      >
        <div className="space-y-8">
          <header className="space-y-3">
            <h1 className="font-serif text-3xl leading-tight font-medium text-balance sm:text-4xl">
              {job.title ?? 'Adding an episode'}
            </h1>
            <p className="text-muted-foreground text-sm">
              {done
                ? 'Every step finished.'
                : stopped
                  ? 'This video was not added.'
                  : 'This page keeps itself up to date. You can leave and come back to this link.'}
            </p>
          </header>

          <StatusPanel job={job} />

          <section aria-labelledby="steps-h" className="space-y-4">
            <h2 id="steps-h" className="font-serif text-xl font-medium">
              {done ? 'What it did' : 'Where it is'}
            </h2>
            <JobStepper job={job} />
          </section>
        </div>

        <aside className="space-y-4 lg:sticky lg:top-24 lg:self-start">
          <div className="bg-muted relative aspect-video overflow-hidden rounded-xl border">
            {thumbFailed ? (
              <div className="text-muted-foreground flex size-full items-center justify-center text-xs">
                No thumbnail
              </div>
            ) : (
              <img
                src={jobThumb(job.youtube_video_id)}
                alt=""
                onError={() => setThumbFailed(true)}
                className="size-full object-cover"
              />
            )}
          </div>
          <p className="text-muted-foreground tabular text-xs">YouTube id {job.youtube_video_id}</p>
          <p className="text-muted-foreground text-sm text-pretty">
            Captions and audio can only be fetched from a home connection, so a home machine does
            the work and this page reads its progress.
          </p>
        </aside>
      </motion.div>

      {/* One polite announcement per change, rather than the whole stepper re-read. */}
      <p role="status" aria-live="polite" className="sr-only">
        {done
          ? 'The episode is ready.'
          : stopped
            ? (job.message ?? 'The video was not added.')
            : job.status === 'queued'
              ? queueLabel(job.queue_position, ordinal)
              : (step?.label ?? '')}
      </p>
      {(error || polling) && (
        <p className="text-muted-foreground text-xs">{error ?? 'Checking every few seconds.'}</p>
      )}
    </div>
  )
}

/** Ready. In admin mode it also says when the episode has voices waiting for a name. */
function DonePanel({ job }: { job: IngestJob }) {
  const admin = useIsAdmin()
  const id = job.video_id ?? job.youtube_video_id
  const { data: episode } = useVideo(admin ? id : undefined)
  const waiting = admin ? (episode?.unnamed_voices ?? 0) : 0
  return (
    <div className="bg-card space-y-4 rounded-2xl border p-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <span className="bg-primary text-primary-foreground grid size-9 place-items-center rounded-full">
            <Check className="size-5" aria-hidden />
          </span>
          <div>
            <p className="font-serif text-xl font-medium">Ready</p>
            <p className="text-muted-foreground text-sm">You can ask about it now.</p>
          </div>
        </div>
        <Button asChild size="lg">
          <Link to={`/episodes/${id}`}>Open the episode</Link>
        </Button>
      </div>
      {waiting > 0 && (
        <p className="border-t pt-4 text-sm">
          <Link to={`/episodes/${id}?check`} className="text-primary font-medium hover:underline">
            {waiting === 1 ? '1 voice needs a name' : `${waiting} voices need a name`}
          </Link>
        </p>
      )}
    </div>
  )
}

/** The headline state: where the job stands and what the viewer can do about it. */
function StatusPanel({ job }: { job: IngestJob }) {
  const total = job.steps.length
  const at = job.steps.filter((s) => s.state === 'done' || s.state === 'skipped').length

  if (job.status === 'done') {
    return <DonePanel job={job} />
  }

  if (job.status === 'rejected' || job.status === 'failed') {
    const rejected = job.status === 'rejected'
    return (
      <div role="alert" className="bg-card space-y-3 rounded-2xl border p-5">
        <p className="font-serif text-xl font-medium">
          {rejected ? 'This video cannot be added' : 'Something went wrong on our side'}
        </p>
        <p className="text-muted-foreground text-pretty">
          {job.message ?? (rejected ? 'It did not pass the checks.' : 'Try again a little later.')}
        </p>
        <Button asChild variant="outline">
          <Link to="/">{rejected ? 'Try another video' : 'Back to the library'}</Link>
        </Button>
      </div>
    )
  }

  const queued = job.status === 'queued'
  return (
    <div className="bg-card relative isolate overflow-hidden rounded-2xl border">
      <Dither
        shape={queued ? 'simplex' : 'warp'}
        size={4}
        speed={queued ? 0.25 : 0.5}
        className="absolute inset-y-0 right-0 -z-10 w-1/2 [mask-image:linear-gradient(to_right,transparent,black_85%)] opacity-60"
      />
      <div className="space-y-2 p-5 sm:pr-[40%]">
        {queued ? (
          <>
            <p className="font-serif text-xl font-medium">
              {queueLabel(job.queue_position, ordinal)}
            </p>
            <p className="text-muted-foreground max-w-prose text-pretty">
              {job.worker_online
                ? 'Starting soon.'
                : `Processing runs on a home machine, which is offline right now${
                    job.worker_last_seen ? ` (last seen ${formatAgo(job.worker_last_seen)})` : ''
                  }. Your video will start when it is back.`}
            </p>
          </>
        ) : (
          <>
            <p className="font-serif text-xl font-medium">Adding this episode</p>
            <p className="text-muted-foreground tabular">
              Step {Math.min(at + 1, total)} of {total}
              {currentStep(job) ? `: ${currentStep(job)!.label}` : ''}
            </p>
          </>
        )}
      </div>
    </div>
  )
}
