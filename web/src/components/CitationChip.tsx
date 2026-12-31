import type { Citation } from '@/api/types'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { speakerLabel } from '@/lib/speaker'

interface Props {
  citation: Citation | undefined
  n: number
  onSelect: (c: Citation) => void
}

/** Inline [n] chip. Hover or focus: a preview. Click: scroll to the card and seek. */
export function CitationChip({ citation, n, onSelect }: Props) {
  const chip = (
    <button
      type="button"
      data-testid={`cite-${n}`}
      disabled={!citation}
      onClick={() => citation && onSelect(citation)}
      aria-label={
        citation
          ? `Source ${n}: ${speakerLabel(citation)} at ${citation.timestamp_label}`
          : `Source ${n}`
      }
      className="bg-accent text-accent-foreground hover:bg-primary hover:text-primary-foreground focus-visible:ring-ring tabular mr-px ml-1 inline-flex h-[1.35em] min-w-[1.5em] -translate-y-px items-center justify-center rounded-md px-1 align-baseline font-sans text-[0.72em] leading-none font-semibold transition-colors focus-visible:ring-[3px] focus-visible:outline-none disabled:opacity-60"
    >
      {n}
    </button>
  )
  if (!citation) return chip
  return (
    <Tooltip>
      <TooltipTrigger asChild>{chip}</TooltipTrigger>
      <TooltipContent side="top" className="max-w-xs space-y-1 px-3 py-2 text-left font-sans">
        <p className="text-xs font-semibold">
          {speakerLabel(citation)}{' '}
          <span className="tabular font-normal opacity-70">{citation.timestamp_label}</span>
        </p>
        <p className="font-serif text-sm leading-snug">
          {citation.quote
            ? `“${citation.quote}”`
            : truncate(stripSpeakerTags(citation.excerpt), 160)}
        </p>
        <p className="text-[11px] opacity-70">Click to jump to the source and play</p>
      </TooltipContent>
    </Tooltip>
  )
}

function truncate(s: string, n: number) {
  return s.length > n ? s.slice(0, n).trimEnd() + '…' : s
}

function stripSpeakerTags(s: string) {
  return s.replace(/\[[^\]]+\]\s*/g, '')
}
