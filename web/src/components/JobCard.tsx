import { useState } from 'react'
import { Link } from 'react-router'
import { ordinal } from '@/api/format'
import type { IngestJob } from '@/api/types'
import { Dither } from '@/components/Dither'
import { currentStep, jobProgress, jobThumb, queueLabel } from '@/lib/jobs'

/** A video still being added, in the library grid's style. */
export function JobCard({ job }: { job: IngestJob }) {
  const [failed, setFailed] = useState(false)
  const queued = job.status === 'queued'
  const step = currentStep(job)
  const line = queued
    ? `${queueLabel(job.queue_position, ordinal)}${job.worker_online ? '' : ', waiting for the home machine'}`
    : (step?.label ?? 'Working')
  const pct = Math.round(jobProgress(job) * 100)
  return (
    <Link
      to={`/jobs/${job.job_id}`}
      data-testid={`job-${job.job_id}`}
      className="group bg-card focus-visible:ring-ring hover:border-foreground/25 flex flex-col overflow-hidden rounded-2xl border transition-colors focus-visible:ring-[3px] focus-visible:outline-none"
    >
      <div className="bg-muted relative isolate aspect-video overflow-hidden">
        {!failed && (
          <img
            src={jobThumb(job.youtube_video_id)}
            alt=""
            loading="lazy"
            onError={() => setFailed(true)}
            className="size-full object-cover opacity-60"
          />
        )}
        {!queued && (
          <Dither
            shape="swirl"
            size={4}
            speed={0.4}
            className="absolute inset-0 -z-0 opacity-40 mix-blend-multiply dark:mix-blend-screen"
          />
        )}
        <span className="bg-card/90 absolute top-2 left-2 rounded-md border px-2 py-0.5 text-[11px] font-medium">
          {queued ? 'In line' : 'Adding'}
        </span>
      </div>
      <div className="flex flex-1 flex-col gap-3 p-4">
        <h3 className="line-clamp-2 text-[0.95rem] leading-snug font-semibold">
          {job.title ?? `New episode (${job.youtube_video_id})`}
        </h3>
        <p className="text-muted-foreground text-xs">{line}</p>
        <div
          role="progressbar"
          aria-label="Progress"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          className="bg-border mt-auto h-1 overflow-hidden rounded-full"
        >
          <div
            className="bg-primary h-full rounded-full transition-[width] duration-700"
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>
    </Link>
  )
}
