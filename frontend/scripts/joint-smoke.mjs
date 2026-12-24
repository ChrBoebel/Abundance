/** Simulated runs of the joint search for workspace-smoke.mjs. No provider is called. */
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { expect } from '@playwright/test'

const token = 'j'.repeat(48)
const started = '2026-12-24T10:00:00.000Z'
const at = (seconds) => new Date(Date.parse(started) + seconds * 1000).toISOString()
// The service must not send these texts. If it does, they must not travel any further.
const quotes = { note: 'PRIVATE quote' }
const leaked = /PRIVATE|quotes|excerpt|has_exact_quote|claim_checks|claimChecks|artifacts|span_id/

const evidence = [
  { id: 'original', title: 'Randomisiertes Experiment', url: 'https://example.test/original',
    origins: ['catalog', 'web'], used: true, relation: 'supports', is_primary: true },
  { id: 'note', title: 'Notiz zum Experiment', url: 'https://example.test/note',
    origins: ['passages'], used: true, relation: 'supports', is_primary: false,
    passage: { text_basis: 'paraphrase', document_id: 'note-1', start: 0, end: 80 } },
  { id: 'reply', title: 'Kritische Replikation', url: 'https://example.test/reply',
    origins: ['web'], used: true, relation: 'challenges', is_primary: true },
  { id: 'overview', title: 'Knappe Übersicht', url: 'https://example.test/overview',
    origins: ['web'], used: false, secondary: true, relation: 'context', is_primary: false },
  { id: 'aside', title: 'Unzitierte Randnotiz', url: 'https://example.test/aside',
    origins: ['web'], used: false, relation: 'context', is_primary: false },
].map((source) => ({
  secondary: false, ...source, cited: source.id !== 'aside', read: source.id !== 'aside',
  source_kind: 'academic', published_at: null, excerpt: 'PRIVATE excerpt',
}))

const claims = [
  ['Die Kündigungen gingen zurück.', 'supports', ['original', 'note']],
  ['Die Leistung stieg überall.', 'insufficient', ['overview']],
  ['Der Effekt hält zehn Jahre.', 'not_checked', ['note']],
  ['Alle Berufe profitieren.', 'contradicts', ['original']],
].map(([statement, verdict, evidence_ids], i) => ({
  id: 'claim-' + i, statement, verdict, evidence_ids, confidence: 'medium', uncertainty_notes: [], quotes,
  counter_evidence: [
    { summary: 'Die Replikation fand einen kleineren Effekt.', evidence_ids: ['reply'], verdict: 'supports' },
    { summary: 'Die Übersicht nennt Ausnahmen.', evidence_ids: ['overview'], verdict: 'not_checked' },
  ].slice(i, i + 1).map((counter) => ({ ...counter, impact: 'medium', quotes })),
}))

const track = (origin, status, query_count, hit_count, opened_count, cited_count, used_count, read_count) =>
  ({ origin, status, query_count, hit_count, opened_count, cited_count, used_count, read_count })

const report = {
  inquiry_id: 'joint', title: 'Hybrides Arbeiten bei Trip.com', summary: 'Die Kündigungen gingen zurück.',
  markdown: '# Hybrides Arbeiten bei Trip.com', confidence: 'medium', completed_at: at(60),
  claims, evidence, open_questions: [],
  tracks: [track('catalog', 'ok', 2, 3, 1, 1, 1, 1), track('passages', 'ok', 2, 2, 1, 1, 1, 1), track('web', 'ok', 3, 5, 4, 3, 2, 3)],
}
const claim_checks = [
  ['claim-0', 'original', 'supports', true],
  ['claim-0', 'note', 'insufficient', false],
  ['claim-1', 'overview', 'insufficient', false],
  ['claim-3', 'original', 'contradicts', true],
].map(([claim_id, evidence_id, verdict, has_exact_quote]) => ({ claim_id, evidence_id, verdict, has_exact_quote }))
const verification = {
  status: 'partial', claim_count: 4, verified_claim_count: 3, pair_count: 5, verified_pair_count: 4,
  supported_claim_count: 1, insufficient_claim_count: 1, contradicted_claim_count: 1,
  unverifiable_claim_count: 1, not_checked_claim_count: 1,
}
const evaluation = {
  total_claims: 4, total_sources: 5, claim_evidence_coverage: 1, challenged_claim_ratio: 0.25,
  primary_source_ratio: 0.4, broken_evidence_links: 0, open_question_count: 0,
  evidence_assessment: { status: 'partial', evidence_count: 5, assessed_count: 4 },
  claim_verification: verification,
}

const step = (operation, start, seconds, outcome = 'succeeded') =>
  ({ span_id: 'PRIVATE span', operation, outcome, started_at: at(start), duration_ms: seconds * 1000 })
