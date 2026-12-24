import { readFile } from 'node:fs/promises'
import { expect, test, type Page } from '@playwright/test'
import type { CatalogStats, Detail, Paper, Result } from '../lib/scholar'
import type { NoticeCheck, PublicationNotice } from '../lib/types'

// Invented works. The browser never asks the real catalog in these tests.
const work = (n: number, title: string, notice?: PublicationNotice, more: Partial<Paper> = {}): Paper => ({
  id: 'W900' + n, title, authors: ['Ada Muster'], year: 2020 + (n % 5), venue: 'Testjournal', doi: '10.5555/schlaf.' + n,
  url: 'https://doi.org/10.5555/schlaf.' + n, citations: 10 * n, field: 'Psychology', references: [], links: [],
  openAccess: false, source: 'OpenAlex', keywords: [], ...(notice ? { notice } : {}), ...more,
})
const pulled = work(1, 'Schlaf verdoppelt das Gedächtnis', {
  status: 'retracted', source: 'retraction_watch', date: '2026-11-03', url: 'https://doi.org/10.5555/notice.1',
})
const possible = work(2, 'Schlaf und Gedächtnis im Alter', {
  status: 'retracted', source: 'retraction_watch', uncertain: true,
})
const doubted = work(3, 'Schlaf und Gedächtnis bei Kindern', { status: 'expression_of_concern', source: 'page' })
const corrected = work(4, 'Schlaf und Gedächtnis im Labor', { status: 'corrected', source: 'retraction_watch' })
const plain = work(5, 'Schlaf und Gedächtnis im Alltag')
// The same publication under a second catalog number, without the notice.
const copy = work(6, 'Schlaf verdoppelt das Gedächtnis, Zweiteintrag', undefined, { doi: pulled.doi, url: pulled.url })
const works = [pulled, possible, doubted, corrected, plain, copy]
const signs: [Paper, string][] = [
  [pulled, 'Zurückgezogen'],
  [possible, 'Möglicherweise zurückgezogen, Zuordnung unsicher'],
  [doubted, 'Bedenken der Redaktion'],
  [corrected, 'Korrigiert'],
]

const checked: NoticeCheck = { available: true, as_of: '2026-12-20' }
const unchecked = 'Hinweise auf zurückgezogene Arbeiten konnten nicht vollständig geprüft werden.'
const query = 'schlaf gedächtnis'

async function serve(page: Page, items: Paper[], notices?: NoticeCheck, detailNotices = notices) {
  const check = notices && { notices }
  await page.route('**/api/scholar?*', (route) => {
    const asked = new URL(route.request().url()).searchParams
    if (asked.has('stats')) {
      const stats: CatalogStats = {
        size: 6, withDoi: 6, openAccess: 0, links: 3, fields: { Psychology: 6 }, years: { 2020: 6 },
        semanticAvailable: false, ...check,
      }
      return route.fulfill({ json: stats })
    }
    if (asked.has('id')) {
      const paper = items.find(({ id }) => id === asked.get('id'))
      if (!paper) return route.fulfill({ status: 404, json: {} })
      const others = items.filter((item) => item !== paper && item !== copy)
      const detail: Detail = {
        paper, references: others, citedBy: others.filter((item) => item === pulled), related: others,
        ...(detailNotices && { notices: detailNotices }),
      }
      return route.fulfill({ json: detail })
    }
    const result: Result = {
      items, total: items.length, size: 6, fields: ['Psychology'], method: asked.get('method') || 'hybrid', ...check,
    }
    return route.fulfill({ json: result })
  })
}

const row = (page: Page, { title }: Paper) =>
  page.locator('.sRow').filter({ has: page.getByRole('button', { name: title, exact: true }) })
const openWork = async (page: Page, paper: Paper) => {
  await row(page, paper).getByRole('button', { name: paper.title, exact: true }).click()
  const detail = page.getByLabel('Publikation', { exact: true })
  await expect(detail.locator('.sPaperTitle')).toHaveText(paper.title)
  await expect(detail.getByRole('heading', { name: 'Zitationsnetz' })).toBeAttached()
  return detail
}
const fits = async (page: Page) =>
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width)

const path = '/lesepfad?q=' + encodeURIComponent('Hilft Schlaf dem Gedächtnis?')
const findPath = async (page: Page) => {
  await page.goto(path)
  await expect(page.locator('.deepResult')).toBeVisible()
  return page.locator('.deepResult')
}

