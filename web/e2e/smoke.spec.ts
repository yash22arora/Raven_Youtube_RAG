import { expect, test, type Page } from '@playwright/test'

const SHOTS = 'screenshots'

async function setTheme(page: Page, theme: 'light' | 'dark') {
  await page.addInitScript((t) => localStorage.setItem('raven-theme', t), theme)
}

test('smoke: library, ask, citation seek, episode page', async ({ page }) => {
  await page.goto('/')
  await expect(
    page.getByRole('heading', { name: 'Ask anything about these episodes' }),
  ).toBeVisible()
  await expect(page.getByRole('link', { name: /How Credit Scores/ })).toBeVisible()

  await page.getByRole('button', { name: 'Does checking my CIBIL score lower it?' }).click()
  await expect(page).toHaveURL(/\/ask\?q=/)
  await expect(page.getByTestId('answer')).toContainText('does not lower it', { timeout: 15_000 })
  await expect(page.getByTestId('source-1')).toBeVisible()

  await page.getByTestId('cite-2').click()
  await expect(page.getByTestId('source-2')).toHaveAttribute('data-highlighted', 'true')
  await expect(
    page.locator('iframe[src*="youtube-nocookie.com/embed/YRCwfsryyLg"]'),
  ).toHaveAttribute('src', /start=896/)

  await page.goto('/ask?q=best%20pasta%20recipe')
  await expect(page.getByTestId('abstained')).toBeVisible({ timeout: 15_000 })

  await page.goto('/episodes/YRCwfsryyLg')
  await expect(page.getByRole('heading', { level: 1 })).toContainText('Credit Scores')
  await expect(page.getByText('Bhavesh Jain').first()).toBeVisible()
})

const widths = [
  { name: 'desktop', width: 1280, height: 900 },
  { name: 'phone', width: 390, height: 844 },
]
for (const theme of ['light', 'dark'] as const) {
  for (const vp of widths) {
    test(`screenshots ${theme} ${vp.name}`, async ({ page }) => {
      await setTheme(page, theme)
      await page.setViewportSize({ width: vp.width, height: vp.height })
      const shot = (n: string) =>
        page.screenshot({ path: `${SHOTS}/${n}-${theme}-${vp.name}.png`, fullPage: true })

      await page.goto('/')
      await expect(page.getByRole('link', { name: /How Credit Scores/ })).toBeVisible()
      await page.waitForTimeout(700)
      await shot('home')

      await page.goto('/ask?q=Does%20checking%20my%20CIBIL%20score%20lower%20it%3F')
      await expect(page.getByTestId('source-3')).toBeVisible({ timeout: 15_000 })
      await page.waitForTimeout(2200)
      await shot('answer')

      await page.goto('/ask?q=best%20pasta%20recipe')
      await expect(page.getByTestId('abstained')).toBeVisible({ timeout: 15_000 })
      await page.waitForTimeout(500)
      await shot('abstained')

      await page.goto('/episodes/YRCwfsryyLg')
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
      await page.waitForTimeout(700)
      await shot('episode')

      await page.goto('/dev/speaker-check')
      await expect(page.getByRole('dialog')).toBeVisible()
      await page.waitForTimeout(500)
      await shot('speaker-check')
    })
  }
}