const metrics = {
  duration_ms: 60000, stage_duration_ms: {}, event_count: 40, evidence_count: 5, claim_count: 4,
  model: 'deepseek-v4.1-flash-1214', mode: 'quick',
  usage: {
    input_tokens: 40000, output_tokens: 5000, total_tokens: 45000,
    model_calls: 12, priced_calls: 12, cost_usd: 0.0123,
  },
  embedding_usage: {
    input_tokens: 30, output_tokens: 0, total_tokens: 30, model_calls: 1, priced_calls: 1, cost_usd: 0.00000123,
  },
  web_usage: {
    search_calls: 3, extract_calls: 1, fallback_searches: 1, failed_calls: 1,
    urls_requested: 2, urls_extracted: 1, credits: 7.5, unreported_calls: 1,
  },
  manifest: { started_at: started, artifacts: [{ name: 'local-corpus-vectors', version: 'lexical-only' }] },
  operations: [
    step('plan.create', 0, 5),
    ...Array.from({ length: 6 }, (_, i) => step('evidence.search', 5, 4, i === 5 ? 'failed' : 'succeeded')),
    step('evidence.open', 10, 4), step('works.screen', 14, 1),
    ...Array.from({ length: 5 }, (_, i) => step('evidence.read', 15, i === 4 ? 6 : 5, i === 4 ? 'failed' : 'succeeded')),
    step('evidence.gaps', 22, 3), step('evidence.search', 26, 3), step('claims.compose', 30, 8),
    step('claims.units', 38, 2), step('claim.verify', 40, 6), step('claims.repair', 47, 3), step('future.step', 50, 1),
    step('report.write', 52, 6),
  ],
}

/** Verification is switched off and the web cannot be reached. */
const unchecked = {
  report: {
    ...report, title: 'Bericht ohne Prüfung', summary: 'Keine Aussage wurde geprüft.',
    claims: claims.map((claim) => ({
      ...claim, verdict: 'not_checked',
      counter_evidence: claim.counter_evidence.map((counter) => ({ ...counter, verdict: 'not_checked' })),
    })),
    evidence: evidence.map((source) => ({ ...source, used: false })),
    tracks: [
      track('catalog', 'ok', 1, 2, 1, 1, 0), track('passages', 'empty', 1, 0, 0, 0, 0),
      track('web', 'unavailable', 1, 0, 0, 0, 0),
    ],
  },
  evaluation: {
    ...evaluation,
    claim_verification: {
      ...verification, status: 'disabled', verified_claim_count: 0, verified_pair_count: 0, supported_claim_count: 0,
      insufficient_claim_count: 0, contradicted_claim_count: 0, unverifiable_claim_count: 4, not_checked_claim_count: 4,
    },
  },
  metrics: {
    ...metrics, usage: { ...metrics.usage, priced_calls: 9, cost_usd: null }, web_usage: null,
    operations: metrics.operations.filter(({ operation }) => !/^claims?\.(verify|repair)$/.test(operation)),
  },
}

const retraction = {
  status: 'retracted', source: 'retraction_watch', date: '2026-11-03', url: 'https://doi.org/10.5555/notice.1',
}
const possible = { status: 'retracted', source: 'retraction_watch', uncertain: true }
const concern = { status: 'expression_of_concern', source: 'page' }
const listed = { title: 'Im Katalog gesperrte Studie', url: 'https://example.test/listed', origins: ['catalog'], notice: retraction }
/** Announced as a source first. Its own page then reveals the retraction. */
const revealed = {
  evidence_id: 'revealed', title: 'Später gesperrte Studie', url: 'https://example.test/revealed?token=PRIVATE',
  origins: ['web'], notice: { status: 'retracted', source: 'page' },
}
const uncheckedNotices = 'Hinweise auf zurückgezogene Arbeiten konnten nicht vollständig geprüft werden.'

const equivalenceNote = 'Zur Einordnung: Ein Äquivalenztest prüft, ob eine Wirkung innerhalb festgelegter Grenzen liegt. ' +
  'Auch ein erfolgreicher Test würde nicht zeigen, dass sie genau null ist.'
const caveatText = 'Ein Äquivalenztest zeigt nicht, dass eine Wirkung genau null ist.'
/** Only the marker of the service counts, neither an unknown one nor the words in a claim or its notes. */
const equivalence = [
  { statement: 'Die Leistung unterschied sich laut Äquivalenztest nicht.', caveat: 'equivalence_test', uncertainty_notes: [equivalenceNote] },
  { caveat: 'future_test' },
  { statement: 'Ein Äquivalenztest wurde nicht berichtet.', uncertainty_notes: ['Ein Äquivalenztest fehlt.'] },
]

