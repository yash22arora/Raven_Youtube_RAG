import { useQueryClient } from '@tanstack/react-query'
import { Loader2, Plus } from 'lucide-react'
import { useId, useState } from 'react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { formatRetry } from '@/api/format'
import { Button } from '@/components/ui/button'
import { useAddVideo } from '@/hooks/useJobs'
import { useLimits } from '@/hooks/useLimits'
import { ApiError } from '@/api/client'

/**
 * "Add an episode": paste a link, get sent to the job's progress page. The server decides what
 * counts as a valid link; its sentence is shown as it arrives.
 */
export function AddVideoBox() {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const add = useAddVideo()
  const { data: limits } = useLimits()
  const id = useId()
  const [url, setUrl] = useState('')
  const [notice, setNotice] = useState<string | null>(null)

  const submit = () => {
    const v = url.trim()
    if (!v || add.isPending) return
    setNotice(null)
    add.mutate(v, {
      onSettled: () => void qc.invalidateQueries({ queryKey: ['limits'] }),
      onSuccess: (r) => {
        if (r.outcome === 'limited') {
          setNotice(
            r.retry_at ? `${r.message} You can add another ${formatRetry(r.retry_at)}.` : r.message,
          )
        } else if (r.outcome === 'existing_video') {
          toast('Already in Raven')
          navigate(`/episodes/${r.youtube_video_id}`)
        } else if (r.job) {
          navigate(`/jobs/${r.job.job_id}`)
        }
      },
    })
  }

  // The server enforces the limits; this only saves a visitor from a request that would be refused.
  const paused = limits ? limits.resting || limits.new_videos_left <= 0 : false
  const pausedNote = limits
    ? limits.resting
      ? `Raven has used today's budget, so new videos are paused until ${formatRetry(limits.resets_at)}.`
      : `You have added today's video. You can add another ${formatRetry(limits.resets_at)}.`
    : null
  const err = add.error
  const message = paused
    ? pausedNote
    : err
      ? err instanceof ApiError && err.retryAt
        ? `${err.message} Try again ${formatRetry(err.retryAt)}.`
        : err.message
      : notice
  return (
    <div className="bg-card/50 rounded-2xl border border-dashed p-4 sm:p-5">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:gap-8">
        <div className="lg:w-72 lg:shrink-0">
          <h3 className="font-serif text-lg font-medium">Not here yet? Add an episode</h3>
          <p className="text-muted-foreground mt-1 text-sm text-pretty">
            Paste a YouTube link. A home machine processes it, so it can take a while.
          </p>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            submit()
          }}
          className="min-w-0 flex-1 space-y-2"
        >
          <div className="bg-card focus-within:border-ring focus-within:ring-ring/30 flex items-center gap-2 rounded-xl border p-1.5 transition focus-within:ring-[3px]">
            <label htmlFor={id} className="sr-only">
              YouTube link
            </label>
            <input
              id={id}
              type="text"
              inputMode="url"
              autoComplete="off"
              spellCheck={false}
              value={url}
              onChange={(e) => {
                setUrl(e.target.value)
                if (add.isError) add.reset()
                setNotice(null)
              }}
              disabled={paused}
              placeholder="https://www.youtube.com/watch?v=…"
              aria-invalid={!!message && !paused}
              aria-describedby={message ? `${id}-msg` : undefined}
              className="placeholder:text-muted-foreground min-w-0 flex-1 bg-transparent px-2.5 py-1.5 text-sm outline-none"
            />
            <Button
              type="submit"
              disabled={!url.trim() || add.isPending || paused}
              className="shrink-0"
            >
              {add.isPending ? (
                <Loader2 className="animate-spin" aria-hidden />
              ) : (
                <Plus aria-hidden />
              )}
              {add.isPending ? 'Adding…' : 'Add episode'}
            </Button>
          </div>
          {message && (
            <p
              id={`${id}-msg`}
              role={paused ? 'status' : 'alert'}
              className="text-sm text-amber-700 dark:text-amber-400"
            >
              {message}
            </p>
          )}
        </form>
      </div>
    </div>
  )
}
