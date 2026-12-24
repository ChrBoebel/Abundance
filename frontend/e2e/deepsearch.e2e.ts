import { readFile } from 'node:fs/promises'
import { test, expect, type Page } from '@playwright/test'
import recorded from '../lib/recorded-answers.json'
import joint from '../lib/recorded-run.json'
import type { Paper, Result } from '../lib/scholar'
import { firstEditable, holdFrames } from './late-frames.mjs'

const sampleQuestion = 'Welche Grundlagen hat Deep Learning?'
const field = (page: Page) => page.getByRole('textbox', { name: 'Forschungsfrage' })
const start = (page: Page) => page.getByRole('button', { name: 'Lesepfad finden' })
const trySearch = (page: Page) => page.getByRole('button', { name: 'Kostenlos suchen' })

test('give the question field its full width on a direct visit and after a client navigation', async ({
  page,
}) => {
  // Next.js can load the style sheets in a different order on these two ways in.
  const share = () =>
    field(page).evaluate((el) => el.getBoundingClientRect().width / el.closest('form')!.clientWidth)
  await page.goto('/deepsearch')
  await expect.poll(share).toBeGreaterThan(0.8)
  await field(page).click()
  await page.keyboard.type(sampleQuestion)
  await expect(field(page)).toHaveValue(sampleQuestion)
  await expect(trySearch(page)).toBeEnabled()
  await page.goto('/')
  await page
    .getByRole('navigation', { name: 'Bereiche' })
    .getByRole('link', { name: 'DeepSearch' })
    .click()
  await expect(page).toHaveURL('/deepsearch')
  await expect.poll(share).toBeGreaterThan(0.8)
  await page.getByRole('contentinfo').getByRole('link', { name: 'Lesepfad', exact: true }).click()
  await expect(page).toHaveURL('/lesepfad')
  await expect.poll(share).toBeGreaterThan(0.8)
  await page.reload()
  await expect.poll(share).toBeGreaterThan(0.8)
  await expect(start(page)).toBeEnabled()
})

test('carry a draft through a URL fragment and use the exact work in a reading list', async ({ page }) => {
  const submitted: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.pathname === '/api/scholar' && url.searchParams.has('q'))
      submitted.push(url.searchParams.get('q')!)
  })
  const question = 'Studie zu KI & Deep Learning #1'
  await page.goto('/deepsearch#' + encodeURIComponent(question))
  const input = field(page)
  await expect(input).toHaveValue(question)
  await expect(page).toHaveURL('/deepsearch')
  await input.press('End')
  await input.press('Shift+Enter')
  await expect(input).toHaveValue(question + '\n')
  await input.fill('a'.repeat(257))
  await expect(trySearch(page)).toBeDisabled()
  await expect(input).toHaveAttribute('aria-invalid', 'true')
  expect(submitted).toEqual([])

  const doi = '10.1038/nature14539'
  await input.fill(doi)
  await input.press('Enter')
  await expect(page).toHaveURL('/lesepfad?' + new URLSearchParams({ q: doi }))
  const result = page.locator('.deepResult')
  await expect(result.getByRole('heading', { name: doi })).toBeFocused()
  expect(submitted).toEqual([doi])
  await expect(page.locator('.deepPath > li')).toHaveCount(1)
  await expect(result).toContainText('Metadaten')
  await expect(result).toContainText('Eine Zitation')
  await expect(result).toContainText('Zitationspfade')
  await expect(result.locator('.deepLog')).toContainText(doi)
  await result.getByRole('button', { name: 'Speichern: Deep learning', exact: true }).click()
  await expect(
    result.getByRole('button', {
      name: 'Gespeichert: Deep learning',
      exact: true,
    }),
  ).toHaveAttribute('aria-pressed', 'true')

  const title = result.getByRole('button', {
    name: 'Deep learning',
    exact: true,
  })
  await title.click()
  await expect(page.getByRole('dialog', { name: 'Publikation' })).toContainText('Deep learning')
  await page.keyboard.press('Escape')
  const trail = result.locator('.deepTrails li').first().getByRole('button').last()
  const neighbor = await trail.locator('span').innerText()
  await trail.click()
  await expect(page.getByRole('dialog', { name: 'Publikation' })).toContainText(neighbor)
  await page.keyboard.press('Escape')

  for (const [label, ext, format] of [
    ['Markdown', 'md', /\[\d+\] zitiert \[\d+\]/],
    ['BibTeX', 'bib', /@misc\{/],
    ['RIS', 'ris', /TY  - /],
  ] as const) {
    const download = page.waitForEvent('download')
    await result.getByRole('button', { name: label, exact: true }).click()
    const file = await download
    const text = await readFile(await file.path(), 'utf8')
    expect(file.suggestedFilename()).toBe('abundance-lesepfad.' + ext)
    expect(text).toContain(doi)
    expect(text).toMatch(format)
  }
  await page.reload()
  await expect(result.getByRole('heading', { name: doi })).toBeVisible()
  await expect(
    result.getByRole('button', {
      name: 'Gespeichert: Deep learning',
      exact: true,
    }),
  ).toBeVisible()
})