/** Two retracted works were removed. An uncertain match and a concern stay as warnings. */
const noted = {
  report: {
    ...report, title: 'Bericht mit Publikationshinweisen',
    claims: claims.map((claim, i) => ({ ...claim, ...equivalence[i] })),
    evidence: evidence.map((source) => ({
      ...source, ...(source.id === 'original' ? { notice: concern } : source.id === 'reply' ? { notice: possible } : {}),
    })),
    excluded: [listed, revealed], notices: { available: true, as_of: '2026-12-20' },
  },
  evaluation, claim_checks, metrics,
}

/** Every new field is damaged. The report must stay readable without them. */
const damaged = {
  report: {
    ...report, title: 'Bericht mit defekten Feldern', excluded: [{ ...listed, notice: possible }],
    notices: { available: true }, tracks: [{ origin: 'web', status: 'ok' }, null, 'web'],
    claims: claims.map((claim) => ({ ...claim, verdict: { name: 'supports' } })),
    evidence: evidence.map((source) => ({ ...source, origins: ['future', 7], used: 'yes', cited: 1, secondary: null, passage: { start: -1 } })),
  },
  evaluation: { ...evaluation, claim_verification: { ...verification, not_checked_claim_count: 9 } },
  claim_checks: [{ claim_id: 'claim-0' }],
  metrics: {
    ...metrics, web_usage: { credits: 'viele' }, embedding_usage: { cost_usd: -1 }, operations: [step('future.step', 0, 1)],
  },
}

/** A completed run from before the joint search, as the service still stores it. */
const older = {
  report: {
    ...report, title: 'Archivlauf vor v14', tracks: undefined,
    claims: claims.map(({ id, statement, evidence_ids, confidence, uncertainty_notes }) =>
      ({ id, statement, evidence_ids, confidence, uncertainty_notes, counter_evidence: [] })),
    evidence: evidence.map(({ id, title, url, relation, source_kind, is_primary }) =>
      ({ id, title, url, relation, source_kind, is_primary })),
  },
  metrics: {
    ...metrics, web_usage: undefined, embedding_usage: undefined,
    operations: [step('plan.create', 0, 5), step('evidence.search', 5, 4), step('evidence.assess', 10, 9), step('report.synthesize', 20, 9)],
  },
}

