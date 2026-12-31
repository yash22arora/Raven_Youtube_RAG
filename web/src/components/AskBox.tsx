import { ArrowUp } from 'lucide-react'
import { useId, useState } from 'react'
import { Button } from '@/components/ui/button'

interface Props {
  onSubmit: (q: string) => void
  placeholder?: string
  initial?: string
  size?: 'lg' | 'md'
  autoFocus?: boolean
  label?: string
}

export function AskBox({
  onSubmit,
  placeholder,
  initial = '',
  size = 'lg',
  autoFocus,
  label,
}: Props) {
  const [q, setQ] = useState(initial)
  const id = useId()
  const submit = () => {
    const v = q.trim()
    if (v) onSubmit(v)
  }
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
      className="bg-card focus-within:border-ring focus-within:ring-ring/30 flex items-end gap-2 rounded-2xl border p-2 shadow-xs transition focus-within:ring-[3px]"
    >
      <label htmlFor={id} className="sr-only">
        {label ?? 'Your question'}
      </label>
      <textarea
        id={id}
        value={q}
        autoFocus={autoFocus}
        rows={size === 'lg' ? 2 : 1}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault()
            submit()
          }
        }}
        placeholder={placeholder ?? 'Ask anything about these episodes'}
        className={`placeholder:text-muted-foreground min-w-0 flex-1 resize-none bg-transparent px-3 py-2 outline-none ${size === 'lg' ? 'text-lg' : 'text-base'}`}
      />
      <Button
        type="submit"
        size="icon"
        className="size-10 shrink-0 rounded-xl"
        disabled={!q.trim()}
        aria-label="Ask"
      >
        <ArrowUp className="size-5" />
      </Button>
    </form>
  )
}
