import { useEffect, useReducer, useRef } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ApiError, fetchJob, fetchJobs, jobStream, postIngest } from '@/api/client'
import type { IngestJob } from '@/api/types'

/** The stream already refreshes every 2 s, so polling never goes faster than that. */
const LIBRARY_POLL_MS = 10_000
const FALLBACK_POLL_MS = 5_000
/** Streams that fail this many times in a row hand over to plain polling. */
const MAX_STREAM_FAILURES = 3

const isActive = (j: IngestJob) => j.status === 'queued' || j.status === 'running'
export const isEnded = (j: IngestJob) => !isActive(j)

/** The add-a-video call lives here so the Ask box can reuse it later. */
export function useAddVideo() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: postIngest,
    onSuccess: (r) => {
      if (r.job) qc.setQueryData(['job', r.job.job_id], r.job)
      void qc.invalidateQueries({ queryKey: ['jobs'] })
    },
  })
}

/** Jobs queued or running now (plus ones that ended lately). Polls only while one is active. */
export function useJobs() {
  const qc = useQueryClient()
  const seenActive = useRef(new Set<string>())
  const query = useQuery({
    queryKey: ['jobs'],
    queryFn: fetchJobs,
    refetchInterval: (q) => (q.state.data?.some(isActive) ? LIBRARY_POLL_MS : false),
  })
  // A job that was active and now is done means a new episode: refresh the library.
  const jobs = query.data
  useEffect(() => {
    if (!jobs) return
    for (const j of jobs) {
      if (isActive(j)) seenActive.current.add(j.job_id)
      else if (j.status === 'done' && seenActive.current.delete(j.job_id))
        void qc.invalidateQueries({ queryKey: ['videos'] })
    }
  }, [jobs, qc])
  return query
}

interface JobState {
  job: IngestJob | null
  /** 'stream' while the event stream is the source, 'poll' after it failed repeatedly. */
  mode: 'stream' | 'poll'
  notFound: boolean
  error: string | null
}

type Action =
  | { type: 'job'; job: IngestJob }
  | { type: 'mode'; mode: 'stream' | 'poll' }
  | { type: 'missing' }
  | { type: 'error'; message: string | null }

function reducer(s: JobState, a: Action): JobState {
  switch (a.type) {
    case 'job':
      return { ...s, job: a.job, error: null }
    case 'mode':
      return { ...s, mode: a.mode }
    case 'missing':
      return { ...s, notFound: true }
    case 'error':
      return { ...s, error: a.message }
  }
}

/**
 * One job, live. Follows the event stream and reopens it when it ends without `done` (the
 * server closes it after 15 min). After repeated failures it polls `GET /ingest/{id}` instead.
 */
export function useJob(jobId: string | undefined) {
  const qc = useQueryClient()
  const seeded = jobId ? qc.getQueryData<IngestJob>(['job', jobId]) : undefined
  const [state, dispatch] = useReducer(reducer, {
    job: seeded ?? null,
    mode: 'stream',
    notFound: false,
    error: null,
  })

  useEffect(() => {
    if (!jobId) return
    const ctl = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    let failures = 0

    const apply = (job: IngestJob) => {
      dispatch({ type: 'job', job })
      qc.setQueryData(['job', jobId], job)
      if (job.status === 'done') void qc.invalidateQueries({ queryKey: ['videos'] })
      if (isEnded(job)) void qc.invalidateQueries({ queryKey: ['jobs'] })
    }
    const fail = (e: unknown): 'stop' | 'retry' => {
      if (e instanceof ApiError && e.status === 404) {
        dispatch({ type: 'missing' })
        return 'stop'
      }
      return 'retry'
    }

    const poll = async () => {
      if (ctl.signal.aborted) return
      let again = true
      try {
        const job = await fetchJob(jobId)
        apply(job)
        again = !isEnded(job)
        dispatch({ type: 'error', message: null })
      } catch (e) {
        if (fail(e) === 'stop') again = false
        else dispatch({ type: 'error', message: 'Lost touch with the server. Retrying…' })
      }
      if (again && !ctl.signal.aborted) timer = setTimeout(() => void poll(), FALLBACK_POLL_MS)
    }

    const follow = async () => {
      // Start on the next tick so StrictMode's throwaway first effect opens nothing.
      await new Promise((r) => (timer = setTimeout(r, 0)))
      while (!ctl.signal.aborted) {
        let ended = false
        try {
          await jobStream(
            jobId,
            (e) => {
              failures = 0
              apply(e.data)
              if (e.event === 'done' || isEnded(e.data)) ended = true
            },
            ctl.signal,
          )
        } catch (e) {
          if (fail(e) === 'stop') return
          failures += 1
        }
        if (ctl.signal.aborted || ended) return
        if (failures >= MAX_STREAM_FAILURES) {
          dispatch({ type: 'mode', mode: 'poll' })
          return void poll()
        }
        // The stream ended on its own (15 min cap) or hiccupped: reopen it after a breath.
        await new Promise((r) => (timer = setTimeout(r, failures ? 1500 : 200)))
      }
    }
    void follow()

    return () => {
      ctl.abort()
      clearTimeout(timer)
    }
  }, [jobId, qc])

  return state
}