export async function checkJointRuns({ browser, baseURL, width, password, service, frame }) {
  const mobile = width < 1024
  const context = await browser.newContext({
    baseURL, viewport: { width, height: 844 }, isMobile: mobile, hasTouch: mobile, serviceWorkers: 'block',
    // Count these runs apart from the main check, which already uses most of the login limit.
    extraHTTPHeaders: { 'x-forwarded-for': 'joint-' + width },
  })
  await context.route('**/*', (route) =>
    new URL(route.request().url()).origin === baseURL ? route.continue() : route.abort(),
  )
  const page = await context.newPage()
  const crashes = []
  page.on('pageerror', (error) => crashes.push(error.message))
  const heading = (name) => page.getByRole('heading', { name, exact: true })
  const button = (name) => page.getByRole('button', { name })
  const send = (type, data, stage) => service.stream.write(frame(type, data, stage))
  const fits = async () =>
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'Page overflows')
  const stored = () => page.evaluate(() => localStorage.getItem('abundance_history') || '')
  const lanes = page.getByRole('list', { name: 'Suchwege' }).getByRole('listitem')
  const section = (title) => page.locator('.findings').filter({ has: heading(title) })
  const protocol = page.locator('.runDetails summary')
  const foot = page.locator('.runFoot')
  const checks = page.getByRole('region', { name: 'Prüfung je Quelle' })
  const excluded = page.locator('details.excluded')
  const noticeState = page.locator('.noticeState').filter({ visible: true })

  // Confirmed, opposing, unconfirmed and uncited sources of the open report.
  const evidenceCounts = async (...expected) => {
    for (const [i, role] of ['supports', 'challenges', 'unconfirmed', 'context'].entries())
      await expect(page.locator(`.legend .${role} b`)).toHaveText(expected[i] === undefined ? [] : [String(expected[i])])
  }
  const exported = async () => {
    const downloading = page.waitForEvent('download')
    await button('Markdown').click()
    return readFile(await (await downloading).path(), 'utf8')
  }

  const start = async (question) => {
    if (await button(/^Neue DeepSearch$/).first().isVisible()) await button(/^Neue DeepSearch$/).first().click()
    await page.getByRole('textbox', { name: 'Forschungsfrage' }).fill(question)
    await Promise.all([
      page.waitForResponse('**/api/research-runs/stream'),
      button('DeepSearch starten').click(),
    ])
  }
  const search = (id, origin, round, query, relation = 'supports') =>
    send('evidence.search.started', { unit_id: id, origin, round, query, relation }, 'evidence')
  const found = (id, origin, round, hit_count, lead_count) =>
    send('evidence.search.completed', { unit_id: id, origin, round, hit_count, lead_count }, 'evidence')
  const lost = (id, origin, round) => send('evidence.search.failed', { unit_id: id, origin, round }, 'evidence')
  const finish = (run) => {
    send('report.completed', { ...run, content: run.report.markdown, metrics: undefined }, 'report')
    send('run.metrics', { metrics: run.metrics }, 'report')
    service.stream.end(frame('run.completed', {}, 'report'))
  }

  service.readiness = { retrieval_mode: 'hybrid', corpus_kind: 'configured', rag_embeddings: 'openrouter' }
  service.runs = []
  await page.goto('/login')
  await page.getByLabel('Passwort', { exact: true }).fill(password)
  await button('Anmelden').click()
  await page.waitForURL('**/workspace')

  // Live view with three tracks, two rounds, a failure and events of a newer service.
  await start('Lauf mit Prüfung')
  search('a', 'catalog', 1, 'Suchtext Katalog')
  search('b', 'passages', 1, 'Suchtext Notizen')
  search('c', 'web', 1, 'Suchtext Web')
  search('d', 'web', 1, 'Suchtext Einwand', 'challenges')
  service.stream.write('data: {broken\n\n')
  send('future.event', { run_id: 'x' }, 'review')
  send('evidence.assessment.started', {}, 'future-stage')
  await expect(heading('Quellen suchen')).toBeVisible({ timeout: 30000 })
  await expect(lanes).toHaveText([/Katalog.*1 Suche läuft/, /Textstellen.*1 Suche läuft/, /Web.*2 Suchen laufen/])
  found('a', 'catalog', 1, 0, 3)
  found('b', 'passages', 1, 1, 1)
  found('c', 'web', 1, 4, 0)
  lost('d', 'web', 1)
  await expect(lanes).toHaveText([/Katalog.*3 Funde/, /Textstellen.*2 Funde/, /Web.*4 Funde, 1 Suche fehlgeschlagen/])
  for (const source of [...evidence, { ...evidence[0], url: 'javascript:alert(1)' }])
    send('evidence.discovered', { evidence: source }, 'evidence')
  send('evidence.opening.completed', { round: 1, lead_count: 4, opened_count: 2 }, 'evidence')
  send('review.completed', { round: 1, gap_count: 1, follow_up_count: 3 }, 'review')
  await expect(heading('Lesen und Lücken finden')).toBeVisible()
  const rounds = page.locator('.trailRounds').getByRole('listitem')
  await expect(rounds).toHaveText(['Runde 1: 2 von 4 Originalen geöffnet, 1 Lücke gefunden, dazu wird nachgesucht'])
  await page.getByText('5 Quellen gefunden').click()
  await expect(page.getByRole('link', { name: /Randomisiertes Experiment/ })).toContainText('über Katalog und Web')
  await page.getByText('4 Suchanfragen').click()
  await expect(page.locator('.searchQueries')).toContainText('Gegenfrage an das Web, Suche unvollständig')

  for (const origin of ['catalog', 'passages', 'web']) search('2' + origin, origin, 2, 'Suchtext Lücke')
  await expect(heading('Quellen suchen, zweite Runde')).toBeVisible()
  for (const origin of ['catalog', 'passages', 'web']) found('2' + origin, origin, 2, origin === 'web' ? 1 : 0, 0)
  send('evidence.opening.completed', { round: 2, lead_count: 0, opened_count: 0 }, 'evidence')
  send('review.completed', { round: 2, gap_count: 0, follow_up_count: 0 }, 'review')
  await expect(rounds).toHaveCount(2)
  await expect(rounds.last()).toHaveText('Runde 2: keine Hinweise auf weitere Originale')
  await fits()
  send('synthesis.started', {}, 'synthesis')
  await expect(heading('Aussagen bilden')).toBeVisible()
  send('claim.verification.started', {}, 'verification')
  await expect(heading('Aussagen prüfen')).toBeVisible()
  send('report.writing.started', {}, 'report')
  await expect(heading('Bericht schreiben')).toBeVisible()
  finish({ report, evaluation, claim_checks, metrics })

  // The finished report separates confirmed claims from all others.
  await expect(heading(report.title)).toBeVisible()
  await expect(section('Durch Quellen gestützt').locator('summary')).toHaveText([/Die Kündigungen gingen zurück/])
  await expect(section('Nicht bestätigt').locator('summary')).toHaveText([
    /Beleg reicht nicht aus/, /Ohne Prüfergebnis/, /Quelle widerspricht/,
  ])
  await expect(lanes).toHaveText([
    /3 Treffer, 1 gelesen, 1 zitiert/,
    /2 Treffer, 1 gelesen, 1 zitiert/,
    /5 Treffer, 3 von 4 gelesen, 3 zitiert/,
  ])
  const objections = page.locator('.findingBody .challenge h3')
  await section('Durch Quellen gestützt').locator('summary').click()
  await section('Nicht bestätigt').locator('summary').first().click()
  await expect(objections).toHaveText(['Einwand', 'Einwand, nicht geprüft'])
  await expect(protocol).toContainText('3 von 4 Aussagen geprüft')
  await protocol.click()
  await expect(page.locator('.runLegend')).toHaveText(/Finden.*Prüfen.*Schreiben/)
  const rows = page.getByRole('list', { name: 'Zeitlicher Ablauf' }).getByRole('listitem')
  await expect(rows).toHaveText([
    /^Suchplan/, /^Suche · 7 · 1 fehlgeschlagen/, /^Original öffnen/, /^Titel auswählen/,
    /^Quelle lesen · 5 · 1 fehlgeschlagen/, /^Lückenprüfung/, /^Aussagen formulieren/, /^Einheiten korrigieren/,
    /^Aussagenprüfung/, /^Aussagen nachbessern/, /^Bericht schreiben/,
  ])
  await expect(page.locator('.runOutcome')).toHaveText(
    '1 gestützt · 1 unzureichend belegt · 1 widersprochen · 1 ohne Prüfergebnis',
  )
  await expect(foot).toContainText('DeepSeek V4.1 Flash 1214')
  await expect(foot).toContainText('45.000 Tokens')
  await expect(foot).toContainText('0,0123 USD')
  await expect(foot).toContainText('Websuche · mindestens 7,5 Credits, eigene Abrechnung')
  await expect(foot).toContainText('1 von 4 Web-Aufrufen fehlgeschlagen')
  await expect(foot).toContainText('1 Ersatzsuche im Web')
  await expect(foot).toContainText('davon OpenRouter-Embeddings · 0,00000123 USD')
  await expect(foot).toContainText('Lokale Belegsuche · nur Wortsuche')
  await expect(checks).toContainText('2 von 2 Quellen geprüft')
  await expect(checks).toContainText('0 von 1 Quelle geprüft')
  await expect(checks).toContainText(/Durch die Quelle gestützt.* · über Katalog und Web/)
  await fits()

  // The browser keeps the public report. Quotes, pair checks and queries stay out.
  const archive = await stored()
  assert.match(archive, /"tracks"/)
  assert.match(archive, /"read_count":3/)
  assert.match(archive, /"read":false/)
  assert.doesNotMatch(archive, leaked)
  assert.doesNotMatch(archive, /Suchtext/)
  assert.doesNotMatch(await page.content(), /PRIVATE/)
  await evidenceCounts(2, 1, 1, 1)
  const markdown = await exported()
  assert.match(markdown, /## Durch Quellen gestützt\s+„Gestützt“ ist ein KI-Urteil, keine Prüfung durch Menschen[^#]+### Die Kündigungen gingen zurück[^#]+## Nicht bestätigt/)
  assert.match(markdown, /\*\*Einwand:\*\* Die Replikation[\s\S]+\*\*Einwand, nicht geprüft:\*\* Die Übersicht/)
  assert.match(markdown, /### Der Effekt hält zehn Jahre\.[^#]+Ohne Prüfergebnis/)
  assert.match(markdown, /Hybrides Arbeiten bei Trip\.com/)
  assert.match(markdown, /<https:\/\/example\.test\/aside> · nicht ausgewertet/)
  assert.doesNotMatch(markdown, leaked)
  await page.emulateMedia({ media: 'print' })
  await expect(page.locator('.printVersion')).toContainText('Ohne Prüfergebnis')
  await page.emulateMedia({ media: 'screen' })

  // Verification off: nothing may look confirmed, and a missing price is not zero.
  await start('Lauf ohne Prüfung')
  search('a', 'web', 1, 'Suchtext')
  lost('a', 'web', 1)
  await expect(lanes.nth(2)).toHaveText(/Web.*Nicht erreichbar/)
  send('review.completed', { round: 1, gap_count: 0, gap_review_failed: true, follow_up_count: 0 }, 'review')
  await expect(rounds.first()).toHaveText('Runde 1: Lückenprüfung fehlgeschlagen')
  // Without verification the service goes straight to the report. The skipped step stays open.
  send('report.writing.started', {}, 'report')
  await expect(heading('Bericht schreiben')).toBeVisible()
  await expect(page.locator('.progressSteps li').filter({ hasText: 'Aussagen prüfen' })).not.toHaveAttribute('data-state')
  await expect(page.locator('.progressSteps li').filter({ hasText: 'Aussagen bilden' })).toHaveAttribute('data-state', 'done')
  finish(unchecked)
  await expect(heading(unchecked.report.title)).toBeVisible()
  await expect(section('Durch Quellen gestützt')).toHaveCount(0)
  await expect(section('Aussagen ohne Prüfergebnis')).toContainText('Keine Aussage gilt als bestätigt.')
  await expect(section('Aussagen ohne Prüfergebnis').locator('summary')).toHaveText(Array(4).fill(/Ohne Prüfergebnis/))
  await expect(lanes).toHaveText([/1 ausgewählt, 1 zitiert$/, /1 Suche, kein Treffer/, /Nicht erreichbar$/])
  await section('Aussagen ohne Prüfergebnis').locator('summary').first().click()
  await expect(objections).toHaveText(['Einwand, nicht geprüft', 'Einwand, nicht geprüft'])
  await expect(protocol).toContainText('Aussagenprüfung deaktiviert')
  await protocol.click()
  await expect(checks).toHaveCount(0)
  await expect(page.locator('.runLegend')).not.toContainText('Prüfen')
  await expect(page.locator('.runLead')).toContainText('Die Aussagen wurden nicht geprüft.')
  await expect(page.locator('.runOutcome')).toHaveCount(0)
  await expect(rows.filter({ hasText: 'Aussagenprüfung' })).toHaveCount(0)
  await expect(foot).toContainText('unbekannt (Preise für 9 von 12 Aufrufen)')
  await expect(foot).not.toContainText('Credits')

  await evidenceCounts(0, 0, 4, 1)
  const unverified = await exported()
  assert.match(unverified, /## Aussagen ohne Prüfergebnis\s+Für diesen Bericht liegt kein Prüfergebnis vor/)
  assert.doesNotMatch(unverified, /gestützt|## Kernaussagen|\*\*Einwand:\*\*/)
  assert.match(unverified, /\*\*Einwand, nicht geprüft:\*\* Die Replikation/)

  // Only a certain retraction removes a work, even after it was announced as a source.
  await start('Lauf mit Publikationshinweisen')
  search('a', 'catalog', 1, 'Suchtext')
  for (const source of [...noted.report.evidence, { ...evidence[0], id: 'revealed', title: revealed.title, url: revealed.url }])
    send('evidence.discovered', { evidence: source }, 'evidence')
  const trail = page.locator('details').filter({ hasText: 'Quellen gefunden' })
  await expect(trail.locator('summary')).toHaveText(/6 Quellen gefunden/)
  await trail.locator('summary').click()
  await expect(trail.getByRole('link', { name: revealed.title })).toBeVisible()
  await expect(excluded).toHaveCount(0)
  // The service never excludes an uncertain match. The browser must not follow if it does.
  send('evidence.excluded', { round: 1, works: [listed, { ...listed, evidence_id: 'reply', title: 'Kritische Replikation', notice: possible }] }, 'evidence')
  await expect(excluded.locator('summary')).toHaveText(/1 zurückgezogenes Werk ausgeschlossen/)
  await expect(trail.locator('summary')).toHaveText(/6 Quellen gefunden/)
  send('evidence.excluded', { round: 2, works: [listed, revealed] }, 'evidence')
  await expect(excluded.locator('summary')).toHaveText(/2 zurückgezogene Werke ausgeschlossen/)
  await expect(trail.locator('summary')).toHaveText(/5 Quellen gefunden/)
  await expect(trail.getByRole('link', { name: revealed.title })).toHaveCount(0)
  await expect(trail.getByRole('link', { name: /Kritische Replikation/ })).toContainText('Möglicherweise zurückgezogen, Zuordnung unsicher')
  await expect(trail.getByRole('link', { name: /Randomisiertes Experiment/ })).toContainText('Bedenken der Redaktion')
  const checkExcluded = async () => {
    await expect(excluded.locator('summary')).toHaveText(/2 zurückgezogene Werke ausgeschlossen/)
    await excluded.locator('summary').click()
    await expect(excluded.getByRole('listitem')).toHaveText([
      /Im Katalog gesperrte Studie.*Zurückgezogen\s*laut Retraction Watch, 3\. November 2026 · Mitteilung lesen/,
      /Später gesperrte Studie.*Zurückgezogen\s*laut Seite der Publikation$/,
    ])
    await expect(excluded.getByRole('link')).toHaveCount(3)
    assert.doesNotMatch(await page.content(), /PRIVATE/)
    await fits()
  }
  // A closed claim shows the caveat next to its unchanged verdict, and only the marked claim does.
  const checkCaveat = async (shared = false) => {
    const claim = section('Durch Quellen gestützt').locator('details').filter({ hasText: equivalence[0].statement })
    await expect(claim).not.toHaveAttribute('open')
    await expect(claim.locator('summary small.claimCaveat')).toBeVisible()
    await expect(page.locator('.findings summary small.claimCaveat')).toHaveText([caveatText])
    const rating = page.locator('details').filter({ has: page.getByText('Aussagen bewerten', { exact: true }) })
    if (shared) return expect(page.locator('.claimCaveat')).toHaveCount(1)
    // The private lists repeat it, since they show the claim without its report.
    const privateLists = [[protocol, page.locator('.pairChecks')], [rating.locator('summary'), rating]]
    for (const [toggle, list] of privateLists) {
      const caveat = list.locator('small.claimCaveat')
      await expect(caveat).toHaveText([caveatText])
      await expect(caveat).toBeHidden()
      await toggle.click()
      await expect(caveat).toBeVisible()
      await fits()
    }
    for (const [toggle] of privateLists.reverse()) await toggle.click()
  }
  await checkExcluded()
  finish(noted)
  await expect(heading(noted.report.title)).toBeVisible()
  await checkExcluded()
  await expect(noticeState).toHaveCount(0)
  await evidenceCounts(2, 1, 1, 1)
  // A closed claim already warns about its source.
  await expect(section('Durch Quellen gestützt').locator('.claimNotice')).toHaveText(/Quelle mit Hinweis:\s*Bedenken der Redaktion/)
  await checkCaveat()
  assert.match(await stored(), /"excluded"/)
  assert.match(await stored(), /"caveat":"equivalence_test"/)
  assert.doesNotMatch(await stored(), /future_test/)
  assert.doesNotMatch(await stored(), leaked)
  const notices = await exported()
  const [sources, removed] = notices.split('## Ausgeschlossene Arbeiten')
  assert.equal(sources.split(equivalenceNote).length, 2, 'The full note belongs to the marked claim, once')
  assert.match(sources, /Kritische Replikation[^\n]+Möglicherweise zurückgezogen, Zuordnung unsicher laut Retraction Watch/)
  assert.match(sources, /Randomisiertes Experiment[^\n]+Bedenken der Redaktion laut Seite der Publikation/)
  assert.doesNotMatch(sources, /gesperrte Studie/)
  assert.match(removed, /Der Bericht stützt sich nicht auf sie\./)
  assert.match(removed, /Im Katalog gesperrte Studie — <https:\/\/example\.test\/listed> · Zurückgezogen laut Retraction Watch · 3\. November 2026 · <https:\/\/doi\.org\/10\.5555\/notice\.1>/)
  assert.match(removed, /Später gesperrte Studie — <https:\/\/example\.test\/revealed> · Zurückgezogen laut Seite der Publikation/)
  assert.match(removed, /Publikationshinweise nach Retraction Watch, Stand 20\. Dezember 2026/)
  assert.doesNotMatch(removed, /Replikation/)
  assert.doesNotMatch(notices, leaked)
  await page.emulateMedia({ media: 'print' })
  await expect(page.locator('.printVersion').getByRole('heading', { name: '2 zurückgezogene Werke ausgeschlossen' })).toBeVisible()
  // Print shows every note in full and needs no short form.
  await expect(page.locator('.printVersion').getByText(equivalenceNote)).toBeVisible()
  await expect(page.locator('.printVersion')).not.toContainText(caveatText)
  await page.emulateMedia({ media: 'screen' })

  await start('Lauf mit defekten Feldern')
  // The exclusions of the previous run must not carry over.
  await expect(excluded).toHaveCount(0)
  finish(damaged)
  await expect(heading(damaged.report.title)).toBeVisible()
  await expect(section('Kernaussagen').locator('summary')).toHaveCount(4)
  await expect(page.locator('.verdictMark')).toHaveCount(0)
  await expect(lanes).toHaveCount(0)
  // An uncertain match in the list of exclusions counts as an incomplete check, not as retracted.
  await expect(excluded).toHaveCount(0)
  await expect(noticeState).toHaveText(uncheckedNotices)
  await protocol.click()
  await expect(foot).not.toContainText('Credits')
  await expect(checks).toHaveCount(0)

  // A failed and an interrupted run return to the question without a stored report.
  for (const [question, message] of [
    ['Lauf mit Abbruch', 'Kein Suchweg war erreichbar.'],
    ['Lauf ohne Ende', 'Die Verbindung zum Lauf wurde unerwartet beendet.'],
  ]) {
    await start(question)
    search('a', 'catalog', 1, 'Suchtext')
    await expect(lanes).toHaveCount(3)
    service.stream.end(question === 'Lauf mit Abbruch'
      ? 'data: ' + JSON.stringify({ type: 'run.failed', message, data: { code: 'no_evidence' } }) + '\n\n'
      : undefined)
    await expect(page.getByText(message)).toBeVisible()
    await expect(page.getByRole('textbox', { name: 'Forschungsfrage' })).toHaveValue(question)
    assert.doesNotMatch(await stored(), new RegExp(question))
  }

  // The stored history shows the new run next to an older one with its limits.
  const record = (id, question, run) => ({
    id, status: 'completed', inquiry: { question }, model: 'deepseek-v4.1-flash-1214', created_at: at(60), ...run,
  })
  service.runs = [
    record('joint', 'Gespeicherter v14-Lauf', { report, evaluation, claim_checks, metrics }),
    record('older', 'Gespeicherter v13-Lauf', older),
    record('unchecked', 'Gespeicherter Lauf ohne Prüfung', unchecked),
    record('noted', 'Gespeicherter Lauf mit Hinweisen', noted),
  ]
  await page.evaluate(() => localStorage.removeItem('abundance_history'))
  await Promise.all([page.waitForResponse('**/api/research-runs'), page.reload()])
  const open = async (name) => {
    if (mobile) await button('Verlauf öffnen').click()
    await page.getByRole('complementary', { name: 'DeepSearch-Verlauf und Einstellungen' })
      .getByRole('button', { name }).click()
  }
  await open(/^Gespeicherter v14-Lauf/)
  await expect(section('Nicht bestätigt').locator('summary')).toHaveCount(3)
  await expect(lanes).toHaveCount(3)
  await expect(page.locator('.claimCaveat')).toHaveCount(0)
  await open(/^Gespeicherter Lauf mit Hinweisen/)
  await expect(heading(noted.report.title)).toBeVisible()
  await checkCaveat()
  await open(/^Gespeicherter v13-Lauf/)
  await expect(heading(older.report.title)).toBeVisible()
  await expect(section('Kernaussagen').locator('summary')).toHaveCount(4)
  await expect(page.locator('.verdictMark')).toHaveCount(0)
  await protocol.click()
  await expect(rows).toHaveText([/^Suchplan/, /^Websuche 1/, /^Quellenprüfung/, /^Synthese/])
  await expect(page.locator('.olderRun')).toContainText('vor der gemeinsamen Suche')
  await evidenceCounts(3, 0, undefined, 2)

  // The comparison must not present unchecked claims next to confirmed ones as equals.
  if (mobile) await button('Verlauf öffnen').click()
  await button('Synthesen vergleichen').click()
  const comparison = page.getByRole('dialog')
  await comparison.getByLabel('Linker Bericht').selectOption('joint')
  await comparison.getByLabel('Rechter Bericht').selectOption('unchecked')
  const columns = comparison.locator('.markdown-content')
  await expect(columns.first().getByRole('heading', { name: 'Durch Quellen gestützt' })).toBeVisible()
  await expect(columns.first()).toContainText('Quelle widerspricht')
  await expect(columns.last().getByRole('heading', { name: 'Aussagen ohne Prüfergebnis' })).toBeVisible()
  await expect(columns.last()).not.toContainText(/gestützt|Kernaussagen/)
  await expect(comparison).toContainText('Aussagenprüfung deaktiviert')
  await button('Vergleich schließen').click()

  // Shared pages show verdicts and tracks, but no private diagnostics.
  for (const { run, title, counts } of [
    { run: { report, evaluation, claim_checks, metrics }, title: 'Nicht bestätigt', counts: [2, 1, 1, 1] },
    { run: noted, title: 'Nicht bestätigt', counts: [2, 1, 1, 1] },
    { run: unchecked, title: 'Aussagen ohne Prüfergebnis', counts: [0, 0, 4, 1] },
    { run: older, title: 'Kernaussagen', counts: [3, 0, undefined, 2] },
  ]) {
    service.shared = { ...run, created_at: at(60) }
    const body = await (await page.request.get('/api/shared/' + token)).text()
    assert.doesNotMatch(body, leaked)
    assert.doesNotMatch(body, /credits|model_calls|manifest/)
    await page.goto('/shared/' + token)
    await expect(heading(run.report.title)).toBeVisible({ timeout: 30000 })
    await expect(page.locator('.runDetails')).toHaveCount(0)
    await expect(lanes).toHaveCount(run === older ? 0 : 3)
    await expect(section(title)).toBeVisible()
    await evidenceCounts(...counts)
    // Reports from before the check say nothing about it.
    await expect(noticeState).toHaveCount(0)
    if (run === noted) {
      assert.doesNotMatch(body, /future_test/)
      await checkCaveat(true)
      await checkExcluded()
    } else {
      await expect(page.locator('.claimCaveat')).toHaveCount(0)
      await expect(excluded).toHaveCount(0)
    }
    await fits()
  }
  // The bundled catalog sample has no list of notices and must say so.
  await page.goto('/?view=results&q=deep+learning')
  await expect(page.locator('.sRow').first()).toBeVisible({ timeout: 30000 })
  await expect(noticeState).toHaveText(uncheckedNotices)
  assert.deepEqual(crashes, [])
  service.runs = service.shared = undefined
  await context.close()
  console.log(`Joint search smoke passed at ${width}px`)
}
