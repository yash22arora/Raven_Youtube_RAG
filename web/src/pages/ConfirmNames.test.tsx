import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { Route, Routes } from 'react-router'
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from 'vitest'
import { API_URL } from '@/api/client'
import { setAdminToken } from '@/lib/admin'
import { adminMock, MOCK_ADMIN_TOKEN, resetMockAdmin } from '@/mocks/admin'
import { mockConfig } from '@/mocks/handlers'
import { server } from '@/mocks/server'
import { renderWithProviders } from '@/test/utils'
import { AdminPage } from './AdminPage'
import { EpisodePage } from './EpisodePage'
import { ReviewPage } from './ReviewPage'

beforeAll(() => {
  mockConfig.stageDelayMs = 0
  server.listen()
})
beforeEach(() => localStorage.clear())
afterEach(() => {
  server.resetHandlers()
  server.events.removeAllListeners()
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

const review = () =>
  renderWithProviders(
    <Routes>
      <Route path="/admin/review" element={<ReviewPage />} />
    </Routes>,
    '/admin/review',
  )

const posts: string[] = []
function recordPosts() {
  posts.length = 0
  server.events.on('request:start', ({ request }) => {
    if (request.method === 'POST' && request.url.includes('/admin/'))
      posts.push(new URL(request.url).pathname.split('/voices/')[1])
  })
}

describe('confirming names on the episode page', () => {
  it('shows nothing to visitors', async () => {
    episode()
    await screen.findByRole('heading', { name: /Credit Scores/ })
    expect(screen.queryByText(/to confirm/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Confirm names' })).not.toBeInTheDocument()
  })

  it('lists the names to confirm and drops one when it is confirmed', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    recordPosts()
    const user = userEvent.setup()
    episode()
    expect(await screen.findByText('2 names to confirm')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Confirm names' }))

    const dialog = await screen.findByRole('dialog')
    // Why each name was applied: a voice match, and the pipeline's own guess.
    expect(within(dialog).getByText(/matches their saved voice profile/)).toBeInTheDocument()
    expect(within(dialog).getByText('93% sure')).toBeInTheDocument()
    expect(
      within(dialog).getByText(/answers the questions about credit scores/),
    ).toBeInTheDocument()
    expect(within(dialog).getAllByRole('button', { name: 'Play clip' })).toHaveLength(2)

    await user.click(within(dialog).getByRole('button', { name: 'Confirm Anurag Sinha' }))
    await waitFor(() =>
      expect(
        within(screen.getByRole('dialog')).queryByText('Anurag Sinha'),
      ).not.toBeInTheDocument(),
    )
    expect(posts).toEqual(['SPEAKER_00/confirm'])
    expect(await screen.findByText('1 name to confirm')).toBeInTheDocument()
  })

  it('"Wrong" sends the voice back to "Who is this?"', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    recordPosts()
    const user = userEvent.setup()
    episode()
    await user.click(await screen.findByRole('button', { name: 'Confirm names' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Wrong: Bhavesh Jain' }))
    await waitFor(() => expect(posts).toEqual(['SPEAKER_04/reject']))
    expect(await screen.findByText('3 voices need a name')).toBeInTheDocument()
  })

  it('shows the server’s message when a confirm is refused', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    server.use(
      http.post(`${API_URL}/admin/videos/:id/voices/:label/confirm`, () =>
        HttpResponse.json(
          { detail: 'this voice has no probable name to confirm' },
          { status: 409 },
        ),
      ),
    )
    const user = userEvent.setup()
    episode()
    await user.click(await screen.findByRole('button', { name: 'Confirm names' }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByRole('button', { name: 'Confirm Anurag Sinha' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('no probable name')
  })
})

describe('the review page', () => {
  it('asks a visitor to turn on admin mode', () => {
    review()
    expect(screen.getByRole('link', { name: 'Turn on admin mode' })).toHaveAttribute(
      'href',
      '/admin',
    )
    expect(screen.queryByText('Names to confirm')).not.toBeInTheDocument()
  })

  it('lists every name to confirm and the episodes with voices to name', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    review()
    expect(await screen.findByText('Anurag Sinha')).toBeInTheDocument()
    expect(screen.getByText('Bhavesh Jain')).toBeInTheDocument()
    expect(screen.getAllByText(/How Credit Scores Shape/)).toHaveLength(3)
    const link = screen.getByRole('link', { name: /2 voices/ })
    expect(link).toHaveAttribute('href', `/episodes/${EPISODE}?check`)
  })

  it('Confirm and Wrong call their endpoint and drop the row', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    recordPosts()
    const user = userEvent.setup()
    review()
    await user.click(await screen.findByRole('button', { name: 'Confirm Anurag Sinha' }))
    await waitFor(() => expect(screen.queryByText('Anurag Sinha')).not.toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: 'Wrong: Bhavesh Jain' }))
    await waitFor(() =>
      expect(screen.getByText('No names are waiting for you.')).toBeInTheDocument(),
    )
    expect(posts).toEqual(['SPEAKER_00/confirm', 'SPEAKER_04/reject'])
    // The rejected voice is back among the voices to name.
    expect(await screen.findByRole('link', { name: /3 voices/ })).toBeInTheDocument()
  })

  it('is linked from the admin page in admin mode', async () => {
    setAdminToken(MOCK_ADMIN_TOKEN)
    renderWithProviders(<AdminPage />)
    expect(await screen.findByRole('link', { name: 'Review names' })).toHaveAttribute(
      'href',
      '/admin/review',
    )
  })
})
