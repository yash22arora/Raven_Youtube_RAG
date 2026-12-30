import { Link } from 'react-router'
import { Compass } from 'lucide-react'
import { EXAMPLE_QUESTIONS } from '@/lib/examples'

export function AbstainedState({ answer }: { answer?: string }) {
  return (
    <section
      data-testid="abstained"
      className="bg-card rounded-2xl border border-dashed p-8 text-center"
    >
      <Compass className="text-muted-foreground mx-auto size-8" aria-hidden />
      <h2 className="mt-4 font-serif text-2xl">Not discussed in these episodes</h2>
      <p className="text-muted-foreground mx-auto mt-2 max-w-md text-sm leading-relaxed">
        {answer ?? 'I could not find this in the episodes I have.'} Try rephrasing, naming the
        person or topic, or ask one of these instead.
      </p>
      <ul className="mt-5 flex flex-wrap justify-center gap-2">
        {EXAMPLE_QUESTIONS.map((q) => (
          <li key={q}>
            <Link
              to={`/ask?q=${encodeURIComponent(q)}`}
              className="bg-secondary hover:bg-accent focus-visible:ring-ring inline-block rounded-full px-3 py-1.5 text-sm transition-colors focus-visible:ring-[3px] focus-visible:outline-none"
            >
              {q}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  )
}
