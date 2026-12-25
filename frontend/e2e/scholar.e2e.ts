import { expect, test, type Page } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import type { Paper, Result } from '../lib/scholar'
import type { Alert } from '../lib/scholar-library'
import { holdFrames } from './late-frames.mjs'

const area = (page: Page, name: string | RegExp) =>
  page.getByRole('navigation', { name: 'Bereiche' }).getByRole('link', { name })

test('discover works, follow citations, and export a reference', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: 'Womit fängst du an?' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    page.viewportSize()!.width,
  )
  await page.getByRole('button', { name: 'Deep Learning', exact: true }).click()
  await expect(page.locator('.sRow h3').first()).toContainText(/deep learning/i)
  await page.getByRole('button', { name: 'Deep learning', exact: true }).first().click()
  // The work opens beside the list on wide screens and as a dialog on phones.
  const work = page.getByLabel('Publikation', { exact: true })
  await expect(work.getByRole('heading', { name: 'Zitationsnetz' })).toBeAttached()
  const workspace = await page.locator('header a[href="/workspace"]').count()
  await expect(page.locator('footer a[href="/workspace"]')).toHaveCount(workspace)
  await expect(work.locator('a[href^="/workspace#"]')).toHaveCount(workspace)
  await work.getByRole('button', { name: 'Zitieren' }).click()
  const download = page.waitForEvent('download')
  await work.getByRole('button', { name: /RIS/ }).click()
  expect(await readFile(await (await download).path(), 'utf8')).toContain('10.1038/nature14539')
  const target = work.locator('.braid .work').first()
  const title = await target.locator('u').innerText()
  await target.click()
  await expect(work.locator('.sPaperTitle')).toHaveText(title)
  const back = work.getByRole('button', { name: 'Zur vorherigen Publikation' })
  if (await back.count()) await back.click()
  else await work.getByRole('navigation', { name: 'Weg durch die Zitationen' }).getByRole('button').first().click()
  await expect(work.locator('.sPaperTitle')).toHaveText('Deep learning')
  await page.keyboard.press('Escape')
  await page.getByLabel('Erscheinungsjahr').selectOption('2020')
  await expect(page).toHaveURL(/since=2020/)
  await page.goBack()
  await expect(page.getByLabel('Erscheinungsjahr')).toHaveValue('')
})

