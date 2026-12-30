import { describe, expect, it } from 'vitest'
import { formatDuration, formatTimestamp, initials } from '@/api/format'
import { splitSentences } from './sentences'
import { parseExcerpt } from './speaker'

describe('format', () => {
  it('timestamps', () => {
    expect(formatTimestamp(883.9)).toBe('14:43')
    expect(formatTimestamp(5)).toBe('0:05')
    expect(formatTimestamp(3725)).toBe('1:02:05')
  })
  it('durations and initials', () => {
    expect(formatDuration(3549)).toBe('59 min')
    expect(formatDuration(5400)).toBe('1 h 30 min')
    expect(initials('Raj Shamani')).toBe('RS')
    expect(initials('Badshah')).toBe('B')
  })
})

describe('splitSentences', () => {
  it('keeps citation markers with their sentence', () => {
    expect(splitSentences('Raj asked it [1]. Bhavesh said no [2][3]. Done.')).toEqual([
      'Raj asked it [1].',
      'Bhavesh said no [2][3].',
      'Done.',
    ])
  })
  it('keeps a marker that follows the full stop with its sentence', () => {
    expect(splitSentences('It does not change. [1] Bhavesh agreed. [2]')).toEqual([
      'It does not change. [1]',
      'Bhavesh agreed. [2]',
    ])
  })
})

describe('parseExcerpt', () => {
  it('splits speaker-tagged lines', () => {
    expect(parseExcerpt('[A B] hello there. [C D] hi')).toEqual([
      { speaker: 'A B', text: 'hello there.' },
      { speaker: 'C D', text: 'hi' },
    ])
  })
  it('keeps untagged text', () => {
    expect(parseExcerpt('just words')).toEqual([{ speaker: null, text: 'just words' }])
  })
})
