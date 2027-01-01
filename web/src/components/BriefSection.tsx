import type { Citation, EpisodeBrief } from '@/api/types'
import { CitationChip } from '@/components/CitationChip'

interface Props {
  brief: EpisodeBrief
  onCite: (c: Citation) => void
  onAsk: (question: string) => void
}

/** The episode in brief: a lede, cited points, and questions this episode can answer. */
export function BriefSection({ brief, onCite, onAsk }: Props) {
  return (
    <section aria-labelledby="brief-h" className="space-y-5" data-testid="brief">
      <h2 id="brief-h" className="sr-only">
        In brief
      </h2>
      <p className="font-serif text-xl leading-snug text-pretty sm:text-2xl">{brief.headline}</p>
      {brief.points.length > 0 && (
        <ul className="space-y-3">
          {brief.points.map((p, i) => (
            <li key={i} className="flex gap-3 text-[0.95rem] leading-relaxed">
              <span aria-hidden className="bg-primary mt-2.5 size-1.5 shrink-0 rounded-full" />
              <span>
                {p.text}
                {p.citations.map((c) => (
                  <CitationChip key={c.id} citation={c} n={c.id} onSelect={onCite} />
                ))}
              </span>
            </li>
          ))}
        </ul>
      )}
      {brief.questions.length > 0 && (
        <div className="space-y-2">
          <p className="text-muted-foreground text-sm">Ask this episode</p>
          <ul className="flex flex-wrap gap-2">
            {brief.questions.map((q) => (
              <li key={q.question}>
                <button
                  type="button"
                  onClick={() => onAsk(q.question)}
                  className="bg-secondary text-secondary-foreground hover:bg-accent focus-visible:ring-ring flex items-baseline gap-2 rounded-full px-3.5 py-1.5 text-sm transition-colors focus-visible:ring-[3px] focus-visible:outline-none"
                >
                  {q.question}
                  <span className="text-muted-foreground tabular text-xs">{q.timestamp_label}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
