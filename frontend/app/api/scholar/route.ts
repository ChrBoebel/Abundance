import { catalogIdentifiers, quotedPhrases, titleWords } from '../../../lib/catalog-query'
import { withPageLinks } from '../../../lib/catalog-links'
import { backendRequest } from '../../../lib/backend'
import { cleanCatalogNotices } from '../../../lib/notices'
import { type CatalogStats, type Paper, perPage, readQuery } from '../../../lib/scholar'
import { isSavedPaper } from '../../../lib/scholar-library'
import sample from '../../../lib/sample.json'
import { previewMatcher } from '../../../lib/scholar-preview'

const works: Paper[] = sample
// The bundled sample has no list of notices, so it must not look checked.
const unchecked = { available: false }
const byCitations = (a: Paper, b: Paper) => (b.citations ?? 0) - (a.citations ?? 0)
const fields = [...new Set(works.map((w) => w.field))].sort()
function previewStats(records = works): CatalogStats {
  const counts = (key: 'year' | 'field') => {
    const data: Record<string, number> = {}
    for (const paper of records) data[paper[key]] = (data[paper[key]] ?? 0) + 1
    return data
  }
  return {
    size: records.length,
    withDoi: records.filter((work) => work.doi).length,
    openAccess: records.filter((work) => work.openAccess).length,
    links: records.reduce((sum, work) => sum + work.references.length, 0),
    fields: counts('field'),
    years: counts('year'),
    semanticAvailable: false,
    preview: true,
    notices: unchecked,
  }
}

const isRow = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const isCount = (v: unknown): v is number => typeof v === 'number' && Number.isSafeInteger(v) && v >= 0
const isHistogram = (v: unknown) => isRow(v) && Object.values(v).every(isCount)
const isProfile = (v: unknown) => isRow(v) && isHistogram(v.fields) && isHistogram(v.years) && isCount(v.openAccess)
const isPaperList = (v: unknown): v is Paper[] => Array.isArray(v) && v.every(isSavedPaper)

/** Check the data used by the catalog, result list and citation network before passing it on. */
function isUsable(payload: unknown, kind: 'stats' | 'paper' | 'search', args: URLSearchParams) {
  if (!isRow(payload)) return false
  if (kind === 'paper') {
    return (
      isSavedPaper(payload.paper) &&
      payload.paper.id === args.get('id') &&
      isPaperList(payload.references) &&
      isPaperList(payload.citedBy) &&
      ((args.get('related') === 'false' && payload.related === undefined) || isPaperList(payload.related))
    )
  }
  if (!isCount(payload.size)) return false
  if (kind === 'stats') {
    return (
      isProfile(payload) && isCount(payload.withDoi) && isCount(payload.links) &&
      typeof payload.semanticAvailable === 'boolean'
    )
  }
  return (
    isPaperList(payload.items) &&
    isCount(payload.total) &&
    payload.items.length <= payload.total &&
    payload.total <= payload.size &&
    payload.method === args.get('method') &&
    Array.isArray(payload.fields) && payload.fields.every((name) => typeof name === 'string') &&
    (payload.profile === undefined || isProfile(payload.profile))
  )
}

