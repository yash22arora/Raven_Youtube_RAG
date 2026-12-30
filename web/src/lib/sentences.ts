/** Split a paragraph into sentences without breaking "[1]" markers or abbreviations too eagerly. */
export function splitSentences(paragraph: string): string[] {
  const parts = paragraph.split(/(?<=[.!?](?:\s?\[\d+\])*)\s+(?=[A-Z"'“(])/)
  return parts.map((s) => s.trim()).filter(Boolean)
}
