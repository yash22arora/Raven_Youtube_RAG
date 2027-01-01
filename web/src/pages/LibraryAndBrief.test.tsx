import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { Route, Routes } from 'react-router'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { API_URL } from '@/api/client'
import type { IngestJob, VideoDetail } from '@/api/types'
import queuedRes from '@/mocks/fixtures/ingest-queued.json'
import running from '@/mocks/fixtures/ingest-job-running.json'
import detail from '@/mocks/fixtures/video-detail.json'
import { mockConfig } from '@/mocks/handlers'
import { ingestMock, resetMockJobs } from '@/mocks/ingest'
import { resetMockLimits } from '@/mocks/limits'
import { server } from '@/mocks/server'
import { renderWithProviders } from '@/test/utils'
import { EpisodePage } from './EpisodePage'
import { HomePage } from './HomePage'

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

const home = () =>
  renderWithProviders(
    <Routes>
      <Route path="/" element={<HomePage />} />
    </Routes>,
  )

describe('library processing cards', () => {
  it('shows queued and running jobs, and not ones that failed', async () => {
    const queued = (queuedRes as { job: IngestJob }).job
    const failed = { ...queued, job_id: 'failedjob', status: 'failed' as const }
    server.use(
      http.get(`${API_URL}/ingest`, () =>
        HttpResponse.json([
          queued,
          { ...(running as unknown as IngestJob), job_id: 'runningjob' },
          failed,
        ]),
      ),
    )
    home()
    expect(await screen.findByTestId(`job-${queued.job_id}`)).toHaveAttribute(
      'href',
      `/jobs/${queued.job_id}`,
    )
    expect(screen.getByText('Finding who speaks when')).toBeInTheDocument()
    expect(screen.queryByTestId('job-failedjob')).not.toBeInTheDocument()
  })

  it('shows nothing extra when no job is active', async () => {
    server.use(http.get(`${API_URL}/ingest`, () => HttpResponse.json([])))
    home()
    await screen.findByText('Episode library')
    await waitFor(() => expect(screen.queryByText('In line')).not.toBeInTheDocument())
  })
})

describe('episode brief', () => {
  const show = () =>
    renderWithProviders(
      <Routes>
        <Route path="/episodes/:videoId" element={<EpisodePage />} />
        <Route path="/ask" element={<p>ask page</p>} />
      </Routes>,
      '/episodes/YRCwfsryyLg',
    )

  it('renders the headline, cited points and question chips', async () => {
    show()
    const brief = await screen.findByTestId('brief')
    expect(brief).toHaveTextContent('Bhavesh Jain, CEO of CIBIL')
    expect(screen.getByTestId('cite-1')).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole('button', { name: /Does checking my own CIBIL score lower it\?/ }),
    )
    expect(await screen.findByText('ask page')).toBeInTheDocument()
  })

  it('leaves the section out when there is no brief', async () => {
    server.use(
      http.get(`${API_URL}/videos/:id`, () =>
        HttpResponse.json({ ...(detail as unknown as VideoDetail), brief: null }),
      ),
    )
    show()
    await screen.findByText('Speakers')
    expect(screen.queryByTestId('brief')).not.toBeInTheDocument()
  })
})
