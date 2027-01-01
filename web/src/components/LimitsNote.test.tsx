import { screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { API_URL } from '@/api/client'
import { limitsMock, resetMockLimits } from '@/mocks/limits'
import { server } from '@/mocks/server'
import { renderWithProviders } from '@/test/utils'
import { LimitsNote } from './LimitsNote'

beforeAll(() => server.listen())
afterEach(() => {
  server.resetHandlers()
  resetMockLimits()
})
afterAll(() => server.close())

describe('LimitsNote', () => {
  it('says how many questions are left', async () => {
    renderWithProviders(<LimitsNote />)
    expect(await screen.findByText('10 questions left today')).toBeInTheDocument()
  })

  it('uses the singular for the last one', async () => {
    limitsMock.state.questions_left = 1
    renderWithProviders(<LimitsNote />)
    expect(await screen.findByText('1 question left today')).toBeInTheDocument()
  })

  it('says when it resets once none are left, and that cached answers are free', async () => {
    limitsMock.state.questions_left = 0
    renderWithProviders(<LimitsNote />)
    const note = await screen.findByTestId('limits-note')
    expect(note).toHaveTextContent(/No new questions left today/)
    expect(note).toHaveTextContent(/still free/)
  })

  it('shows nothing when limits are off', async () => {
    server.use(
      http.get(`${API_URL}/limits`, () =>
        HttpResponse.json({ ...limitsMock.state, enabled: false }),
      ),
    )
    renderWithProviders(<LimitsNote />)
    await new Promise((r) => setTimeout(r, 100))
    expect(screen.queryByTestId('limits-note')).not.toBeInTheDocument()
  })
})
