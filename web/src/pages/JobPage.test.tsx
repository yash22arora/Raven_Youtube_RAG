import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { Route, Routes } from 'react-router'
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { API_URL } from '@/api/client'
import type { IngestJob } from '@/api/types'
import running from '@/mocks/fixtures/ingest-job-running.json'
import queuedRes from '@/mocks/fixtures/ingest-queued.json'
import { mockConfig } from '@/mocks/handlers'
import { ingestMock, resetMockJobs } from '@/mocks/ingest'
import { resetMockLimits } from '@/mocks/limits'
import { server } from '@/mocks/server'
import { renderWithProviders } from '@/test/utils'
import { JobPage } from './JobPage'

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

const runningJob = running as unknown as IngestJob
const queuedJob = (queuedRes as { job: IngestJob }).job

const sse = (event: string, job: IngestJob) => `event: ${event}\ndata: ${JSON.stringify(job)}\n\n`
const streamOf = (body: string) =>
  new HttpResponse(body, { headers: { 'Content-Type': 'text/event-stream' } })

function serve(job: IngestJob, event: 'job' | 'done' = 'job') {
  server.use(http.get(`${API_URL}/ingest/:id/events`, () => streamOf(sse(event, job))))
}

const show = () =>
  renderWithProviders(
    <Routes>
      <Route path="/jobs/:jobId" element={<JobPage />} />
    </Routes>,
    `/jobs/${runningJob.job_id}`,
  )

describe('JobPage', () => {
  it('renders each step state, with a clock and a bar on the running step', async () => {
    serve({ ...runningJob, started_at: new Date().toISOString() })
    show()
    const steps = await screen.findByRole('list', { name: 'Steps' })
    const rows = within(steps).getAllByRole('listitem')
    expect(rows).toHaveLength(8)
    expect(rows.map((r) => r.getAttribute('data-state'))).toEqual([
      'done',
      'done',
      'done',
      'running',
      'pending',
      'pending',
      'pending',
      'pending',
    ])
    expect(within(rows[2]).getByText('28 s')).toBeInTheDocument()
    expect(rows[3]).toHaveAttribute('aria-current', 'step')
    expect(within(rows[3]).getByRole('progressbar')).toHaveAttribute('aria-valuenow', '42')
    expect(
      within(rows[3]).getByText(
        'The slow part: pyannote is speed-listening to the whole episode, far faster than any human could.',
      ),
    ).toBeInTheDocument()
  })

  it('shows no bar when the running step cannot report progress', async () => {
    const steps = runningJob.steps.map((s) =>
      s.name === 'diarize'
        ? { ...s, state: 'done' as const, ms: 1000 }
        : s.name === 'name'
          ? { ...s, state: 'running' as const }
          : s,
    )
    serve({ ...runningJob, stage: 'name', stage_progress: null, message: null, steps })
    show()
    await screen.findByRole('list', { name: 'Steps' })
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })

  it('says the home machine is offline while queued', async () => {
    serve({
      ...queuedJob,
      queue_position: 3,
      worker_last_seen: new Date(Date.now() - 25 * 60_000).toISOString(),
    })
    show()
    // the text is also announced through a hidden live region
    expect((await screen.findAllByText('3rd in line')).length).toBeGreaterThan(0)
    expect(
      screen.getByText(/which is offline right now \(last seen 25 min ago\)/),
    ).toBeInTheDocument()
  })

  it('says "starting soon" when the machine is online', async () => {
    serve({ ...queuedJob, worker_online: true })
    show()
    expect((await screen.findAllByText('Next in line')).length).toBeGreaterThan(0)
    expect(screen.getByText('Starting soon.')).toBeInTheDocument()
  })

  it('offers to open the episode once done, and keeps the steps', async () => {
    const steps = runningJob.steps.map((s) => ({
      ...s,
      state: 'done' as const,
      ms: 1000,
      started_at: null,
    }))
    serve(
      {
        ...runningJob,
        status: 'done',
        stage_progress: null,
        steps,
        video_id: 'v4GN1q7HX1Y',
        message: 'Ready.',
      },
      'done',
    )
    show()
    const open = await screen.findByRole('link', { name: 'Open the episode' })
    expect(open).toHaveAttribute('href', '/episodes/v4GN1q7HX1Y')
    expect(screen.getByRole('list', { name: 'Steps' })).toBeInTheDocument()
  })

  it('shows why a video was rejected', async () => {
    const steps = runningJob.steps.map((s, i) => ({
      ...s,
      state: i === 0 ? ('rejected' as const) : ('pending' as const),
      ms: null,
      started_at: null,
    }))
    serve({
      ...runningJob,
      status: 'rejected',
      stage: 'check',
      stage_progress: null,
      steps,
      message: 'This video is over 4.5 hours long.',
    })
    show()
    expect(await screen.findByRole('alert')).toHaveTextContent('This video is over 4.5 hours long.')
    expect(screen.getByRole('link', { name: 'Try another video' })).toBeInTheDocument()
  })

  it('reopens the stream when it ends before the job does', async () => {
    let opened = 0
    server.use(
      http.get(`${API_URL}/ingest/:id/events`, () => {
        opened += 1
        return streamOf(
          sse(
            'job',
            opened === 1 ? runningJob : { ...runningJob, status: 'done', video_id: 'v4GN1q7HX1Y' },
          ),
        )
      }),
    )
    show()
    await screen.findByRole('list', { name: 'Steps' })
    await waitFor(() => expect(opened).toBeGreaterThanOrEqual(2), { timeout: 3000 })
    expect(await screen.findByRole('link', { name: 'Open the episode' })).toBeInTheDocument()
  })

  it('shows the not-found page for an unknown job', async () => {
    server.use(
      http.get(`${API_URL}/ingest/:id/events`, () =>
        HttpResponse.json({ detail: 'no job' }, { status: 404 }),
      ),
    )
    show()
    expect(await screen.findByText('Page not found')).toBeInTheDocument()
  })
})
