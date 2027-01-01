import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { Route, Routes } from 'react-router'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { API_URL } from '@/api/client'
import { mockConfig } from '@/mocks/handlers'
import { ingestMock, resetMockJobs } from '@/mocks/ingest'
import { resetMockLimits } from '@/mocks/limits'
import { limitsMock } from '@/mocks/limits'
import { server } from '@/mocks/server'
import { renderWithProviders } from '@/test/utils'
import { AddVideoBox } from './AddVideoBox'

beforeAll(() => {
  mockConfig.stageDelayMs = 0
  ingestMock.tickMs = 0
  server.listen()
})
afterEach(() => {
  server.resetHandlers()
  resetMockJobs()
  resetMockLimits()
})
afterAll(() => server.close())

function setup() {
  renderWithProviders(
    <Routes>
      <Route path="/" element={<AddVideoBox />} />
      <Route path="/jobs/:jobId" element={<p>job page</p>} />
      <Route path="/episodes/:videoId" element={<p>episode page</p>} />
    </Routes>,
  )
}

async function paste(url: string) {
  await userEvent.type(screen.getByLabelText('YouTube link'), url)
  await userEvent.click(screen.getByRole('button', { name: 'Add episode' }))
}

describe('AddVideoBox', () => {
  it('keeps the button off until there is a link', () => {
    setup()
    expect(screen.getByRole('button', { name: 'Add episode' })).toBeDisabled()
  })

  it('sends a queued video to its progress page', async () => {
    setup()
    await paste('https://www.youtube.com/watch?v=v4GN1q7HX1Y')
    expect(await screen.findByText('job page')).toBeInTheDocument()
  })

  it('sends a video that is already in the library to its episode', async () => {
    setup()
    await paste('https://www.youtube.com/watch?v=YRCwfsryyLg')
    expect(await screen.findByText('episode page')).toBeInTheDocument()
  })

  it('shows the server sentence for a link it refuses', async () => {
    setup()
    await paste('https://www.youtube.com/shorts/abcdefghijk')
    expect(await screen.findByRole('alert')).toHaveTextContent("Shorts aren't supported")
  })

  it('shows the limit message with when it resets', async () => {
    const retry = new Date(Date.now() + 86_400_000).toISOString()
    server.use(
      http.post(`${API_URL}/ingest`, () =>
        HttpResponse.json(
          {
            outcome: 'limited',
            youtube_video_id: 'abcdefghijk',
            message: 'You can add 1 new video a day.',
            job: null,
            retry_at: retry,
          },
          { status: 429 },
        ),
      ),
    )
    setup()
    await paste('https://www.youtube.com/watch?v=abcdefghijk')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('You can add 1 new video a day.')
    expect(alert).toHaveTextContent(/You can add another tomorrow at/)
  })

  it("is paused, with a note, once today's video is used", async () => {
    limitsMock.state.new_videos_left = 0
    setup()
    expect(await screen.findByText(/You have added today's video/)).toBeInTheDocument()
    expect(screen.getByLabelText('YouTube link')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Add episode' })).toBeDisabled()
  })

  it('is paused while Raven rests', async () => {
    limitsMock.state.resting = true
    setup()
    expect(await screen.findByText(/used today's budget/)).toBeInTheDocument()
    expect(screen.getByLabelText('YouTube link')).toBeDisabled()
  })

  it('shows the 503 sentence with when to try again', async () => {
    setup()
    await paste('https://www.youtube.com/watch?v=restingAAAA')
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Raven has used')
    expect(alert).toHaveTextContent(/Try again (today|tomorrow) at/)
  })
})