export async function GET(request: Request) {
  const p = new URL(request.url).searchParams
  const id = p.get('id')
  const stats = p.has('stats')
  if (id && !/^W\d{1,20}$/.test(id)) return new Response(null, { status: 400 })
  // The reading path needs citations only. Similar works cost a vector search.
  const related = p.get('related')
  if (related !== null && (related !== '0' || !id || stats)) return new Response(null, { status: 400 })
  const query = readQuery(p)
  const translate = p.get('translate')
  if (!id && !stats && !translate) {
    const keys = catalogIdentifiers(query.q)
    if (keys.length === 1) query.q = keys[0]
  }
  if (translate !== null && (translate !== 'de-en' || query.method !== 'semantic' || id || stats))
    return new Response(null, { status: 400 })
  const limit = Number(p.get('limit') ?? perPage)
  const offset = Number(p.get('offset') || 0)
  if (
    !Number.isInteger(limit) ||
    limit < 1 ||
    limit > 50 ||
    !Number.isInteger(offset) ||
    offset < 0 ||
    offset > 10000 ||
    query.field.length > 100 ||
    (query.since && !/^\d{4}$/.test(query.since))
  )
    return new Response(null, { status: 400 })
  const args = id
    ? new URLSearchParams({ id, ...(related ? { related: 'false' } : {}) })
    : new URLSearchParams({
        q: query.q,
        sort: query.sort,
        method: query.method,
        offset: String(offset),
        limit: String(limit),
        profile: 'true',
        ...(translate ? { translate } : {}),
        ...(query.oa ? { oa: 'true' } : {}),
        ...(query.since ? { since: query.since } : {}),
        ...(query.field ? { field: query.field } : {}),
      })
  // With a configured service the sample would silently replace the catalog, so an outage must stay visible.
  const configured = Boolean(process.env.RESEARCH_BACKEND_URL)
  const kind = stats ? 'stats' : id ? 'paper' : 'search'
  try {
    const upstream = await backendRequest(
      '/api/v1/scholar/' + kind + (stats ? '' : '?' + args),
      { signal: AbortSignal.any([request.signal, AbortSignal.timeout(15000)]) },
      { public: true },
    )
    if (upstream.ok) {
      const payload = await upstream.json()
      if (configured && !isUsable(payload, kind, args)) return new Response(null, { status: 503 })
      cleanCatalogNotices(payload)
      // Only a detail's source record needs its full list of reference IDs.
      if (Array.isArray(payload.items)) payload.items = withPageLinks(payload.items)
      for (const group of ['references', 'related', 'citedBy']) {
        if (Array.isArray(payload[group])) {
          for (const paper of payload[group]) paper.references = []
        }
      }
      return Response.json(payload)
    }
    if (kind === 'paper' && upstream.status === 404) return new Response(null, { status: 404 })
    if (upstream.status === 400 || upstream.status === 422 || upstream.status === 429)
      return new Response(null, { status: upstream.status })
  } catch {
    /* Handled below, together with every other answer that cannot be used. */
  }
  if (configured) return new Response(null, { status: 503 })
  // Standalone preview includes an explicitly labeled sample.
  if (stats) return Response.json(previewStats())
  if (query.method === 'semantic') return new Response(null, { status: 503 })
  if (id) {
    const paper = works.find((w) => w.id === id)
    if (!paper) return new Response(null, { status: 404 })
    const references = works.filter((w) => paper.references.includes(w.id)).sort(byCitations)
    const citedBy = works.filter((w) => w.references.includes(id)).sort(byCitations)
    return Response.json({
      paper,
      preview: true,
      notices: unchecked,
      referenceCount: references.length,
      citedByCount: citedBy.length,
      references: references.slice(0, 40),
      citedBy: citedBy.slice(0, 40),
      ...(related
        ? {}
        : { related: works.filter((w) => w.id !== id && w.field === paper.field).slice(0, 10) }),
    })
  }
  const match = previewMatcher(query.q)
  const matches = works.filter(
    (w) =>
      (!query.field || w.field === query.field) &&
      (!query.oa || w.openAccess) &&
      w.year >= Number(query.since) &&
      match(w),
  )
  const phrase = query.q.toLowerCase().trim()
  const quoted = quotedPhrases(phrase)[0] === phrase
  const whole = quoted ? titleWords(phrase) : phrase
  const exact = (work: Paper) =>
    Number((quoted ? titleWords(work.title) : work.title.toLowerCase().trim()) === whole)
  matches.sort((a, b) => {
    if (query.sort === 'year') return b.year - a.year || byCitations(a, b)
    if (query.sort === 'relevance' && phrase) return exact(b) - exact(a) || byCitations(a, b)
    return byCitations(a, b)
  })
  return Response.json({
    items: withPageLinks(matches.slice(offset, offset + limit)),
    size: works.length,
    total: matches.length,
    fields,
    method: 'sample',
    notices: unchecked,
    profile: previewStats(matches),
  })
}
