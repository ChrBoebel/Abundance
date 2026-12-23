import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'

const title = 'Machen KI-Assistenten Entwickler produktiver?'
const supportingStudy = 'https://arxiv.org/abs/2302.06590'
const opposingStudy = 'https://arxiv.org/abs/2507.09089'

test('read a claim, check its evidence and explore open questions', async ({ page }) => {
  await page.goto('/analyse')
  await expect(page.getByRole('heading', { name: title })).toBeVisible()
  const width = await page.evaluate(() => document.documentElement.scrollWidth)
  expect(width).toBeLessThanOrEqual(page.viewportSize()!.width)

  const findings = page.getByRole('button', { name: 'Kernaussagen', exact: true })
  await findings.click()
  await expect(findings).toHaveAttribute('aria-pressed', 'true')
  const claim = page.locator('details').filter({ hasText: '55,8 %' })
  await claim.locator('summary').click()
  await expect(claim.getByRole('link', { name: /Peng/ })).toHaveAttribute('href', supportingStudy)
  await expect(claim.getByRole('link', { name: /Becker/ })).toHaveAttribute('href', opposingStudy)

  await page.getByRole('button', { name: 'Quellen', exact: true }).click()
  const sources = page
    .locator('section')
    .filter({ has: page.getByRole('heading', { name: 'Quellen', exact: true }) })
    .getByRole('link')
  await expect(sources).toHaveCount(4)
  await page.getByRole('button', { name: 'Gegenbelege', exact: true }).click()
  await expect(sources).toHaveCount(1)
  await expect(sources).toHaveAttribute('href', opposingStudy)
  await page.getByRole('button', { name: 'Einwand zu Aussage 01' }).click()
  await expect(claim.locator('summary')).toBeFocused()
  await expect(claim.getByRole('link', { name: /Becker/ })).toBeVisible()

  await page.getByRole('button', { name: 'Offene Fragen', exact: true }).click()
  await expect(page.getByRole('heading', { name: /Zeitgewinn nach der Codeprüfung/ })).toBeVisible()
})

test('switch to the home office example', async ({ page }) => {
  await page.goto('/analyse')
  await page.getByRole('button', { name: 'Beispiele', exact: true }).click()
  const example = page.getByRole('dialog').getByRole('link', { name: /Arbeitswelt/ })
  await expect(example).toHaveAttribute('href', '/analyse?thema=hybrid')
  await example.click()
  await expect(page).toHaveURL('/analyse?thema=hybrid')
  await expect(page.getByRole('heading', { level: 1, name: /Homeoffice/ })).toBeVisible()
})

test('read the methodology and download the report with citations', async ({ page }) => {
  await page.goto('/analyse')
  await page.getByRole('button', { name: 'Methodik' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toBeVisible()
  await dialog.getByRole('button', { name: 'Schließen' }).click()

  await page.getByRole('button', { name: 'Exportieren' }).click()
  const download = page.waitForEvent('download')
  await dialog.getByRole('button', { name: /Markdown/ }).click()
  const file = await download
  expect(file.suggestedFilename()).toMatch(/\.md$/)
  const markdown = await readFile(await file.path(), 'utf8')
  expect(markdown).toContain('# ' + title)
  expect(markdown).toContain(supportingStudy)
  expect(markdown).toContain(opposingStudy)
})

test('anonymous visitors cannot enter the workspace or read history', async ({ page, request }) => {
  await page.goto('/workspace')
  await expect(page).toHaveURL(/\/login$/)
  await expect(page.getByRole('heading', { name: 'Arbeitsbereich' })).toBeVisible()

  const response = await request.get('/api/research-runs', { maxRedirects: 0 })
  expect(response.status()).toBe(401)
  expect(await response.json()).toEqual({ error: 'Unauthorized' })
})

test('distinguish the editorial example from the measured live comparison', async ({ page }) => {
  await page.goto('/analyse')
  await page.getByRole('button', { name: 'Methodik' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('redaktionell zusammengestellt')
  await dialog.getByText('Wie zuverlässig war die KI im Live-Test?').click()
  await expect(dialog.getByRole('link', { name: /Originalstudie/ })).toHaveAttribute(
    'href',
    'https://arxiv.org/pdf/2302.06590#page=5',
  )
  await expect(dialog).toContainText('statistisch nicht signifikant')
  await expect(dialog).toContainText('geringen Quellennutzung')
  await expect(dialog).toContainText('Verwechselte Stichprobe')
  await expect(dialog).toContainText('Nur eine stufte es')
})