// Until the page has read its address a question may be refused, but it must never be accepted and then dropped.
for (const started of [false, true]) {
  test(`keep an early question${started ? ' and its start' : ''} if the first frame is late`, async ({ page }) => {
    const paint = await holdFrames(page)
    // The first request leaves in the same effect that reads the address, so React is running by then.
    await Promise.all([page.waitForRequest('**/api/scholar?stats=1'), page.goto('/lesepfad')])
    const sample = page.getByRole('button', { name: sampleQuestion, exact: true })
    const open = await expect(field(page)).toBeEditable({ timeout: 3000 }).then(() => true, () => false)
    // Every run begins with one such request. A second one means that the first run was dropped.
    let runs = 0
    page.on('request', (request) => void (runs += Number(request.url().endsWith('/api/scholar?stats=1'))))
    if (open) {
      await field(page).fill(sampleQuestion)
      if (started) await start(page).click()
    } else {
      await expect(start(page)).toBeDisabled()
      await expect(sample).toBeDisabled()
    }
    await paint()
    if (!open) {
      await field(page).fill(sampleQuestion)
      if (started) await start(page).click()
    }
    if (!started) {
      await expect(field(page)).toHaveValue(sampleQuestion)
      await start(page).click()
    }
    await expect(page.locator('.deepResult').getByRole('heading', { name: sampleQuestion })).toBeVisible({
      timeout: 15000,
    })
    expect(runs).toBe(1)
  })
}

for (const passed of ['', sampleQuestion]) {
  test(`keep an early ${passed ? 'addition to a passed question' : 'DeepSearch question'} if the first frame is late`, async ({
    page,
  }) => {
    const paint = await holdFrames(page)
    await page.goto('/deepsearch' + (passed && '#' + encodeURIComponent(passed)))
    // The field must not open empty first, or the passed question would replace what was typed.
    expect(await firstEditable(page)).toBe(passed)
    await field(page).press('End')
    await field(page).pressSequentially(' Und Wetter?')
    await expect(field(page)).toHaveValue(passed + ' Und Wetter?')
    await paint()
    await expect(field(page)).toHaveValue(passed + ' Und Wetter?')
    await expect(page).toHaveURL('/deepsearch')
  })
}

test('cancel an in-flight plan and handle an interrupted citation lookup', async ({ page }) => {
  await Promise.all([page.waitForResponse('**/api/scholar?stats=1'), page.goto('/lesepfad')])
  const sample = page.getByRole('button', {
    name: sampleQuestion,
    exact: true,
  })
  await sample.click()
  await expect(field(page)).toHaveValue(sampleQuestion)
  await expect(field(page)).toBeFocused()
  let release!: () => void
  const pause = new Promise<void>((resolve) => (release = resolve))
  await page.route(
    '**/api/scholar?stats=1',
    async (route) => {
      await pause
      await route.abort()
    },
    { times: 1 },
  )
  const stats = page.waitForRequest('**/api/scholar?stats=1')
  await start(page).click()
  await stats
  await expect(page.getByRole('status', { name: 'Fortschritt' }).locator('[aria-current=step]')).toHaveCount(
    1,
  )
  await page.getByRole('button', { name: 'Abbrechen' }).click()
  release()
  await expect(page.locator('.deepResult')).toHaveCount(0)
  await expect(field(page)).toBeEditable()
  // Search results already carry the citations among themselves. Without any
  // detail record, only these may appear as a path.
  const known = new Map<string, Paper>()
  await page.route('**/api/scholar?q=*', async (route) => {
    const response = await route.fetch()
    if (response.ok()) for (const work of ((await response.json()) as Result).items) known.set(work.id, work)
    await route.fulfill({ response })
  })
  await page.route('**/api/scholar?id=*', (route) => route.fulfill({ status: 503 }))
  await start(page).click()
  await expect(page.locator('.deepResult')).toContainText('nur teilweise geladen')
  await expect(page.locator('.deepPath > li').first()).toBeVisible()
  const listed = await page.locator('.deepPath h2').allInnerTexts()
  const citations = [...known.values()].flatMap((work) =>
    (work.links ?? []).flatMap((id) => (known.has(id) ? [[work.title, known.get(id)!.title]] : [])),
  )
  const expected = citations.filter((pair) => pair.every((title) => listed.includes(title)))
  const trails = page.locator('.deepTrails li')
  await expect(trails).toHaveCount(Math.min(4, expected.length))
  for (const trail of await trails.all()) {
    expect(expected).toContainEqual(await trail.locator('button > span').allInnerTexts())
    await expect(trail.getByText(/, Station \d+$/)).toHaveCount(2)
  }
  await expect(page.getByRole('main').getByRole('alert')).toHaveCount(0)
})

