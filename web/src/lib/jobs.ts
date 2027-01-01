import type { IngestJob, JobStep } from '@/api/types'

export const jobThumb = (youtubeId: string) => `https://i.ytimg.com/vi/${youtubeId}/hqdefault.jpg`

const finished = (s: JobStep) => s.state === 'done' || s.state === 'skipped'

/** 0-1 over the whole run: finished steps plus the running step's own fraction, if it has one. */
export function jobProgress(job: IngestJob): number {
  if (job.status === 'done') return 1
  const total = job.steps.length || 1
  const done = job.steps.filter(finished).length
  const running = job.steps.some((s) => s.state === 'running') ? (job.stage_progress ?? 0) : 0
  return Math.min(1, (done + running) / total)
}

/** The step the job is on: the running one, else the first that hasn't finished. */
export function currentStep(job: IngestJob): JobStep | null {
  return (
    job.steps.find((s) => s.state === 'running') ??
    job.steps.find((s) => !finished(s) && s.state !== 'pending') ??
    job.steps.find((s) => !finished(s)) ??
    null
  )
}

/** "Next in line", "3rd in line". */
export function queueLabel(position: number | null, ordinal: (n: number) => string): string {
  if (!position || position <= 1) return 'Next in line'
  return `${ordinal(position)} in line`
}