test('mark a hit, explain its notice in the detail view and keep it out of recommendations', async ({ page }) => {
  await serve(page, works, checked)
  await page.goto('/?view=results&q=' + encodeURIComponent(query))
  // Search still finds a retracted work, otherwise nobody would learn about it.
  await expect(page.locator('.sRow')).toHaveCount(works.length)
  for (const [paper, text] of signs) await expect(row(page, paper).locator('.notice')).toHaveText(text)
  await expect(row(page, plain).locator('.notice')).toHaveCount(0)
  await expect(page.locator('.noticeState')).toHaveCount(0)
  await fits(page)

  let detail = await openWork(page, pulled)
  const box = detail.locator('.noticeBox')
  await expect(box).toHaveText(/^Zurückgezogen\s*laut Retraction Watch, 3\. November 2026 · Mitteilung lesen$/)
  await expect(box.getByRole('link')).toHaveAttribute('href', pulled.notice!.url!)
  await expect(detail.locator('.noticeState')).toHaveCount(0)
  await detail.getByRole('button', { name: 'Speichern', exact: true }).click()
  await page.keyboard.press('Escape')

  detail = await openWork(page, plain)
  await expect(detail.locator('.noticeBox')).toHaveCount(0)
  // The citation network is a record and stays complete. A recommendation is a choice.
  const cited = detail.locator('.braidLeft .work, .braidRight .work').filter({ hasText: pulled.title })
  await expect(cited).toHaveCount(2)
  await expect(cited.locator('.notice')).toHaveText(['Zurückgezogen', 'Zurückgezogen'])
  const related = detail.locator('.related .work')
  await expect(related).toHaveCount(3)
  await expect(related.filter({ hasText: pulled.title })).toHaveCount(0)
  await expect(related.filter({ hasText: possible.title }).locator('.notice')).toHaveText(signs[1][1])

  await page.goto('/?view=library')
  await expect(page.locator('.shelf li').filter({ hasText: pulled.title }).locator('.notice')).toHaveText('Zurückgezogen')
})

test('leave certain retractions out of the reading path and keep uncertain ones with a warning', async ({ page }) => {
  await serve(page, works, checked)
  const result = await findPath(page)
  const stops = result.locator('.deepPath > li')
  await expect(stops).toHaveCount(4)
  for (const [paper, text] of signs.slice(1))
    await expect(stops.filter({ hasText: paper.title }).locator('.notice')).toHaveText(text)
  await expect(stops.filter({ hasText: plain.title }).locator('.notice')).toHaveCount(0)
  // Neither the work, its second entry nor a citation to it may lead there.
  await expect(result.locator('.deepTrails li')).not.toHaveCount(0)
  await expect(result).not.toContainText(pulled.title)
  await expect(result).not.toContainText(unchecked)
  await fits(page)

  const download = page.waitForEvent('download')
  await result.getByRole('button', { name: 'Markdown' }).click()
  const markdown = await readFile(await (await download).path(), 'utf8')
  expect(markdown).not.toContain(pulled.title)
  expect(markdown).not.toContain(pulled.doi)
  expect(markdown).toMatch(/im Alter.+Möglicherweise zurückgezogen, Zuordnung unsicher laut Retraction Watch/)
  expect(markdown).toMatch(/bei Kindern.+Bedenken der Redaktion laut Seite der Publikation/)
})

test('offer no reading path if every match is retracted', async ({ page }) => {
  await serve(page, [pulled, copy], checked)
  await page.goto(path)
  await expect(page.getByRole('main').getByRole('alert')).toContainText('Keine passenden Publikationen')
  await expect(page.locator('.deepResult')).toHaveCount(0)
})

test('say that the check is missing, once per view', async ({ page, isMobile }) => {
  await serve(page, [plain, possible], { available: false })
  await page.goto('/?view=results&q=' + encodeURIComponent(query))
  await expect(page.locator('.noticeState')).toHaveText(unchecked)
  // On phones the work covers the list, so it has to repeat the note.
  const detail = await openWork(page, plain)
  await expect(detail.locator('.noticeState')).toHaveCount(isMobile ? 1 : 0)
  await expect(await findPath(page)).toContainText(unchecked)
  await page.goto('/')
  await page.getByRole('button', { name: 'Daten & Methodik' }).click()
  await expect(page.getByRole('dialog')).toContainText(unchecked)
})

test('name a check that fails only for the opened work', async ({ page }) => {
  await serve(page, [plain, possible], checked, { available: false })
  await page.goto('/?view=results&q=' + encodeURIComponent(query))
  const detail = await openWork(page, plain)
  await expect(detail.locator('.noticeState')).toHaveText(unchecked)
  await expect(page.locator('.noticeState')).toHaveCount(1)
  await expect(await findPath(page)).toContainText(unchecked)
})

test('stay silent about older data that never had a check', async ({ page }) => {
  await serve(page, [plain])
  await page.goto('/?view=results&q=' + encodeURIComponent(query))
  await openWork(page, plain)
  await expect(page.locator('.notice, .noticeLine, .noticeState')).toHaveCount(0)
  await expect(await findPath(page)).not.toContainText(unchecked)
  await page.goto('/')
  await page.getByRole('button', { name: 'Daten & Methodik' }).click()
  await expect(page.getByRole('dialog')).toContainText('Welche Literatur ist enthalten?')
  await expect(page.getByRole('dialog')).not.toContainText('zurückgezogen')
})