test('keep unconfigured DeepSearch read-only and show the recorded failure', async ({ page }) => {
  const writes: string[] = []
  page.on('request', (request) => {
    if (request.method() === 'POST' && request.url().includes('/api/')) writes.push(request.url())
  })
  await page.goto('/deepsearch')
  await expect(page.getByRole('button', { name: /^Im (Web|Katalog)/ })).toHaveCount(0)
  await expect(page.getByRole('main')).toContainText('Katalog, Textstellen und Web')
  await expect(page.getByRole('main')).toContainText('nicht freigeschaltet')
  await field(page).fill(sampleQuestion)
  await expect(start(page)).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'DeepSearch vorbereiten' })).toHaveCount(0)
  await expect(page.getByRole('contentinfo').getByRole('link', { name: 'Beispielanalysen' })).toHaveAttribute('href', '/analyse')
  const replay = page.getByRole('button', { name: /^Live-Test ansehen/ })
  await expect(replay).not.toBeVisible()
  await page.getByText('Frühere Läufe, nur mit Websuche', { exact: true }).click()
  await replay.click()
  const dialog = page.getByRole('dialog', {
    name: 'Aufgezeichneter DeepSearch-Test',
  })
  await expect(dialog.getByRole('list', { name: 'Zeitlicher Ablauf' }).getByRole('listitem')).toHaveCount(7)
  await expect(dialog).toContainText('Qualitätsgrenze verfehlt')
  await expect(dialog).toContainText('Modellkosten ohne Tavily')
  await page.keyboard.press('Escape')
  await expect(replay).toBeFocused()
  await expect(field(page)).toHaveValue(sampleQuestion)
  await trySearch(page).click()
  await expect(page).toHaveURL('/lesepfad?' + new URLSearchParams({ q: sampleQuestion }))
  await expect(page.locator('.deepResult')).toContainText(sampleQuestion)
  expect(writes).toEqual([])
})

test('inspect the paid run, its sources and costs offline without submitting a question', async ({ page }) => {
  const calls: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).pathname.startsWith('/api/')) calls.push(request.method())
  })
  await page.goto('/deepsearch')
  const replay = page.getByRole('region', { name: 'Ein echter Lauf im Detail' })
  const firstQuestion = joint.question.split('? ')[0] + '?'
  await expect(replay.getByRole('heading', { level: 3 })).toHaveText(firstQuestion)
  const wholeQuestion = replay.getByText(joint.question, { exact: true })
  await expect(wholeQuestion).toBeHidden()
  await replay.getByText('Ganze Frage', { exact: true }).click()
  await expect(wholeQuestion).toBeVisible()
  const tracks = replay.getByRole('list', { name: 'Suchwege in diesem Lauf' })
  await expect(tracks.getByRole('listitem')).toHaveCount(3)
  for (const [origin, label] of Object.entries({ catalog: 'Katalog', passages: 'Textstellen', web: 'Web' })) {
    const track = joint.tracks.find((entry) => entry.origin === origin)!
    const row = tracks.getByRole('listitem').filter({ hasText: label })
    await expect(row).toContainText(
      `${track.hit_count} Treffer, ${track.opened_count} ausgewählt, ${track.cited_count || 'keine'} zitiert`,
    )
    await expect(row.locator('[data-state]')).toHaveCount(track.query_count)
  }
  const items = replay.getByRole('list', { name: 'Aussagen und Prüfung' }).locator(':scope > li')
  await expect(items).toHaveCount(joint.claims.length)
  await expect(replay).toContainText('keine Prüfung durch Menschen')
  for (const [index, claim] of joint.claims.entries()) {
    const item = items.nth(index)
    await expect(item).toContainText(claim.statement)
    if (claim.verdict === 'supports') {
      await expect(item.locator(':scope > div > .sr-only')).toHaveText('Durch die Quelle gestützt')
    } else {
      await expect(item.locator(':scope > div > .verdictMark')).toHaveAttribute('data-verdict', claim.verdict)
    }
    for (const pair of claim.pairs) {
      const source = joint.sources.find((source) => pair.source === source.id)!
      const link = item.getByRole('link', { name: source.title, exact: true }).first()
      await expect(link).toHaveAttribute('href', source.url)
      const notice = link.locator('..').getByText(/ohne wörtliche Fundstelle/)
      await expect(notice).toHaveCount(pair.bound ? 0 : 1)
    }
  }
  const cited = new Set(joint.claims.flatMap(({ pairs, counter }) => [
    ...pairs.map(({ source }) => source),
    ...counter,
  ]))
  const remaining = joint.sources.filter(({ id }) => !cited.has(id))
  const other = replay.getByRole('list', { name: 'Übrige Quellen' })
  await expect(other).toBeHidden()
  await replay.getByText(`${remaining.length} weitere Quellen, nicht zitiert`, { exact: true }).click()
  await expect(other.getByRole('listitem')).toHaveCount(remaining.length)
  for (const source of joint.sources) {
    const list = cited.has(source.id) ? replay.getByRole('list', { name: 'Aussagen und Prüfung' }) : other
    const link = list.getByRole('link', { name: source.title, exact: true }).first()
    await expect(link).toHaveAttribute('href', source.url)
  }
  await expect(replay.getByRole('heading', { name: 'Was offen bleibt' })).toBeVisible()
  const summary = replay.getByText('Laufzeit und Kosten', { exact: true })
  await summary.focus()
  await page.keyboard.press('Enter')
  await expect(replay.getByRole('list', { name: 'Runden' }).getByRole('listitem')).toHaveCount(joint.rounds.length)
  const log = replay.locator('.runFoot')
  await expect(log).toBeVisible()
  await expect(log).toContainText('Modellkosten ohne Tavily')
  await expect(log).toContainText('davon OpenRouter-Embeddings')
  await expect(log).toContainText(joint.metrics.web_usage.credits.toLocaleString('de-DE') + ' Credits')
  expect(calls).toEqual([])
})

