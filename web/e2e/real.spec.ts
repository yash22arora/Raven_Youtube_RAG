import { expect, test } from '@playwright/test'

// Set REAL_Q to run one real-agent question (costs OpenAI money). Otherwise the fake agent is assumed.
test('walk through against the real API', async ({ page }) => {
  const problems: string[] = []
  page.on('console', (m) => m.type() === 'error' && problems.push(`console: ${m.text()}`))
  page.on('requestfailed', (r) => problems.push(`failed: ${r.url()} ${r.failure()?.errorText}`))
  page.on('response', (r) => {
    if (r.url().includes(':8000') && r.status() >= 400)
      problems.push(`http ${r.status()} ${r.url()}`)
  })

  await page.goto('/')
  await expect(page.locator('a[href^="/episodes/"]').first()).toBeVisible({ timeout: 15_000 })
  const cards = await page.locator('a[href^="/episodes/"]').count()
  console.log('library cards:', cards)

  const q = process.env.REAL_Q ?? 'Does checking my CIBIL score lower it?'
  await page.goto(`/ask?q=${encodeURIComponent(q)}`)
  await expect(
    page.getByTestId('answer').or(page.getByTestId('abstained')).or(page.getByRole('alert')),
  ).toBeVisible({ timeout: 60_000 })
  await page.waitForTimeout(2500)
  const sources = await page.locator('[data-testid^="source-"]').count()
  console.log(
    'sources:',
    sources,
    'abstained:',
    await page.getByTestId('abstained').count(),
    'alert:',
    await page.getByRole('alert').count(),
  )
  if (sources) {
    await page.getByTestId('cite-1').click()
    await expect(page.locator('iframe')).toBeVisible()
  }
  await page.screenshot({
    path: `screenshots/real-answer-${process.env.REAL_TAG ?? 'fake'}.png`,
    fullPage: true,
  })

  if (!process.env.REAL_Q) {
    await page.goto('/ask?q=best%20pasta%20recipe')
    await expect(page.getByTestId('abstained')).toBeVisible({ timeout: 30_000 })
    await page.goto('/episodes/YRCwfsryyLg')
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await page.screenshot({ path: 'screenshots/real-episode.png', fullPage: true })
    await page.goto('/episodes/doesnotexist')
    await expect(page.getByRole('alert')).toContainText('not found', { timeout: 10_000 })
  }
  console.log('PROBLEMS:', JSON.stringify(problems))
})
