import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { mockConfig } from '@/mocks/handlers'
import { resetMockLimits } from '@/mocks/limits'
import { server } from '@/mocks/server'
import { renderWithProviders } from '@/test/utils'
import { AskPage } from './AskPage'

beforeAll(() => {
  mockConfig.stageDelayMs = 0
  server.listen()
})
afterEach(() => {
  server.resetHandlers()
  resetMockLimits()
})
afterAll(() => server.close())

describe('AskPage (mock API)', () => {
  it('streams an answer; clicking a citation chip highlights its card and seeks the player', async () => {
    renderWithProviders(<AskPage />, '/ask?q=Does%20checking%20my%20CIBIL%20score%20lower%20it%3F')
    const answer = await screen.findByTestId('answer', {}, { timeout: 5000 })
    await waitFor(() => expect(answer).toHaveTextContent('does not lower it'))
    expect(await screen.findByTestId('source-2')).toBeInTheDocument()

    await userEvent.click(screen.getByTestId('cite-2'))

    expect(screen.getByTestId('source-2')).toHaveAttribute('data-highlighted', 'true')
    const frame = document.querySelector('iframe')
    expect(frame?.getAttribute('src')).toContain('/embed/YRCwfsryyLg')
    expect(frame?.getAttribute('src')).toContain('start=896')
  })

  it('shows the validation footnote as not run when skipped', async () => {
    renderWithProviders(<AskPage />, '/ask?q=credit%20score')
    expect(await screen.findByText('Citation check not run')).toBeInTheDocument()
  })

  it('shows the calm abstained state with no sources', async () => {
    renderWithProviders(<AskPage />, '/ask?q=best%20pasta%20recipe')
    expect(await screen.findByTestId('abstained')).toHaveTextContent(
      'Not discussed in these episodes',
    )
    expect(screen.queryByTestId('source-1')).not.toBeInTheDocument()
  })

  it('shows an error state with retry when the stream fails', async () => {
    renderWithProviders(<AskPage />, '/ask?q=please%20fail')
    expect(await screen.findByRole('alert')).toHaveTextContent('failed on purpose')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('shows a daily limit as a limit, with when it lifts and no retry button', async () => {
    renderWithProviders(<AskPage />, '/ask?q=this%20is%20over%20the%20limit')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Daily limit reached')
    expect(alert).toHaveTextContent('You have used your 10 questions for today.')
    expect(alert).toHaveTextContent(/You can ask again (today|tomorrow) at/)
    expect(screen.queryByRole('button', { name: 'Try again' })).not.toBeInTheDocument()
  })

  it('says Raven is resting when the shared budget is spent', async () => {
    renderWithProviders(<AskPage />, '/ask?q=raven%20is%20resting')
    expect(await screen.findByRole('alert')).toHaveTextContent('Raven is resting')
  })
})
