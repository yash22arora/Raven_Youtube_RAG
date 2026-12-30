import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { TooltipProvider } from '@/components/ui/tooltip'
import { AttributionBadge } from './AttributionBadge'

const r = (a: 'verified' | 'probable' | 'unknown') =>
  render(
    <TooltipProvider>
      <AttributionBadge attribution={a} />
    </TooltipProvider>,
  )

describe('AttributionBadge', () => {
  it('verified is solid', () => {
    r('verified')
    expect(screen.getByText('verified').closest('[data-attribution]')).toHaveAttribute(
      'data-attribution',
      'verified',
    )
  })
  it('probable is outlined and labelled probable', () => {
    r('probable')
    const el = screen.getByText('probable').closest('[data-attribution]')
    expect(el).toHaveAttribute('data-attribution', 'probable')
    expect(el?.getAttribute('data-variant')).toBe('outline')
  })
  it('unknown says unknown speaker, never a name', () => {
    r('unknown')
    expect(screen.getByText('unknown speaker')).toBeInTheDocument()
  })
})
