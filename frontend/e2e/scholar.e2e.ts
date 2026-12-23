import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'

test('discover works, follow citations, and export a reference', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: /erforschen/ })).toBeVisible()
  await expect(page.locator('.sRow').first()).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    page.viewportSize()!.width,
  )
  await page.getByRole('button', { name: 'Deep Learning', exact: true }).click()
  await expect(page.locator('.sRow h3').first()).toContainText(/deep learning/i)
  await page.getByRole('button', { name: 'Deep learning', exact: true }).first().click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: 'Zitationsnetz' })).toBeVisible()
  const workspace = await page.locator('header a[href="/workspace"]').count()
  await expect(page.locator('footer a[href="/workspace"]')).toHaveCount(workspace)
  await expect(dialog.locator('a[href^="/workspace#"]')).toHaveCount(workspace)
  await dialog.getByRole('button', { name: 'Zitieren' }).click()
  const download = page.waitForEvent('download')
  await dialog.getByRole('button', { name: /RIS/ }).click()
  expect(await readFile(await (await download).path(), 'utf8')).toContain('10.1038/nature14539')
  const target = dialog.locator('svg g[role=button]').first()
  const title = await target.locator('title').textContent()
  await expect(target).toHaveAttribute('aria-label', /^1 · /)
  await target.click()
  await expect(dialog.locator('h3.sPaperTitle')).toHaveText(title!)
  await dialog.getByRole('button', { name: 'Zur vorherigen Publikation' }).click()
  await expect(dialog.locator('h3.sPaperTitle')).toHaveText('Deep learning')
  await page.keyboard.press('Escape')
  await page.getByLabel('Erscheinungsjahr').selectOption('2020')
  await expect(page).toHaveURL(/since=2020/)
  await page.goBack()
  await expect(page.getByLabel('Erscheinungsjahr')).toHaveValue('')
})

test('compare saved publications and persist a potential disagreement', async ({ page }) => {
  await page.goto('/')
  for (const i of [0, 1]) await page.locator('.sSave').nth(i).click()
  await page.getByRole('button', { name: /Bibliothek/ }).click()
  await page.getByRole('button', { name: 'Evidenzmatrix' }).click()
  for (const i of [0, 1]) {
    const row = page.locator('.mxRow').nth(i)
    await row.getByPlaceholder('These').fill('Mehr Feedback')
    await row.getByPlaceholder('Messgröße').fill('Zeit')
    await row.getByPlaceholder('Befund', { exact: false }).fill(i ? 'länger' : 'kürzer')
    await row.locator('select').selectOption(i ? 'supports' : 'opposes')
  }
  await page.reload()
  await expect(page.locator('.mxFlag')).toHaveCount(2)
  const next = page.waitForEvent('download')
  await page.getByRole('button', { name: 'CSV exportieren' }).click()
  expect(await readFile(await (await next).path(), 'utf8')).toContain('Mehr Feedback')
})

test('read and search a PDF in-browser', async ({ page }) => {
  await page.goto('/?view=library')
  await page.getByRole('button', { name: 'PDF befragen' }).click()
  await page.locator('input[type=file]').setInputFiles('../assets/abundance-report.pdf')
  const question = page.getByLabel('Frage zur PDF')
  await expect(question).toBeVisible({ timeout: 15000 })
  await question.fill('Abundance')
  await question.press('Enter')
  await expect(page.getByRole('log')).toContainText('Seite 1')
  await page.getByRole('button', { name: 'Entfernen' }).click()
  await expect(page.getByRole('button', { name: 'PDF auswählen' })).toBeVisible()
})

test('inspect coverage, browse a discipline and narrow the full result profile', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Daten & Methodik' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText('Erscheinungszeitraum')).toBeVisible()
  await dialog.getByRole('button', { name: '26 Fachgebiete erkunden' }).click()
  await dialog.getByLabel('Fachgebiet suchen').fill('Computer Science')
  await dialog.getByRole('button', { name: /Informatik/ }).click()
  await expect(page.getByLabel('Fachgebiet', { exact: true })).toHaveValue('Computer Science')
  await expect(page.locator('.sRow').first()).toBeVisible()
  const toggle = page.getByRole('button', { name: 'Treffer im Überblick' })
  if (await toggle.isVisible()) await toggle.click()
  await page.getByRole('button', { name: /Ab 2020 filtern/ }).click()
  await expect(page.getByLabel('Erscheinungsjahr')).toHaveValue('2020')
  await expect(page.locator('.sRow').first()).toBeVisible()
  if (await toggle.isVisible()) await toggle.click()
  await page.getByRole('switch', { name: /Open Access/ }).click()
  await expect(page.getByRole('checkbox', { name: 'Open Access' })).toBeChecked()
  await expect(page).toHaveURL(/oa=true/)
})

