import { initials } from '@/api/format'
import { cn } from '@/lib/utils'

const TONES = [
  'bg-indigo-100 text-indigo-900 dark:bg-indigo-400/20 dark:text-indigo-100',
  'bg-amber-100 text-amber-900 dark:bg-amber-400/20 dark:text-amber-100',
  'bg-emerald-100 text-emerald-900 dark:bg-emerald-400/20 dark:text-emerald-100',
  'bg-rose-100 text-rose-900 dark:bg-rose-400/20 dark:text-rose-100',
  'bg-sky-100 text-sky-900 dark:bg-sky-400/20 dark:text-sky-100',
]

function tone(name: string): string {
  let h = 0
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return TONES[h % TONES.length]
}

export function PersonAvatar({
  name,
  className,
  unknown,
}: {
  name: string
  className?: string
  unknown?: boolean
}) {
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex size-7 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold ring-2 ring-[var(--card)]',
        unknown ? 'bg-muted text-muted-foreground' : tone(name),
        className,
      )}
    >
      {unknown ? '?' : initials(name)}
    </span>
  )
}