test('run a free reading path from search and restore it from browser history', async ({ page }) => {
  const submissions: string[] = []
  page.on('request', (request) => {
    if (request.method() !== 'GET' || request.url().includes('/api/research-runs'))
      submissions.push(request.url())
  })
  await Promise.all([page.waitForResponse('**/api/scholar?stats=1'), page.goto('/')])
  const free = page.getByRole('button', { name: 'Lesepfad', exact: true })
  await free.click()
  await expect(free).toHaveAttribute('aria-pressed', 'true')
  const q = 'Deep learning & neural networks'
  await field(page).fill(q)
  await field(page).press('Enter')
  await expect(page).toHaveURL('/lesepfad?' + new URLSearchParams({ q }))
  await expect(page.locator('.deepResult h1')).toHaveText(q)
  await page.goBack()
  await expect(page).toHaveURL('/')
  await page.goForward()
  await expect(page.locator('.deepResult h1')).toHaveText(q)
  expect(submissions).toEqual([])
})

test('read every recorded answer with its passages and the unanswered question', async ({ page }) => {
  const writes: string[] = []
  page.on('request', (request) => {
    if (request.method() !== 'GET') writes.push(request.url())
  })
  await page.goto('/deepsearch')
  const area = page.getByRole('region', { name: 'Antwort mit Belegen' })
  await expect(area).toContainText('hier läuft kein Modell')
  await expect(area).toContainText(recorded.model)
  await expect(area).toContainText(recorded.corpus)
  const picks = area.getByRole('group', { name: 'Aufgezeichnete Frage wählen' }).getByRole('button')
  await expect(picks).toHaveCount(4)
  expect(recorded.cases.filter((entry) => !entry.sentences.length)).toHaveLength(1)

  for (const [index, entry] of recorded.cases.entries()) {
    await picks.nth(index).focus()
    await page.keyboard.press('Enter')
    await expect(picks.nth(index)).toHaveText(entry.question)
    await expect(picks.nth(index)).toHaveAttribute('aria-pressed', 'true')
    await expect(area.locator('[aria-pressed=true]')).toHaveCount(1)
    const answered = entry.sentences.length > 0
    await expect(
      area.getByRole('heading', {
        name: answered ? 'Das Modell antwortet' : 'Das Modell antwortet nicht',
        exact: true,
      }),
    ).toBeVisible()
    await expect(area.locator('[data-sentence]')).toHaveText(entry.sentences.map(({ text }) => text))
    await expect(area.getByRole('heading', { name: 'Belegstellen' })).toHaveCount(answered ? 1 : 0)
    const quotes = area.getByRole('blockquote')
    await expect(quotes).toHaveCount(entry.passages.length)
    for (const passage of entry.passages) {
      const quote = quotes.filter({ hasText: passage.text })
      await expect(quote).toHaveAttribute('title', passage.label)
      await expect(quote.getByText(`„${passage.text}“`, { exact: true })).toBeVisible()
      await expect(area.getByRole('link', { name: passage.title })).toHaveAttribute('href', passage.url)
    }
    if (entry.note) await expect(area.getByRole('complementary')).toContainText(entry.note.split(' · ').at(-1)!)
  }
  expect(writes).toEqual([])
})
