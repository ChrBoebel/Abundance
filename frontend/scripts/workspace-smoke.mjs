/**
 * Run from frontend with node scripts/workspace-smoke.mjs. Requires installed Chrome.
 * With --standalone it checks a copy of the finished build in .next/standalone instead of next dev.
 */
import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { once } from 'node:events'
import { cp, mkdtemp, readFile, rm, symlink, writeFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { basename, join } from 'node:path'
import { chromium, expect } from '@playwright/test'
import { firstEditable, holdFrames } from '../e2e/late-frames.mjs'
import { checkJointRuns } from './joint-smoke.mjs'
import { startUpstash } from './upstash-fixture.mjs'

const standalone = process.argv.includes('--standalone')
const host = '127.0.0.1'
const root = await mkdtemp(join(tmpdir(), 'abundance-workspace-'))
const password = randomBytes(32).toString('hex')
const question = 'Wie helfen Bäume & Grünflächen bei 30 °C? #1'
const report = {
  inquiry_id: 'sample',
  title: 'Schatten im Stadtpark',
  summary: 'Lokaler Testbericht',
  markdown: '# Schatten im Stadtpark',
  confidence: 'medium',
  completed_at: '2025-01-01T10:00:00Z',
  claims: ['Der Stadtpark ist schattig.', 'Die Bäume schützen vor Wärme.'].map((statement, i) => ({
    id: 'claim-' + i, statement, confidence: 'medium', uncertainty_notes: [],
    evidence_ids: ['source'], counter_evidence: [],
  })),
  evidence: [{
    id: 'source', title: 'Parks', url: 'https://example.test/parks', source_kind: 'other',
    is_primary: false, relation: 'context',
  }],
  open_questions: [],
}
const evaluation = {
  total_claims: 2, total_sources: 1, claim_evidence_coverage: 1, challenged_claim_ratio: 0,
  primary_source_ratio: 0, broken_evidence_links: 0, open_question_count: 0,
  evidence_assessment: { status: 'complete', evidence_count: 1, assessed_count: 1 },
  claim_verification: {
    status: 'partial', claim_count: 2, verified_claim_count: 1, pair_count: 2, verified_pair_count: 1,
    supported_claim_count: 1, insufficient_claim_count: 0, contradicted_claim_count: 0,
    unverifiable_claim_count: 1,
  },
}
const metrics = {
  duration_ms: 5000, stage_duration_ms: {}, mode: 'quick', model: 'deepseek', event_count: 5,
  evidence_count: 1, claim_count: 2, usage: {
    input_tokens: 80, output_tokens: 20, total_tokens: 100, model_calls: 3, priced_calls: 2, cost_usd: null,
  },
  manifest: { started_at: '2025-01-01T10:00:00Z' },
  operations: [
    { operation: 'claim.verify', outcome: 'succeeded', started_at: '2025-01-01T10:00:03Z', duration_ms: 2000 },
  ],
}
const claim_checks = [{claim_id: 'claim-0', evidence_id: 'source', verdict: 'supports', has_exact_quote: true}]
const token = 's'.repeat(48)

function frame(type, data, stage = 'synthesis') {
  return 'data: ' + JSON.stringify({ type, stage, data }) + '\n\n'
}

// Two works stand in for the configured catalog. Deep learning is also in the bundled sample of the app, so a
// silent switch to that sample would find it as well. The size tells both apart.
const works = [
  { id: 'W2919115771', title: 'Deep learning', authors: ['Yann LeCun'], year: 2015, venue: 'Nature', doi: '10.1038/nature14539' },
  { id: 'W9000000001', title: 'Deep learning im Testkatalog', authors: ['Ada Muster'], year: 2020, venue: 'Testjournal', doi: '10.5555/catalog.1' },
].map((work) => ({
  ...work, url: 'https://doi.org/' + work.doi, citations: 10, field: 'Computer Science', references: [],
  openAccess: true, source: 'OpenAlex', keywords: [],
}))

/** The answers of the scholar service in the shape the BFF expects, or undefined for an unknown work. */
function catalog(kind, args) {
  const profile = (items) => ({
    size: items.length, withDoi: items.length, openAccess: items.length, links: 0, semanticAvailable: false,
    fields: { 'Computer Science': items.length }, years: Object.fromEntries(items.map(({ year }) => [year, 1])),
  })
  const notices = { available: false }
  if (kind === 'stats') return { ...profile(works), notices }
  if (kind === 'paper') {
    const paper = works.find(({ id }) => id === args.get('id'))
    return paper && { paper, references: [], citedBy: [], related: [], referenceCount: 0, citedByCount: 0, notices }
  }
  const q = args.get('q').toLowerCase()
  const items = works.filter(({ title, doi }) => doi === q || title.toLowerCase().includes(q))
  return {
    items, total: items.length, size: works.length, fields: ['Computer Science'], method: args.get('method'),
    semanticAvailable: false, profile: profile(items), notices,
  }
}

// Hold the stream open until the browser has actually rendered the search step.
// joint-smoke.mjs drives the stream itself and supplies its own runs and share.
const service = { stream: undefined, readiness: undefined, runs: undefined, shared: undefined, overloaded: false }
const backend = createServer((request, response) => {
  const path = request.url.split('?')[0]
  if (path === '/ready') return response.end(JSON.stringify({ status: 'ready', corpus_path: '/private/corpus', ...service.readiness }))
  if (service.shared && path.startsWith('/api/v1/shared/')) return response.end(JSON.stringify(service.shared))
  if (path === '/api/v1/shared/' + token) {
    // Simulate accidental fields from an upstream rollout. Only the
    // public report, selected metrics and creation date may cross the BFF.
    return response.end(JSON.stringify({
      report: { ...report, claim_checks }, evaluation: { ...evaluation, claim_checks },
      claim_checks, metrics, created_at: report.completed_at,
    }))
  }
  if (path === '/api/v1/research-runs') {
    if (service.runs) return response.end(JSON.stringify({ items: service.runs }))
    const prior = {
      id: 'previous',
      status: 'completed',
      inquiry: { question: 'Welche Parks gibt es?' },
      model: 'deepseek',
      report: { ...report, title: 'Frühere Analyse' },
    }
    const current = {
      id:'current', status:'completed', inquiry: { question }, model: 'deepseek', report, metrics, evaluation,
      claim_checks, created_at: report.completed_at,
    }
    return response.end(JSON.stringify({ items: service.stream?.writableEnded ? [current,prior] : [prior] }))
  }
  if (path === '/api/v1/research-runs/stream') {
    request.resume()
    service.stream = response
    response.writeHead(200, { 'Content-Type': 'text/event-stream' })
    response.write(frame('run.accepted', { run_id: service.runs ? 'joint-' + Date.now() : 'current' }, 'inquiry'))
    if (service.runs) return
    response.write(frame('evidence.search.started', { unit_id: '1', query: 'Stadtklima' }, 'evidence'))
    return
  }
  const kind = path.match(/^\/api\/v1\/scholar\/(stats|search|paper)$/)?.[1]
  if (kind && !service.overloaded) {
    const answer = catalog(kind, new URL(request.url, 'http://' + host).searchParams)
    return answer ? response.end(JSON.stringify(answer)) : response.writeHead(404).end()
  }
  response.writeHead(503).end('PRIVATE queue is full')
})

async function listen(server) {
  server.listen(0, host)
  await once(server, 'listening')
  return server.address().port
}

// Next.js copies .env files into the standalone build. They must not reach the test server.
const copy = (from, to = from) =>
  cp(from, join(root, to), { recursive: true, filter: (path) => !basename(path).startsWith('.env') })

async function prepare() {
  if (standalone) {
    await copy('.next/standalone', '.')
    await copy('public')
    await copy('.next/static')
    return
  }
  // Allowlist application sources. Never copy .env files, build output or browser state.
  const files = [
    'app', 'components', 'lib', 'public', 'package.json', 'tsconfig.json',
    'proxy.ts', 'next.config.js', 'postcss.config.js', 'tailwind.config.js',
  ]
  for (const file of files) await copy(file)
  await symlink(join(process.cwd(), 'node_modules'), join(root, 'node_modules'), 'junction')
  await writeFile(
    join(root, 'fonts.cjs'),
    `module.exports = new Proxy({}, { get: () => '@font-face { font-family: Fixture; src: local("Arial"); }' })`,
  )
}

/** A question from the address and an early addition to it must survive a late first frame. */
async function checkEarlyDraft(context) {
  const page = await context.newPage()
  const paint = await holdFrames(page)
  const addition = ' Und im Winter?'
  await page.goto('/workspace#' + encodeURIComponent(question))
  assert.equal(await firstEditable(page), question)
  const field = page.getByRole('textbox', { name: 'Forschungsfrage' })
  await field.press('End')
  await field.pressSequentially(addition)
  await expect(field).toHaveValue(question + addition)
  await paint()
  await expect(field).toHaveValue(question + addition)
  assert.equal(new URL(page.url()).hash, '')
  await page.close()
}

/** An overloaded catalog must not turn into the bundled sample, and a retry must reach the real one again. */
async function checkOverload(page) {
  const search = '/?view=results&q=10.1038%2Fnature14539'
  const failed = page.getByRole('main').getByRole('alert')
  const hits = page.locator('.sRow')
  service.overloaded = true
  try {
    for (const query of ['stats=1', 'q=10.1038%2Fnature14539', 'id=' + works[0].id]) {
      const response = await page.request.get('/api/scholar?' + query)
      assert.deepEqual([query, response.status(), await response.text()], [query, 503, ''])
    }
    await page.goto(search)
    await expect(failed).toContainText('Das hat nicht geklappt')
    await expect(failed).toContainText('Der Katalog ist momentan nicht erreichbar.')
    await expect(hits).toHaveCount(0)
    // Still overloaded: a retry alone must not bring up the sample either.
    await Promise.all([
      page.waitForResponse((response) => response.url().includes('/api/scholar?q=') && response.status() === 503),
      failed.getByRole('button', { name: 'Erneut versuchen' }).click(),
    ])
    await expect(failed).toContainText('Das hat nicht geklappt')
    await expect(hits).toHaveCount(0)
  } finally {
    service.overloaded = false
  }
  await failed.getByRole('button', { name: 'Erneut versuchen' }).click()
  await expect(hits.locator('h3')).toHaveText([works[0].title])
  await expect(page.locator('.hitsSource')).toHaveText(`OpenAlex, ${works.length} Publikationen`)
  await expect(failed).toHaveCount(0)
}

async function checkWorkspace(browser, baseURL, width) {
  service.stream = undefined
  service.readiness = width < 1024
    ? { retrieval_mode: 'local', corpus_kind: 'sample', rag_embeddings: 'local' }
    : { retrieval_mode: 'hybrid', corpus_kind: 'configured', rag_embeddings: 'openrouter' }
  // The mobile run falls back to word search although local vectors are configured.
  metrics.manifest.artifacts = [{
    name: 'local-corpus-vectors',
    version: width < 1024 ? 'lexical-only' : 'openrouter-intfloat-multilingual-e5-large-1024-7cd55dea-v1',
  }]
  metrics.embedding_usage = width < 1024 ? undefined : {
    input_tokens: 30, output_tokens: 0, total_tokens: 30, model_calls: 1, priced_calls: 1, cost_usd: 0.00000123,
  }
  const mobile = width < 1024
  const context = await browser.newContext({
    baseURL, viewport: { width, height: 844 }, isMobile: mobile, hasTouch: mobile, serviceWorkers: 'block',
  })
  await context.route('**/*', (route) =>
    new URL(route.request().url()).origin === baseURL ? route.continue() : route.abort(),
  )
  const page = await context.newPage()
  let submissions = 0
  page.on('request', (request) => {
    if (request.url() === baseURL + '/api/research-runs/stream') submissions++
  })
  const button = (name) => page.getByRole('button', { name })
  const field = page.getByRole('textbox', { name: 'Forschungsfrage' })
  const openDraft = async (draft) => {
    await page.waitForURL('**/login#*')
    await page.getByLabel('Passwort', { exact: true }).fill(password)
    await button('Anmelden').click()
    await expect(field).toHaveValue(draft, { timeout: 30000 })
    await expect(page).toHaveURL(baseURL + '/workspace')
  }
  const history = page.getByRole('complementary', { name: 'DeepSearch-Verlauf und Einstellungen' })
  const showHistory = async () => {
    if (mobile) await button('Verlauf öffnen').click()
    await expect(history).toBeVisible()
  }

  await Promise.all([page.waitForResponse('**/api/scholar?stats=1'), page.goto('/')])
  await page.getByRole('textbox', { name: 'Literatur suchen' }).fill(question)
  await page.getByRole('link', { name: 'Mit DeepSearch prüfen' }).click()
  await expect(field).toHaveValue(question, { timeout: 30000 })
  await expect(page).toHaveURL(baseURL + '/deepsearch')
  await expect(page.getByRole('button', { name: /^Im (Katalog|Web)/ })).toHaveCount(0)
  assert.equal(submissions, 0)
  await button('DeepSearch vorbereiten').click()
  await openDraft(question)
  if (standalone) {
    // A second tab must leave the draft in the first one alone.
    await checkEarlyDraft(context)
    await expect(field).toHaveValue(question)
  }
  const start = page.locator('.startResearch')
  await expect(start).toContainText(mobile
    ? 'in einer kuratierten Auswahl von Studiennotizen (RAG). Die Websuche ist aus.'
    : 'Durchsucht den Katalog, Textstellen in einem eigenen Belegbestand und das Web über Tavily.')
  await expect(start).toContainText(mobile
    ? 'Fehlt der lokale Vektorindex, gilt die Wortsuche.'
    : 'Suchfragen können für die Vektorsuche zusätzlich an OpenRouter gehen und kosten.')
  await expect(start).toContainText('Frage und Quellenauszüge gehen an kostenpflichtige KI-Modelle über OpenRouter')
  assert.doesNotMatch(await (await page.request.get('/api/health')).text(), /corpus_path|private/)
  assert.equal(submissions, 0)

  const [submitted] = await Promise.all([
    page.waitForResponse('**/api/research-runs/stream'),
    button('DeepSearch starten').click(),
  ])
  assert.match(submitted.headers()['cache-control'], /private, no-store/)
  await expect(page.getByRole('heading', { name: 'Quellen suchen' })).toBeVisible({ timeout: 30000 })
  service.stream.end(frame('report.completed', { report, content: report.markdown, evaluation, claim_checks }) +
    frame('run.metrics', { metrics }) + frame('run.completed', {}))
  const heading = page.getByRole('heading', { name: report.title, exact: true })
  await expect(heading).toBeVisible()
  const protocol = page.locator('.runDetails summary')
  await expect(protocol).toContainText('1 von 2 Aussagen geprüft')
  await protocol.click()
  await expect(page.getByRole('list', { name: 'Zeitlicher Ablauf' })).toContainText('Aussagenprüfung')
  await expect(page.locator('.runOutcome')).toContainText('1 ungeprüft oder nicht prüfbar')
  const foot = page.locator('.runFoot')
  await expect(foot).toContainText('Preise für 2 von 3 Aufrufen')
  await expect(foot).toContainText(mobile
    ? 'Lokale Belegsuche · nur Wortsuche'
    : 'Lokale Belegsuche · mit Vektoren über OpenRouter')
  if (mobile) await expect(foot).not.toContainText('davon')
  else await expect(foot).toContainText('davon OpenRouter-Embeddings · 0,00000123 USD')
  const checks = page.getByRole('region', {name:'Prüfung je Quelle'})
  await expect(checks).toContainText('Durch die Quelle gestützt')
  await expect(checks).toContainText('Ohne Prüfergebnis')
  await expect(checks.getByRole('link').first()).toHaveAttribute('href','https://example.test/parks')
  assert.doesNotMatch(await page.evaluate(() => localStorage.getItem('abundance_history') || ''), /claimChecks|claim_checks|has_exact_quote|artifacts|lexical-only|e5-large/)
  const downloading = page.waitForEvent('download')
  await button('Markdown').click()
  const file = await downloading
  const markdown = await readFile(await file.path(), 'utf8')
  assert.match(markdown, /Schatten im Stadtpark/)
  assert.doesNotMatch(markdown, /Prüfung je Quelle|has_exact_quote|Durch die Quelle gestützt|Ohne Prüfergebnis/)
  await page.emulateMedia({media:'print'})
  await expect(checks).toBeHidden()
  await page.emulateMedia({media:'screen'})
  await protocol.click()
  await showHistory()
  if (mobile) {
    await expect(button('Verlauf schließen')).toBeFocused()
    await page.keyboard.press('Escape')
    await expect(button('Verlauf öffnen')).toBeFocused()
    await showHistory()
  }
  await button('Synthesen vergleichen').click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page.getByRole('dialog')).toContainText('1 von 2 Aussagen geprüft')
  await button('Vergleich schließen').click()
  await expect(button('Synthesen vergleichen')).toBeFocused()
  await history.getByRole('button', { name: 'Neue DeepSearch' }).click()
  await field.fill('Entwurf')
  await showHistory()
  await history.getByRole('button', { name: 'Neue DeepSearch' }).click()
  await expect(field).toHaveValue('')

  const [stored] = await Promise.all([page.waitForResponse('**/api/research-runs'), page.reload()])
  assert.match(stored.headers()['cache-control'], /private, no-store/)
  await showHistory()
  await history.getByRole('button', { name: /^Wie helfen Bäume/ }).click()
  await expect(heading).toBeVisible()
  await expect(protocol).toContainText('1 von 2 Aussagen geprüft')
  await protocol.click()
  await expect(checks).toContainText('Ohne Prüfergebnis')
  await protocol.click()
  await button('Abmelden').click()
  await page.waitForURL(baseURL + '/')
  assert.equal((await page.request.get('/api/research-runs')).status(), 401)
  const shared = await page.request.get('/api/shared/' + token)
  assert.equal(shared.status(), 200)
  assert.match(shared.headers()['cache-control'], /private, no-store/)
  const publicBody = await shared.json()
  assert.equal(publicBody.report.title, report.title)
  assert.equal(publicBody.evaluation.total_claims, 2)
  assert.doesNotMatch(JSON.stringify(publicBody), /has_exact_quote|claim_checks|model_calls|manifest|embedding_usage|corpus_search/)

  await checkOverload(page)
  await page.goto('/?q=10.1038%2Fnature14539')
  await button(/^Deep learning$/).click()
  const dialog = page.getByLabel('Publikation', { exact: true })
  const link = dialog.getByRole('link', { name: 'DeepSearch zur Publikation vorbereiten' })
  await expect(link).toHaveAttribute('href', /^\/workspace#[^#?]+$/)
  const draft = decodeURIComponent((await link.getAttribute('href')).split('#')[1])
  assert.match(draft, /Deep learning.*2015.*10\.1038\/nature14539/)
  assert.ok(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth + 1))
  await link.click()
  await openDraft(draft)
  await field.fill('Geänderte Forschungsfrage')
  await expect(field).toHaveValue('Geänderte Forschungsfrage')
  assert.equal(submissions, 1, 'Opening or editing a paper draft must not submit another research run')
  if (!standalone) {
    // In next dev a second tab can reload the first one through hot reloading, which would clear its draft.
    await page.close()
    await checkEarlyDraft(context)
  }
  await context.close()
  console.log(`Workspace smoke passed at ${width}px`)
}