test('compare frozen rankings and inspect an unsuccessful case', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('button', { name: 'Suchvergleich', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('heading', { name: /auf Deutsch/ })).toBeVisible()
  await dialog.getByLabel('Testfrage', { exact: true }).selectOption('6')
  await expect(dialog.getByRole('listitem')).toHaveCount(5)
  await expect(dialog.getByText('Direkt passend', { exact: true })).toHaveCount(5)
  await dialog.getByRole('button', { name: /BM25/ }).click()
  await expect(dialog.getByText('Direkt passend', { exact: true })).toHaveCount(0)
  await dialog.getByRole('button', { name: /KI-Suche/ }).click()
  await dialog.getByLabel('Testfrage', { exact: true }).selectOption('2')
  await expect(dialog.getByText('Ohne Bezug')).toHaveCount(5)
  await expect(dialog.getByRole('link').first()).toHaveAttribute('href', /^https:\/\/openalex.org\/W\d+$/)
  expect(await dialog.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
})

test('use local E5 for German questions and remember the search when the index is installed', async ({
  page,
  request,
}) => {
  const stats = await (await request.get('/api/scholar?stats=1')).json()
  await page.goto('/')
  await expect(page.locator('.sRow').first()).toBeVisible()
  if (!stats.semanticAvailable) {
    await expect(page.getByRole('button', { name: 'KI-Suche', exact: true })).toHaveCount(0)
    const result = await request.get('/api/scholar?method=semantic&q=climate')
    expect(result.status()).toBe(503)
    return
  }
  const semantic = page.getByRole('button', { name: 'KI-Suche', exact: true })
  await expect(semantic).toBeVisible()
  const input = page.getByRole('search').getByRole('textbox')
  await input.fill('Wie funktioniert die Optimierung mit einem Partikelschwarm?')
  await expect(semantic).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('button', { name: 'Literatursuche', exact: true }).click()
  await expect(semantic).toHaveAttribute('aria-pressed', 'false')
  await semantic.click()
  await input.press('Enter')
  await expect(page).toHaveURL(/method=semantic/)
  await expect(page.locator('.sRow h3').first()).toContainText(/swarm/i)
  await page.getByRole('button', { name: 'Suchauftrag anlegen' }).click()
  await page.getByRole('button', { name: 'Suchaufträge', exact: true }).click()
  await page.reload()
  await expect(page.locator('.sWatch')).toContainText('0 neue Treffer')
  await page.getByRole('button', { name: 'Suchauftrag löschen' }).click()
  await expect(page.locator('.sWatch')).toHaveCount(0)
})

test('an external link waits for confirmation and sends no local library data', async ({ page }) => {
  const calls: string[] = []
  await page.route('https://api.crossref.org/**', async (route) => {
    calls.push(route.request().url())
    await route.fulfill({
      json: {
        message: { 'total-results': 1, items: [{ DOI: '10.1038/nature14539', title: ['Deep learning'] }] },
      },
    })
  })
  await page.goto('/?view=results&method=crossref&q=deep+learning')
  const allow = page.getByRole('button', { name: 'Jetzt bei Crossref suchen' })
  await expect(allow).toBeVisible()
  expect(calls).toEqual([])
  await allow.click()
  await expect(page.locator('.sRow h3').first()).toHaveText('Deep learning')
  expect(calls).toHaveLength(1)
  const args = new URL(calls[0]).searchParams
  expect(args.get('query.bibliographic')).toBe('deep learning')
  expect([...args.keys()].sort()).toEqual(['offset', 'query.bibliographic', 'rows', 'select'])
  await page.locator('.sSave').first().click()
  await page.reload()
  await expect(allow).toBeVisible()
  expect(calls).toHaveLength(1)
  await page.getByRole('button', { name: 'Lokal suchen', exact: true }).click()
  await expect(page.locator('.sRow h3').first()).toContainText(/Deep learning/i)
  expect(calls).toHaveLength(1)
})

test('look up a contiguous title phrase, then paste an exact DOI URL', async ({ page }) => {
  await page.goto('/')
  const box = page.getByRole('search').getByRole('textbox')
  await box.fill('„deep learning“')
  await box.press('Enter')
  await expect(page.locator('.sRow h3').first()).toContainText(/deep learning/i)
  await box.fill('https://doi.org/10.1038/nature14539')
  await box.press('Enter')
  await expect(page.getByRole('heading', { name: '1 Treffer', exact: true })).toBeVisible()
  await expect(page.locator('.sRow h3')).toHaveText('Deep learning')
})
