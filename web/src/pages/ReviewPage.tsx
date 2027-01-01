import { Link } from 'react-router'
import { ApiError } from '@/api/client'
import { ProbableVoiceRow } from '@/components/ProbableVoiceRow'
import { useIsAdmin, useReview } from '@/hooks/useAdmin'

/** Everything waiting for the admin: names to confirm, then voices still to name. */
export function ReviewPage() {
  const admin = useIsAdmin()
  const { data, isPending, error } = useReview()

  if (!admin)
    return (
      <div className="mx-auto max-w-md space-y-3 py-10">
        <h1 className="font-serif text-3xl font-medium">Review</h1>
        <p className="text-muted-foreground">
          This page is for the admin.{' '}
          <Link to="/admin" className="text-primary font-medium hover:underline">
            Turn on admin mode
          </Link>{' '}
          to see it.
        </p>
      </div>
    )

  return (
    <div className="mx-auto max-w-2xl space-y-8 py-10">
      <h1 className="font-serif text-3xl font-medium">Review</h1>
      {isPending && !error && <p className="text-muted-foreground">Loading&hellip;</p>}
      {error && (
        <p role="alert" className="text-destructive">
          {error instanceof ApiError ? error.message : 'Could not load the review.'}
        </p>
      )}
      {data && (
        <>
          <section aria-labelledby="confirm-h" className="space-y-3">
            <h2 id="confirm-h" className="text-lg font-medium">
              Names to confirm
            </h2>
            {data.probable.length === 0 ? (
              <p className="text-muted-foreground text-sm">No names are waiting for you.</p>
            ) : (
              <ul className="space-y-3">
                {data.probable.map((p) => (
                  <ProbableVoiceRow
                    key={`${p.video_id}:${p.label}`}
                    videoId={p.video_id}
                    voice={p}
                    title={p.title}
                  />
                ))}
              </ul>
            )}
          </section>

          <section aria-labelledby="unnamed-h" className="space-y-3">
            <h2 id="unnamed-h" className="text-lg font-medium">
              Voices still to name
            </h2>
            {data.unnamed.length === 0 ? (
              <p className="text-muted-foreground text-sm">Every voice has a name.</p>
            ) : (
              <ul className="divide-y rounded-2xl border">
                {data.unnamed.map((u) => (
                  <li key={u.video_id}>
                    <Link
                      to={`/episodes/${u.video_id}?check`}
                      className="hover:bg-accent focus-visible:ring-ring flex items-center justify-between gap-4 px-4 py-3 text-sm transition-colors focus-visible:ring-[3px] focus-visible:outline-none"
                    >
                      <span className="min-w-0 text-pretty">{u.title || u.video_id}</span>
                      <span className="text-primary shrink-0 font-medium">
                        {u.voices === 1 ? '1 voice' : `${u.voices} voices`}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </div>
  )
}
