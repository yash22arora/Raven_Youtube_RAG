import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { Layout } from '@/components/Layout'
import { renderWithProviders } from '@/test/utils'

describe('Layout', () => {
  it('says which languages work today', () => {
    renderWithProviders(<Layout />)
    expect(screen.getByText(/English conversations for now/)).toHaveTextContent(
      'Hinglish and Hindi are next',
    )
  })
})
