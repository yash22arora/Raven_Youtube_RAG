import type { Citation } from '@/api/types'

/** The name to show for a citation's speaker. Unknown stays unknown, never a guess. */
export function speakerLabel(c: Citation): string {
  const s = c.speaker
  if (!s || s.attribution === 'unknown') return 'Unknown speaker'
  return s.name
}

export interface ExcerptLine {
  speaker: string | null
  text: string
}

/** Split "[Name] words... [Other] words..." into speaker-tagged lines. */
export function parseExcerpt(excerpt: string): ExcerptLine[] {
  const lines: ExcerptLine[] = []
  const re = /\[([^\]]+)\]\s*([^[]*)/g
  let m: RegExpExecArray | null
  let last = 0
  while ((m = re.exec(excerpt))) {
    if (m.index > last && excerpt.slice(last, m.index).trim()) {
      lines.push({ speaker: null, text: excerpt.slice(last, m.index).trim() })
    }
    lines.push({ speaker: m[1].trim(), text: m[2].trim() })
    last = re.lastIndex
  }
  if (!lines.length && excerpt.trim()) lines.push({ speaker: null, text: excerpt.trim() })
  return lines
}
