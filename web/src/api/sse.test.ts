import { describe, expect, it } from 'vitest'
import recorded from '@/mocks/fixtures/ask-stream.txt?raw'
import { SseParser } from './sse'
import type { StreamEvent } from './types'

function parseAll(chunks: string[]): StreamEvent[] {
  const p = new SseParser()
  const out = chunks.flatMap((c) => p.push(c))
  return [...out, ...p.flush()]
}

describe('SseParser on the recorded stream', () => {
  const events = parseAll([recorded])

  it('yields statuses, one answer, citations, then done', () => {
    const names = events.map((e) => e.event)
    expect(names.slice(0, 6)).toEqual(Array(6).fill('status'))
    expect(names.filter((n) => n === 'answer')).toHaveLength(1)
    expect(names.filter((n) => n === 'citation')).toHaveLength(3)
    expect(names.at(-1)).toBe('done')
  })

  it('carries the stage names in order', () => {
    const stages = events.flatMap((e) => (e.event === 'status' ? [e.data.stage] : []))
    expect(stages).toEqual(['planning', 'searching', 'reading', 'drafting', 'validating', 'done'])
  })

  it('gives the same events when the bytes arrive in awkward pieces', () => {
    const pieces: string[] = []
    for (let i = 0; i < recorded.length; i += 7) pieces.push(recorded.slice(i, i + 7))
    expect(parseAll(pieces)).toEqual(events)
  })

  it('done carries the full response', () => {
    const done = events.at(-1)
    expect(done?.event === 'done' && done.data.citations.map((c) => c.id)).toEqual([1, 2, 3])
  })
})

describe('SseParser edge cases', () => {
  it('handles CRLF and ignores comments', () => {
    const evs = parseAll([': keep-alive\r\n\r\nevent: error\r\ndata: {"message":"boom"}\r\n\r\n'])
    expect(evs).toEqual([{ event: 'error', data: { message: 'boom' } }])
  })

  it('flushes a final event with no trailing blank line', () => {
    expect(parseAll(['event: status\ndata: {"stage":"done"}'])).toEqual([
      { event: 'status', data: { stage: 'done' } },
    ])
  })

  it('skips malformed JSON instead of throwing', () => {
    expect(parseAll(['event: answer\ndata: {oops\n\n'])).toEqual([])
  })
})
