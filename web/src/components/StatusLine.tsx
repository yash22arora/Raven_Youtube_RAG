import type { StreamStage } from '@/api/types'

const TEXT: Record<StreamStage, string> = {
  planning: 'Understanding the question…',
  searching: 'Searching episodes…',
  reading: 'Reading the conversation…',
  drafting: 'Drafting the answer…',
  validating: 'Checking citations…',
  done: 'Done',
}

/** Polite live region: screen readers hear each stage as it changes. */
export function StatusLine({ stage }: { stage: StreamStage | null }) {
  const text = TEXT[stage ?? 'planning']
  return (
    <p role="status" aria-live="polite" className="shimmer-text text-sm font-medium">
      {text}
    </p>
  )
}
