import { CircleAlert, CircleCheck, ShieldQuestion, Wrench } from 'lucide-react'
import { formatCost } from '@/api/format'
import type { Usage, Validation } from '@/api/types'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'

const LABEL: Record<Validation['status'], { text: string; icon: typeof CircleCheck }> = {
  passed: { text: 'Citations checked', icon: CircleCheck },
  repaired: { text: 'Citations repaired', icon: Wrench },
  skipped: { text: 'Citation check not run', icon: ShieldQuestion },
  failed: { text: 'Citation check failed', icon: CircleAlert },
}

/** Developer-facing footnote; the issues sit in a popover, closed by default. */
export function ValidationNote({ validation }: { validation: Validation }) {
  const { text, icon: Icon } = LABEL[validation.status]
  const body = (
    <span className="inline-flex items-center gap-1.5">
      <Icon className="size-3.5" aria-hidden />
      {text}
      {validation.issues.length > 0 && (
        <span className="tabular">
          {' · '}
          {validation.issues.length} {validation.issues.length === 1 ? 'issue' : 'issues'}
        </span>
      )}
    </span>
  )
  if (!validation.issues.length) {
    return <span className="text-muted-foreground text-xs">{body}</span>
  }
  return (
    <Popover>
      <PopoverTrigger className="text-muted-foreground hover:text-foreground text-xs underline decoration-dotted underline-offset-4">
        {body}
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 text-xs">
        <p className="mb-2 font-semibold">Validation issues</p>
        <ul className="space-y-2">
          {validation.issues.map((i, k) => (
            <li key={k}>
              <code className="bg-muted rounded px-1">{i.code}</code>{' '}
              <span className="text-muted-foreground">claim {i.claim_id}</span>
              <p className="mt-0.5">{i.detail}</p>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}

export function UsageLine({ usage }: { usage: Usage }) {
  return (
    <span className="text-muted-foreground tabular text-[11px]">
      {usage.model} {'·'} {formatCost(usage.cost_usd)} {'·'} {(usage.latency_ms / 1000).toFixed(1)}{' '}
      s{' · '}
      {usage.input_tokens + usage.output_tokens} tokens
    </span>
  )
}
