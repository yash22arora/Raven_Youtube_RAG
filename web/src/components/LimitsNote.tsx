import { formatRetry } from '@/api/format'
import { useLimits } from '@/hooks/useLimits'

/** A quiet line under the Ask box: how many questions are left today. Nothing when unlimited. */
export function LimitsNote() {
  const { data: l } = useLimits()
  if (!l) return null
  const none = l.questions_left <= 0
  return (
    <p className="text-muted-foreground tabular text-xs" data-testid="limits-note">
      {l.resting
        ? `Raven has used today's budget, so new questions are paused until ${formatRetry(l.resets_at)}.`
        : none
          ? `No new questions left today. The limit resets ${formatRetry(l.resets_at)}. Answers Raven already has are still free.`
          : `${l.questions_left} ${l.questions_left === 1 ? 'question' : 'questions'} left today`}
    </p>
  )
}
