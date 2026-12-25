import { expect, test, type Page, type Route } from '@playwright/test'
import type { CatalogStats, Paper, Result } from '../lib/scholar'

const works: Paper[] = ['Lernen im Team', 'Lernen im Labor'].map((title, i) => ({
  id: 'W900' + i, title, authors: ['Ada Muster'], year: 2020, venue: 'Testjournal', field: 'Psychology',
  doi: '', url: 'https://openalex.org/W900' + i, citations: 1, openAccess: false,
  references: [], keywords: [], source: 'OpenAlex',
}))
const stats: CatalogStats = {
  size: 2, openAccess: 0, withDoi: 0, links: 2, fields: { Psychology: 2 }, years: { 2020: 2 }, semanticAvailable: false,
}
const retry = 'Erneut versuchen'
const offline = 'Der Katalog ist momentan nicht erreichbar.'
const invalid = 'Bitte verwende höchstens 16 verschiedene Suchbegriffe und prüfe deine Filter.'
const detailOffline = 'Das Zitationsnetz ist momentan nicht erreichbar.'
const results = '/?view=results&q=lernen'

// Keep path construction (related=0) independent from interactively opening a title.
async function catalog(page: Page, intercept: (route: Route, id: string | null) => Promise<void> | undefined) {
  await page.route('**/api/scholar?*', (route) => {
    const p = new URL(route.request().url()).searchParams
    if (p.has('stats')) return route.fulfill({ json: stats })
    const id = p.get('id')
    if (!p.has('related')) {
      const fault = intercept(route, id)
      if (fault) return fault
    }
    if (id) {
      const paper = works.find((w) => w.id === id)
      const references = works.filter((w) => w.id !== id)
      return route.fulfill({ json: { paper, references, citedBy: [], ...(p.has('related') ? {} : { related: [] }) } })
    }
    const answer: Result = {
      items: works, total: works.length, size: stats.size, fields: ['Psychology'], method: p.get('method') || 'hybrid',
    }
    return route.fulfill({ json: answer })
  })
}

test('distinguish a rejected query from an outage and retry the same search', async ({ page }) => {
  let fault: number | 'abort' | undefined
  await catalog(page, (route, id) => {
    if (!id && fault) return fault === 'abort' ? route.abort() : route.fulfill({ status: fault })
  })
  const alert = page.getByRole('main').getByRole('alert')
  for (const [status, method, message] of [
    [400, 'lexical', invalid], [422, 'hybrid', invalid],
    [429, 'hybrid', offline], ['abort', 'lexical', offline],
    [503, 'semantic', 'Die mehrsprachige Suche ist hier nicht verfügbar.'], [503, 'hybrid', offline],
  ] as const) {
    fault = status
    await page.goto(results + '&method=' + method)
    await expect(alert).toContainText(message)
    await expect(page.locator('.sRow')).toHaveCount(0)
  }
  fault = undefined
  await alert.getByRole('button', { name: retry }).click()
  await expect(page.locator('.sRow h3')).toHaveText(works.map((paper) => paper.title))
  await expect(alert).toHaveCount(0)
})

for (const [view, url, button] of [
  ['results', results, '.sRow h3 button'],
  ['reading path', '/lesepfad?q=Wie+lernen+Teams', '.deepPath h2 button'],
]) {
  test('recover the citation network in the ' + view, async ({ page }) => {
    let unavailable = true
    await catalog(page, (route, id) => {
      if (id && unavailable) return route.fulfill({ status: 503 })
    })
    await page.goto(url)
    await page.locator(button).first().click()
    const detail = page.getByLabel('Publikation', { exact: true })
    await expect(detail.locator('.detailWait')).toHaveText(detailOffline)
    const title = await detail.locator('.sPaperTitle').innerText()
    unavailable = false
    await detail.getByRole('button', { name: retry }).click()
    await expect(detail.getByRole('heading', { name: 'Zitationsnetz' })).toBeVisible()
    await expect(detail.locator('.sPaperTitle')).toHaveText(title)
    await expect(detail.locator('.braid .work')).toContainText(works.find((w) => w.title !== title)!.title)
    await expect(detail.locator('.detailWait')).toHaveCount(0)
  })
}

test('ignore a late failure for the previous title and distinguish a missing work', async ({ page }) => {
  const pending = Promise.withResolvers<void>()
  const started = Promise.withResolvers<void>()
  await catalog(page, (route, id) => {
    if (id === works[0].id) {
      started.resolve()
      return pending.promise.then(() => route.fulfill({ status: 503 }))
    }
    if (id === works[1].id) return route.fulfill({ status: 404 })
  })
  await page.goto(results)
  const buttons = page.locator('.sRow h3 button')
  await buttons.first().click()
  await started.promise
  await page.keyboard.press('Escape')
  await buttons.nth(1).click()
  const detail = page.getByLabel('Publikation', { exact: true })
  await expect(detail.locator('.detailWait')).toHaveText('Keine Verbindungen verfügbar.')
  pending.resolve()
  await expect(detail.locator('.sPaperTitle')).toHaveText(works[1].title)
  await expect(detail.locator('.detailWait')).toHaveText('Keine Verbindungen verfügbar.')
  await expect(detail.getByRole('button', { name: retry })).toHaveCount(0)
})
