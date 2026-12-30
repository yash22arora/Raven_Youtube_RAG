import type { StreamEvent } from './types'

/** Incremental parser for text/event-stream. Feed chunks; get complete events back. */
export class SseParser {
  private buffer = ''

  push(chunk: string): StreamEvent[] {
    // Normalise on the whole buffer: a CRLF can be split across two chunks.
    this.buffer = (this.buffer + chunk).replace(/\r\n/g, '\n')
    const out: StreamEvent[] = []
    let idx: number
    while ((idx = this.buffer.indexOf('\n\n')) !== -1) {
      const block = this.buffer.slice(0, idx)
      this.buffer = this.buffer.slice(idx + 2)
      const ev = parseBlock(block)
      if (ev) out.push(ev)
    }
    return out
  }

  /** Flush a trailing event that had no blank line after it. */
  flush(): StreamEvent[] {
    const rest = this.buffer.trim()
    this.buffer = ''
    if (!rest) return []
    const ev = parseBlock(rest)
    return ev ? [ev] : []
  }
}

function parseBlock(block: string): StreamEvent | null {
  let event = 'message'
  const data: string[] = []
  for (const line of block.split('\n')) {
    if (!line || line.startsWith(':')) continue
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    const value = colon === -1 ? '' : line.slice(colon + 1).replace(/^ /, '')
    if (field === 'event') event = value
    else if (field === 'data') data.push(value)
  }
  if (!data.length) return null
  try {
    return { event, data: JSON.parse(data.join('\n')) } as StreamEvent
  } catch {
    return null
  }
}

/** Read a fetch Response body as SSE, calling onEvent for each event. */
export async function readSse(
  res: Response,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (!res.body) throw new Error('The response has no body')
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  const parser = new SseParser()
  try {
    for (;;) {
      if (signal?.aborted) return
      const { done, value } = await reader.read()
      if (done) break
      for (const e of parser.push(decoder.decode(value, { stream: true }))) onEvent(e)
    }
    for (const e of parser.flush()) onEvent(e)
  } finally {
    reader.releaseLock()
  }
}
