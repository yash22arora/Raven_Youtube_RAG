import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { Citation } from '@/api/types'
import answered from '@/mocks/fixtures/ask-answered.json'
import { TooltipProvider } from '@/components/ui/tooltip'
import { SourceCard } from './SourceCard'

const base = (answered.citations as unknown as Citation[])[0]
const wrap = (c: Citation, onSeek = vi.fn()) =>
  render(
    <TooltipProvider>
      <SourceCard citation={c} onSeek={onSeek} />
    </TooltipProvider>,
  )

describe('SourceCard', () => {
  it('shows the speaker, role and the quote as a pull quote', () => {
    wrap(base)
    expect(screen.getAllByText('Raj Shamani').length).toBeGreaterThan(0)
    expect(screen.getByText('host')).toBeInTheDocument()
    expect(document.querySelector('blockquote')).toHaveTextContent('Do you think checking CIBIL')
  })

  it('never shows a guessed name for an unknown speaker', () => {
    wrap({ ...base, speaker: { name: 'Somebody Guessed', attribution: 'unknown', role: null } })
    expect(screen.queryByText('Somebody Guessed')).not.toBeInTheDocument()
    expect(screen.getAllByText(/unknown speaker/i).length).toBeGreaterThan(0)
  })

  it('falls back to speaker-tagged excerpt lines when there is no quote', () => {
    wrap({ ...base, quote: null })
    expect(screen.getByText('Raj Shamani:')).toBeInTheDocument()
  })

  it('the time button seeks', async () => {
    const onSeek = vi.fn()
    wrap(base, onSeek)
    await userEvent.click(screen.getByRole('button', { name: /play from 14:43/i }))
    expect(onSeek).toHaveBeenCalledWith(base)
  })
})
