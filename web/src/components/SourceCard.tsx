import { Play } from 'lucide-react'
import type { Citation } from '@/api/types'
import { AttributionBadge } from '@/components/AttributionBadge'
import { PersonAvatar } from '@/components/PersonAvatar'
import { Button } from '@/components/ui/button'
import { parseExcerpt, speakerLabel } from '@/lib/speaker'
import { cn } from '@/lib/utils'

interface Props {
  citation: Citation
  highlighted?: boolean
  onSeek: (c: Citation) => void
}

export function SourceCard({ citation: c, highlighted, onSeek }: Props) {
  const unknown = !c.speaker || c.speaker.attribution === 'unknown'
  const lines = parseExcerpt(c.excerpt)
  return (
    <article
      id={`source-${c.id}`}
      data-testid={`source-${c.id}`}
      data-highlighted={highlighted ? 'true' : undefined}
      className={cn(
        'bg-card scroll-mt-24 rounded-xl border p-4 transition-shadow duration-500',
        highlighted && 'ring-primary/60 ring-2',
      )}
    >
      <header className="flex items-start gap-3">
        <span className="bg-accent text-accent-foreground tabular mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-md text-xs font-semibold">
          {c.id}
        </span>
        <PersonAvatar name={c.speaker?.name ?? ''} unknown={unknown} className="size-8" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-sm font-semibold">{speakerLabel(c)}</span>
            <AttributionBadge attribution={c.speaker?.attribution ?? 'unknown'} />
            {c.speaker?.role && (
              <span className="text-muted-foreground text-xs capitalize">{c.speaker.role}</span>
            )}
          </div>
        </div>
      </header>

      <div className="mt-3">
        {c.quote ? (
          <blockquote className="border-primary/40 border-l-2 pl-4 font-serif text-[1.0625rem] leading-relaxed italic">
            {'“'}
            {c.quote}
            {'”'}
          </blockquote>
        ) : (
          <div className="space-y-1.5 text-sm leading-relaxed">
            {lines.map((l, i) => (
              <p key={i}>
                {l.speaker && <span className="text-foreground font-semibold">{l.speaker}: </span>}
                <span className="text-muted-foreground">{l.text}</span>
              </p>
            ))}
          </div>
        )}
      </div>

      <footer className="mt-4 flex items-center justify-between gap-3">
        <div className="min-w-0 text-xs">
          <p className="text-foreground/80 line-clamp-1">{c.video_title}</p>
          <p className="text-muted-foreground">{c.channel}</p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => onSeek(c)}
          aria-label={`Play from ${c.timestamp_label}`}
          className="tabular shrink-0 gap-1.5 rounded-full"
        >
          <Play className="size-3 fill-current" aria-hidden />
          {c.timestamp_label}
        </Button>
      </footer>
    </article>
  )
}
