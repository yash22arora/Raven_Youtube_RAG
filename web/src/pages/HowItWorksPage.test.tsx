import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { HowItWorksPage } from '@/pages/HowItWorksPage'
import { renderWithProviders } from '@/test/utils'

describe('HowItWorksPage', () => {
  it('shows where a new video stops when the pipeline runs on a cloud server', async () => {
    renderWithProviders(<HowItWorksPage />)
    expect(screen.queryByText('Blocked by YouTube')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Cloud server' }))
    expect(screen.getAllByText('Blocked by YouTube')).toHaveLength(2)
    expect(screen.getAllByText('Never starts').length).toBeGreaterThan(0)

    await userEvent.click(screen.getByRole('button', { name: 'Home laptop' }))
    expect(screen.queryByText('Blocked by YouTube')).not.toBeInTheDocument()
  })

  it('shows only the description of the selected ask step', async () => {
    renderWithProviders(<HowItWorksPage />)
    expect(screen.getByText(/turned into searches/)).toBeInTheDocument()
    expect(screen.queryByText(/matched word for word/)).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Check' }))
    // the old description fades out before the new one fades in
    expect(await screen.findByText(/matched word for word/)).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText(/turned into searches/)).not.toBeInTheDocument())
  })
})
