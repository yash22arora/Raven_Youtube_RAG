import { Check, X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { formatClock, formatElapsed } from '@/api/format'
import type { IngestJob, JobStep } from '@/api/types'
import { Dither, type DitherShape } from '@/components/Dither'
import { useNow } from '@/hooks/useNow'
import { cn } from '@/lib/utils'

// Each long stage gets its own pattern, so a glance says which step is alive.
const SHAPES: DitherShape[] = ['simplex', 'swirl', 'wave', 'warp', 'ripple']
const shapeFor = (i: number) => SHAPES[i % SHAPES.length]

const finished = (s: JobStep) => s.state === 'done' || s.state === 'skipped'

/**
 * The pipeline as a vertical trail, in the same language as the "what happens when you ask"
 * chart: a solid line behind finished steps, a dotted one ahead. The running step opens up to
 * show a live clock, a progress bar when the stage can report one, and the job's message.
 */
export function JobStepper({ job }: { job: IngestJob }) {
  const live = job.steps.some((s) => s.state === 'running')
  const now = useNow(live)
  return (
    <ol className="relative" aria-label="Steps">
      {job.steps.map((step, i) => (
        <StepRow
          key={step.name}
          step={step}
          index={i}
          last={i === job.steps.length - 1}
          job={job}
          now={now}
        />
      ))}
    </ol>
  )
}

function StepRow({
  step,
  index,
  last,
  job,
  now,
}: {
  step: JobStep
  index: number
  last: boolean
  job: IngestJob
  now: number
}) {
  const running = step.state === 'running'
  const progress = running ? job.stage_progress : null
  const started = step.started_at ? new Date(step.started_at).getTime() : NaN
  return (
    <li
      aria-current={running ? 'step' : undefined}
      data-state={step.state}
      className="relative flex gap-4 pb-1"
    >
      <div className="flex w-7 shrink-0 flex-col items-center">
        <Marker state={step.state} />
        {!last && (
          <span
            aria-hidden
            className={cn(
              'my-1 w-0.5 flex-1 transition-colors duration-500',
              finished(step)
                ? 'bg-primary'
                : 'border-muted-foreground/50 border-l-2 border-dotted bg-transparent',
            )}
          />
        )}
      </div>

      <div className={cn('min-w-0 flex-1', last ? 'pb-0' : 'pb-5')}>
        <div className="flex min-h-7 items-center justify-between gap-3">
          <p
            className={cn(
              'text-sm',
              running && 'text-foreground font-semibold',
              step.state === 'pending' && 'text-muted-foreground',
              step.state === 'skipped' && 'text-muted-foreground',
              step.state === 'done' && 'text-foreground',
              (step.state === 'failed' || step.state === 'rejected') && 'font-semibold',
            )}
          >
            {step.label}
          </p>
          <span className="tabular text-muted-foreground shrink-0 text-xs">
            {running && !Number.isNaN(started)
              ? formatClock(now - started)
              : step.state === 'done' && step.ms != null
                ? formatElapsed(step.ms)
                : step.state === 'skipped'
                  ? 'Already there'
                  : ''}
          </span>
        </div>

        <AnimatePresence initial={false}>
          {running && (
            <motion.div
              key="live"
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: 'auto', opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              transition={{ duration: 0.35, ease: 'easeOut' }}
              className="overflow-hidden"
            >
              <div className="bg-secondary relative isolate mt-2 overflow-hidden rounded-xl border">
                <Dither
                  key={shapeFor(index)}
                  shape={shapeFor(index)}
                  size={4}
                  speed={0.5}
                  className="absolute inset-y-0 right-0 -z-10 w-2/5 [mask-image:linear-gradient(to_right,transparent,black_85%)] opacity-50"
                />
                <div className="space-y-3 px-4 py-3.5 sm:pr-[38%]">
                  {job.message ? (
                    <p className="text-sm text-pretty">{job.message}</p>
                  ) : (
                    <p className="shimmer-text w-fit text-sm font-medium">Working on it…</p>
                  )}
                  {typeof progress === 'number' && (
                    <div className="flex items-center gap-3">
                      <div
                        role="progressbar"
                        aria-label={step.label}
                        aria-valuemin={0}
                        aria-valuemax={100}
                        aria-valuenow={Math.round(progress * 100)}
                        className="bg-border h-1.5 flex-1 overflow-hidden rounded-full"
                      >
                        <div
                          className="bg-primary h-full rounded-full transition-[width] duration-700 ease-out"
                          style={{ width: `${Math.round(progress * 100)}%` }}
                        />
                      </div>
                      <span className="tabular text-muted-foreground text-xs">
                        {Math.round(progress * 100)}%
                      </span>
                    </div>
                  )}
                </div>
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </li>
  )
}

function Marker({ state }: { state: JobStep['state'] }) {
  const base = 'grid size-7 shrink-0 place-items-center rounded-full'
  switch (state) {
    case 'done':
      return (
        <span className={cn(base, 'bg-primary text-primary-foreground')}>
          <Check className="size-4" aria-hidden />
          <span className="sr-only">Done</span>
        </span>
      )
    case 'skipped':
      return (
        <span className={cn(base, 'bg-secondary text-muted-foreground border')}>
          <Check className="size-4" aria-hidden />
          <span className="sr-only">Already done</span>
        </span>
      )
    case 'running':
      return (
        <span className={cn(base, 'bg-primary/15')}>
          <span className="bg-primary size-3 animate-pulse rounded-full" />
          <span className="sr-only">In progress</span>
        </span>
      )
    case 'failed':
    case 'rejected':
      return (
        <span className={cn(base, 'bg-destructive/15 text-destructive')}>
          <X className="size-4" aria-hidden />
          <span className="sr-only">{state === 'failed' ? 'Failed' : 'Not accepted'}</span>
        </span>
      )
    default:
      return (
        <span className={cn(base)}>
          <span className="border-muted-foreground/60 size-3 rounded-full border-2" />
          <span className="sr-only">Waiting</span>
        </span>
      )
  }
}
