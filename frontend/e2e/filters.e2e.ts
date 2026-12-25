import { expect, test, type Page } from '@playwright/test'
import type { Paper, Result } from '../lib/scholar'

/** Every combination of filters gets its own title, so a wrong or late answer is visible in the list. */
const label = (search: URLSearchParams) =>
  ['since', 'oa', 'field'].map((key) => search.get(key)).filter(Boolean).join(' + ') || 'ohne Filter'
const title = (page: Page) => page.locator('.sRow h3')

/** Answer the catalog with test data, list every search and stop the clock after the first result. */
async function open(page: Page, held?: { filters: string; until: Promise<void> }) {
  const searches: string[] = []
  await page.route('**/api/scholar?*', async (route) => {
    const search = new URL(route.request().url()).searchParams
    if (search.has('stats')) return route.fulfill({ status: 503, json: {} })
    const filters = label(search)
    const paper: Paper = {
      id: 'W9001', title: filters, authors: ['Ada Muster'], year: 2022, venue: 'Testjournal', doi: '',
      url: 'https://openalex.org/W9001', citations: 1, field: 'Medicine', references: [], openAccess: true,
      source: 'OpenAlex', keywords: [],
    }
    // Wide screens can load the selected work next to the list. That is not a search.
    if (search.has('id')) return route.fulfill({ json: { paper, references: [], citedBy: [], related: [] } })
    searches.push(filters)
    if (filters === held?.filters) await held.until
    const answer: Result = { items: [paper], total: 1, size: 9, fields: [], method: 'hybrid' }
    return route.fulfill({ json: answer })
  })
  await page.clock.install({ time: '2026-12-01T10:00:00Z' })
  await page.goto('/?view=results&q=lernen')
  await expect(title(page)).toHaveText('ohne Filter')
  await page.clock.pauseAt('2026-12-01T11:00:00Z')
  return searches
}
const year = (page: Page) => page.getByLabel('Erscheinungsjahr')
const access = (page: Page) => page.getByRole('checkbox', { name: 'Open Access' })
const field = (page: Page) => page.getByLabel('Fachgebiet', { exact: true })
/** Long enough for every short delay. The clock of the page stands still, so no real time is measured. */
const settle = (page: Page) => page.clock.runFor(1000)

test('search once for several quick filters and restore each step from history', async ({ page }) => {
  const searches = await open(page)
  // Each change follows within the short delay of the previous one, and the address keeps up.
  await year(page).selectOption('2020')
  await expect(page).toHaveURL(/since=2020/)
  await page.clock.runFor(150)
  await access(page).click()
  await expect(page).toHaveURL(/since=2020&oa=true/)
  await page.clock.runFor(150)
  await field(page).selectOption('Medicine')
  await expect(page).toHaveURL(/field=Medicine&since=2020&oa=true/)
  await settle(page)
  await expect(title(page)).toHaveText('2020 + true + Medicine')
  expect(searches).toEqual(['ohne Filter', '2020 + true + Medicine'])

  await page.goBack()
  await settle(page)
  await expect(title(page)).toHaveText('2020 + true')
  await expect(field(page)).toHaveValue('')
  await expect(year(page)).toHaveValue('2020')
  await expect(access(page)).toBeChecked()
  await page.goBack()
  await page.goBack()
  await settle(page)
  await expect(title(page)).toHaveText('ohne Filter')
  await expect(year(page)).toHaveValue('')
  await expect(access(page)).not.toBeChecked()
  await page.goForward()
  await settle(page)
  await expect(title(page)).toHaveText('2020')
  await expect(year(page)).toHaveValue('2020')
})

test('never search for a filter that is taken back at once', async ({ page }) => {
  const searches = await open(page)
  await year(page).selectOption('2020')
  await expect(page).toHaveURL(/since=2020/)
  await page.clock.runFor(100)
  await page.goBack()
  await expect(year(page)).toHaveValue('')
  await settle(page)
  await expect(page.locator('.panes')).toHaveAttribute('aria-busy', 'false')
  await expect(title(page)).toHaveText('ohne Filter')
  expect(searches).not.toContain('2020')
})

test('submit the new query immediately and cancel the pending filter search', async ({ page }) => {
  const searches = await open(page)
  await year(page).selectOption('2020')
  const box = page.getByLabel('Literatur suchen', { exact: true })
  await box.fill('schreiben')
  const submitted = page.waitForRequest((request) => {
    const url = new URL(request.url())
    return url.pathname === '/api/scholar' && url.searchParams.get('q') === 'schreiben'
  })
  await box.press('Enter')
  // The clock is still paused. A submission must not wait for the filter timer.
  expect(new URL((await submitted).url()).searchParams.get('since')).toBe('2020')
  await expect(title(page)).toHaveText('2020')
  await settle(page)
  expect(searches).toEqual(['ohne Filter', '2020'])
})

test('ignore a late answer for the previous filters', async ({ page }) => {
  const late = Promise.withResolvers<void>()
  const searches = await open(page, { filters: '2020', until: late.promise })
  await year(page).selectOption('2020')
  await settle(page)
  await expect.poll(() => searches).toEqual(['ohne Filter', '2020'])
  await access(page).click()
  await settle(page)
  await expect(title(page)).toHaveText('2020 + true')
  late.resolve()
  await settle(page)
  await expect(title(page)).toHaveText('2020 + true')
  expect(searches).toEqual(['ohne Filter', '2020', '2020 + true'])
})