test('compare saved publications and persist a potential disagreement', async ({ page }) => {
  await page.goto('/?view=results&q=deep+learning')
  for (const i of [0, 1]) await page.locator('.sSave').nth(i).click()
  await area(page, /Bibliothek/).click()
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

test('keep the stored library and alerts if a visitor saves before the first frame', async ({ page }) => {
  const work = (id: string): Paper => ({
    id, title: 'Testarbeit ' + id, authors: ['Ada Muster'], year: 2020, venue: 'Testjournal', doi: '',
    url: 'https://openalex.org/' + id, citations: 3, field: 'Medicine', references: [], openAccess: true,
    source: 'OpenAlex', keywords: [],
  })
  const alert: Alert = {
    query: { q: 'früher', field: '', since: '', oa: false, sort: 'relevance', method: 'hybrid' },
    ids: ['W9077'], date: '2026-12-01T10:00:00.000Z', size: 9,
  }
  await page.route('**/api/scholar?*', (route) => {
    if (new URL(route.request().url()).searchParams.has('stats')) return route.fulfill({ status: 503, json: {} })
    const result: Result = { items: [work('W9001')], total: 1, size: 9, fields: [], method: 'hybrid' }
    return route.fulfill({ json: result })
  })
  const paint = await holdFrames(page)
  await page.addInitScript(
    ([library, alerts]) => {
      if (localStorage.getItem('abundance.library')) return
      localStorage.setItem('abundance.library', library)
      localStorage.setItem('abundance.alerts', alerts)
    },
    [JSON.stringify([work('W9077'), work('W9078')]), JSON.stringify([alert])],
  )
  const stored = () =>
    page.evaluate(() => {
      const read = (key: string) => JSON.parse(localStorage.getItem('abundance.' + key)!)
      return [
        (read('library') as Paper[]).map(({ id }) => id),
        (read('alerts') as Alert[]).map(({ query }) => query.q),
      ]
    })
  const kept = [['W9001', 'W9077', 'W9078'], ['schlaf', 'früher']]
  await page.goto('/?view=results&q=schlaf')
  await page.getByRole('button', { name: 'Speichern: Testarbeit W9001' }).click()
  await page.getByRole('button', { name: 'Suchauftrag anlegen' }).click()
  expect(await stored()).toEqual(kept)
  await paint()
  await expect(page.getByRole('button', { name: 'Entfernen: Testarbeit W9001' })).toBeVisible()
  expect(await stored()).toEqual(kept)
  await page.goto('/?view=library')
  await expect(page.locator('.shelf li')).toHaveCount(3)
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
  if ((await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click()
  await page.getByRole('button', { name: /Ab 2020 filtern/ }).click()
  await expect(page.getByLabel('Erscheinungsjahr')).toHaveValue('2020')
  await expect(page.locator('.sRow').first()).toBeVisible()
  if ((await toggle.getAttribute('aria-expanded')) === 'false') await toggle.click()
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
  if (!stats.semanticAvailable) {
    await expect(page.getByRole('button', { name: 'KI-Suche', exact: true })).toHaveCount(0)
    const result = await request.get('/api/scholar?method=semantic&q=climate')
    expect(result.status()).toBe(503)
    return
  }
  const semantic = page.getByRole('button', { name: 'KI-Suche', exact: true })
  await expect(semantic).toBeVisible()
  const input = page.getByRole('search').getByRole('textbox')
  const question = 'Wie funktioniert die Optimierung mit einem Partikelschwarm?'
  await input.fill(question)
  await expect(semantic).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('button', { name: 'Literatursuche', exact: true }).click()
  await expect(semantic).toHaveAttribute('aria-pressed', 'false')
  await semantic.click()
  // The larger Atlas ranks a German paper first. Check the topic in either
  // language and make sure the UI actually shows the E5 ranking.
  const first = page.locator('.sRow h3').first()
  const [response] = await Promise.all([
    page.waitForResponse((r) => {
      const { pathname, searchParams } = new URL(r.url())
      return pathname === '/api/scholar' && searchParams.get('q') === question
    }),
    input.press('Enter'),
    expect(page).toHaveURL(/method=semantic/),
    expect(first).toContainText(/swarm|partikelschwarm/i),
  ])
  expect(response.ok()).toBe(true)
  const result: Result = await response.json()
  expect(result.method).toBe('semantic')
  expect(result.size).toBe(stats.size)
  await expect(first).toHaveText(result.items[0].title)
  await page.getByRole('button', { name: 'Suchauftrag anlegen' }).click()
  await area(page, 'Suchaufträge').click()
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

test('walk the results with the keyboard and see how the hits cite each other', async ({ page, isMobile }) => {
  const answer = page.waitForResponse((r) => r.url().includes('/api/scholar?') && r.url().includes('q=deep'))
  await page.goto('/?view=results&q=deep+learning')
  const { items }: Result = await (await answer).json()
  const rows = page.locator('.sRow')
  await expect(rows).toHaveCount(items.length)
  const current = page.locator('.sRow[data-current]')
  const work = page.getByLabel('Publikation', { exact: true })
  const titleOf = (index: number) => rows.nth(index).locator('h3')

  await page.keyboard.press('/')
  const box = page.getByRole('search').getByRole('textbox')
  await expect(box).toBeFocused()
  await expect(box).toHaveValue('deep learning')
  if (isMobile) {
    // Phones open a work on request and have no list selection to move.
    await page.keyboard.press('ArrowDown')
    await expect(current).toHaveCount(0)
  } else {
    // The cursor stays in the search field while the selection moves.
    for (const [key, index] of [
      ['ArrowDown', 1],
      ['ArrowDown', 2],
      ['ArrowUp', 1],
    ] as const) {
      await page.keyboard.press(key)
      await expect(rows.nth(index)).toHaveAttribute('data-current', 'true')
      await expect(current).toHaveCount(1)
      await expect(work.locator('.sPaperTitle')).toHaveText(await titleOf(index).innerText())
    }
    await expect(box).toBeFocused()
    // Letters are commands only outside of text fields.
    await rows.nth(1).locator('h3 button').focus()
    await page.keyboard.press('j')
    await expect(rows.nth(2).locator('h3 button')).toBeFocused()
    await page.keyboard.press('k')
    await expect(rows.nth(1).locator('h3 button')).toBeFocused()
    const save = rows.nth(1).locator('.sSave')
    await page.keyboard.press('s')
    await expect(save).toHaveAttribute('aria-pressed', 'true')
    await page.keyboard.press('s')
    await expect(save).toHaveAttribute('aria-pressed', 'false')
  }

  // Both ends of one citation from the response name their relation.
  const at = new Map(items.map((item, index) => [item.id, index]))
  const source = items.findIndex((item) => item.links?.some((id) => at.has(id)))
  expect(source).toBeGreaterThanOrEqual(0)
  const target = at.get(items[source].links!.find((id) => at.has(id))!)!
  for (const [open, other, relation] of [
    [source, target, 'Wird von der Auswahl zitiert'],
    [target, source, 'Zitiert die Auswahl'],
  ] as const) {
    await titleOf(open).getByRole('button').focus()
    await page.keyboard.press('Enter')
    await expect(work.locator('.sPaperTitle')).toHaveText(items[open].title)
    await expect(rows.nth(other).locator('em')).toHaveText(relation)
    if (isMobile) {
      await page.keyboard.press('Escape')
      await expect(work).toHaveCount(0)
    }
  }
})
