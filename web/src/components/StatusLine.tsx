import { Check } from 'lucide-react'
import type { StreamStage } from '@/api/types'
import { Dither, type DitherShape } from '@/components/Dither'
import { cn } from '@/lib/utils'

const STEPS: { stage: StreamStage; text: string; short: string; shape: DitherShape }[] = [
  { stage: 'planning', text: 'Understanding the question…', short: 'Understand', shape: 'simplex' },
  { stage: 'searching', text: 'Searching episodes…', short: 'Search', shape: 'swirl' },
  { stage: 'reading', text: 'Reading the conversation…', short: 'Read', shape: 'wave' },
  { stage: 'drafting', text: 'Drafting the answer…', short: 'Draft', shape: 'warp' },
  { stage: 'validating', text: 'Checking citations…', short: 'Check', shape: 'ripple' },
]

/**
 * What the agent is doing right now. The text is a polite live region (screen readers hear each
 * stage once); the dither on the right changes pattern with the stage and is decoration only.
 */
export function StatusLine({ stage }: { stage: StreamStage | null }) {
  const at = Math.max(
    0,
    STEPS.findIndex((s) => s.stage === (stage ?? 'planning')),
  )
  const step = STEPS[at]
  return (
    <div className="bg-card relative isolate overflow-hidden rounded-xl border">
      {/* the pattern fades in from the right so the words always sit on a clean field */}
      <Dither
        key={step.shape}
        shape={step.shape}
        size={4}
        speed={0.5}
        className="absolute inset-y-0 right-0 -z-10 w-2/5 [mask-image:linear-gradient(to_right,transparent,black_80%)] opacity-70"
      />
      <div className="space-y-3 px-4 py-4 sm:px-5">
        <p role="status" aria-live="polite" className="shimmer-text w-fit text-sm font-medium">
          {step.text}
        </p>
        <ol className="text-muted-foreground flex flex-wrap gap-x-4 gap-y-1 text-xs" aria-hidden>
          {STEPS.map((s, i) => (
            <li
              key={s.stage}
              className={cn(
                'flex items-center gap-1 transition-colors',
                i === at && 'text-foreground font-medium',
                i > at && 'opacity-50',
              )}
            >
              {i < at ? (
                <Check className="text-primary size-3" />
              ) : (
                <span
                  className={cn(
                    'size-1.5 rounded-full',
                    i === at ? 'bg-primary animate-pulse' : 'bg-current',
                  )}
                />
              )}
              {s.short}
            </li>
          ))}
        </ol>
      </div>
    </div>
  )
}