/** The server as in production. Its secrets are random and end with this process. */
function startStandalone(env) {
  const secret = () => randomBytes(32).toString('hex')
  return spawn(process.execPath, ['server.js'], {
    cwd: root,
    stdio: 'ignore',
    env: {
      ...env,
      ...upstash.env,
      NODE_ENV: 'production',
      HOSTNAME: host,
      RATE_LIMIT_KEY_SECRET: secret(),
      RESEARCH_BACKEND_TOKEN: secret(),
    },
  })
}

function startDev(env, port) {
  return spawn(process.execPath, ['node_modules/next/dist/bin/next', 'dev', '--webpack', '-H', host, '-p', port], {
    cwd: root,
    stdio: 'ignore',
    env: {
      ...env,
      CI: '1',
      NEXT_FONT_GOOGLE_MOCKED_RESPONSES: join(root, 'fonts.cjs'),
      npm_config_registry: env.RESEARCH_BACKEND_URL,
    },
  })
}

let app
let browser
let upstash
try {
  await prepare()
  const backendURL = `http://${host}:${await listen(backend)}`
  if (standalone) upstash = await startUpstash()
  const probe = createServer()
  const port = String(await listen(probe))
  probe.close()
  await once(probe, 'close')
  const baseURL = `http://${host}:${port}`
  const env = { PATH: process.env.PATH, HOME: root }
  const settings = {
    ...env,
    PORT: port,
    APP_ORIGIN: baseURL,
    APP_PASSWORD: password,
    SESSION_SECRET: randomBytes(32).toString('hex'),
    RESEARCH_BACKEND_URL: backendURL,
    NEXT_TELEMETRY_DISABLED: '1',
  }
  app = standalone ? startStandalone(settings) : startDev(settings, port)
  await expect.poll(async () => {
    if (app.exitCode !== null) throw new Error('Temporary Next.js server exited during startup')
    return fetch(baseURL).then((response) => response.status, () => 0)
  }, { timeout: 90000 }).toBe(200)
  browser = await chromium.launch({
    channel: 'chrome', env,
    args: ['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'],
  })
  for (const width of [1440, 390]) {
    await checkWorkspace(browser, baseURL, width)
    await checkJointRuns({ browser, baseURL, width, password, service, frame })
  }
  upstash?.check()
} catch (error) {
  console.error(error.message.replaceAll(password, '[redacted]'))
  process.exitCode = 1
} finally {
  // A failed step must not leave the later ones undone.
  await browser?.close().catch(() => undefined)
  backend.close()
  backend.closeAllConnections()
  if (app && app.exitCode === null && app.signalCode === null) {
    const force = setTimeout(() => app.kill('SIGKILL'), 5000)
    app.kill('SIGTERM')
    await once(app, 'exit')
    clearTimeout(force)
  }
  await upstash?.close().catch(() => undefined)
  await rm(root, { recursive: true, force: true })
}
