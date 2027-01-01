import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { Route, Routes } from 'react-router'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from 'vitest'
import { API_URL } from '@/api/client'
import type { IngestJob } from '@/api/types'
import { getAdminToken, setAdminToken } from '@/lib/admin'
import running from '@/mocks/fixtures/ingest-job-running.json'
import { adminMock, MOCK_ADMIN_TOKEN, resetMockAdmin } from '@/mocks/admin'
import { mockConfig } from '@/mocks/handlers'
import { ingestMock, resetMockJobs } from '@/mocks/ingest'
import { resetMockLimits } from '@/mocks/limits'
import { server } from '@/mocks/server'
import { renderWithProviders } from '@/test/utils'
import { AdminPage } from './AdminPage'
import { EpisodePage } from './EpisodePage'
import { JobPage } from './JobPage'

beforeAll(() => {
  mockConfig.stageDelayMs = 0
  ingestMock.tickMs = 0
  server.listen()
})
beforeEach(() => localStorage.clear())
afterEach(() => {
  server.resetHandlers()
  server.events.removeAllListeners()
  resetMockJobs()
  resetMockLimits()
  resetMockAdmin()
  setAdminToken(null)
})
afterAll(() => server.close())

const EPISODE = adminMock.view.video_id

const episode = () =>
  renderWithProviders(
    <Routes>
      <Route path="/episodes/:videoId" element={<EpisodePage />} />
    </Routes>,
    `/episodes/${EPISODE}`,
  )

const posts: { label: string; body: { name: string; same_person?: boolean } }[] = []
function recordPosts() {
  posts.length = 0
  server.events.on('request:start', async ({ request }) => {
    if (request.method === 'POST' && request.url.includes('/admin/'))
      posts.push({
        label: request.url.split('/').pop()!,
        body: await request.clone().json(),
      })
  })
}

describe('admin mode', () => {
  it('rejects a wrong token and keeps nothing', async () => {
    const user = userEvent.setup()
    renderWithProviders(<AdminPage />)
    await user.type(screen.getByLabelText('Admin token'), 'nope')
    await user.click(screen.getByRole('button', { name: 'Turn on admin mode' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('not the admin token')
    expect(getAdminToken()).toBeNull()
  })

  it('turns on with the right token, keeps it, and leaves', async () => {
    const user = userEvent.setup()
    renderWithProviders(<AdminPage />)
    await user.type(screen.getByLabelText('Admin token'), MOCK_ADMIN_TOKEN)
    await user.click(screen.getByRole('button', { name: 'Turn on admin mode' }))
    expect(await screen.findByText('Admin mode is on')).toBeInTheDocument()
    expect(localStorage.getItem('raven-admin-token')).toBe(MOCK_ADMIN_TOKEN)
    await user.click(screen.getByRole('button', { name: 'Leave admin mode' }))
    expect(screen.getByLabelText('Admin token')).toBeInTheDocument()
    expect(localStorage.getItem('raven-admin-token')).toBeNull()
  })

  it('drops a token the server no longer accepts', async () => {
    setAdminToken('stale')
    const user = userEvent.setup()
    episode()
    await user.click(await screen.findByRole('button', { name: 'Who is this?' }))
    await waitFor(() => expect(getAdminToken()).toBeNull())
    expect(screen.queryByRole('button', { name: 'Who is this?' })).not.toBeInTheDocument()
  })
})

describe('the speaker check on the episode page', () => {
  it('shows nothing to visitors', async () => {
    episode()
    await screen.findByRole('heading', { name: /Credit Scores/ })
    expect(screen.queryByText(/need a name/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Who is this?' })).not.toBeInTheDocument()
  })

  it('offers the voices in admin mode and walks through them', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    recordPosts()
    const user = userEvent.setup()
    episode()
    expect(await screen.findByText('2 voices need a name')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Who is this?' }))

    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Voice 1 of 2')).toBeInTheDocument()
    expect(within(dialog).getByText(/speaks 64% of the episode/)).toBeInTheDocument()
    // The proposal with its reason; the other people minus who is already named.
    expect(within(dialog).getByText('Bhavesh Jain')).toBeInTheDocument()
    expect(within(dialog).getByText(/answers most of the questions/)).toBeInTheDocument()
    expect(within(dialog).getByText('Anurag Sinha')).toBeInTheDocument()
    expect(within(dialog).queryByText('Raj Shamani')).not.toBeInTheDocument()
    expect(within(dialog).getByText('Someone else')).toBeInTheDocument()
    expect(within(dialog).getByText('Not sure')).toBeInTheDocument()

    await user.click(within(dialog).getByText('Bhavesh Jain'))
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(within(screen.getByRole('dialog')).getByText('Voice 2 of 2')))
    expect(posts).toEqual([
      { label: 'SPEAKER_01', body: { name: 'Bhavesh Jain', same_person: false } },
    ])
  })

  it('"Not sure" sends nothing and moves on', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    recordPosts()
    const user = userEvent.setup()
    episode()
    await user.click(await screen.findByRole('button', { name: 'Who is this?' }))
    let dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByText('Not sure'))
    await user.click(within(dialog).getByRole('button', { name: 'Skip' }))
    dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Voice 2 of 2')).toBeInTheDocument()
    await user.click(within(dialog).getByText('Not sure'))
    await user.click(within(dialog).getByRole('button', { name: 'Skip' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(posts).toEqual([])
  })

  it('answers a 409 with "It\'s the same person"', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    recordPosts()
    let first = true
    server.use(
      http.post(`${API_URL}/admin/videos/:id/voices/:label`, async ({ request }) => {
        const body = (await request.clone().json()) as { same_person?: boolean }
        if (first && !body.same_person) {
          first = false
          return HttpResponse.json(
            { detail: "'Anurag Sinha' is already on SPEAKER_00 in the episode" },
            { status: 409 },
          )
        }
        adminMock.view.voices = adminMock.view.voices.slice(1)
        return HttpResponse.json(adminMock.view)
      }),
    )
    const user = userEvent.setup()
    episode()
    await user.click(await screen.findByRole('button', { name: 'Who is this?' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByText('Anurag Sinha'))
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('already on SPEAKER_00')
    await user.click(within(dialog).getByRole('button', { name: 'It\u2019s the same person' }))
    await waitFor(() => expect(posts).toHaveLength(2))
    expect(posts[1].body).toEqual({ name: 'Anurag Sinha', same_person: true })
  })
})

describe('the job page', () => {
  const doneJob = {
    ...(running as unknown as IngestJob),
    status: 'done' as const,
    video_id: EPISODE,
    youtube_video_id: EPISODE,
    steps: (running as unknown as IngestJob).steps.map((s) => ({ ...s, state: 'done' as const })),
  }
  const show = () => {
    server.use(
      http.get(
        `${API_URL}/ingest/:id/events`,
        () =>
          new HttpResponse(`event: done\ndata: ${JSON.stringify(doneJob)}\n\n`, {
            headers: { 'Content-Type': 'text/event-stream' },
          }),
      ),
    )
    return renderWithProviders(
      <Routes>
        <Route path="/jobs/:jobId" element={<JobPage />} />
      </Routes>,
      `/jobs/${doneJob.job_id}`,
    )
  }

  it('says voices need a name, to the admin only', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    show()
    const link = await screen.findByRole('link', { name: '2 voices need a name' })
    expect(link).toHaveAttribute('href', `/episodes/${EPISODE}?check`)
  })

  it('says nothing to visitors', async () => {
    show()
    await screen.findByText('Ready')
    expect(screen.queryByText(/need a name/)).not.toBeInTheDocument()
  })
})
