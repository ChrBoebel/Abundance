import { bareDoi, doiUrl } from './doi'
import { cleanMetadata } from './publication'
import type { NoticeCheck, PublicationNotice } from './types'

export type Paper = {
  id: string
  title: string
  authors: string[]
  year: number
  venue: string
  doi: string
  doiWarning?: true
  url: string
  citations: number | null
  field: string
  references: string[]
  links?: string[] // outgoing reference IDs within the current result page only
  openAccess: boolean | null
  source: string
  keywords: string[]
  notice?: PublicationNotice
}
export type Result = {
  notices?: NoticeCheck
  items: Paper[]
  total: number
  size: number
  fields: string[]
  method: string
  translatedQuery?: string
  semanticAvailable?: boolean
  profile?: Pick<CatalogStats, 'years' | 'fields' | 'openAccess'>
}
export type CatalogStats = {
  notices?: NoticeCheck
  size: number
  withDoi: number
  openAccess: number
  links: number
  fields: Record<string, number>
  years: Record<string, number>
  semanticAvailable: boolean
  translationAvailable?: boolean
  preview?: boolean
}
export type Detail = {
  notices?: NoticeCheck
  paper: Paper
  references: Paper[]
  citedBy: Paper[]
  related: Paper[]
  referenceCount?: number
  citedByCount?: number
  preview?: boolean
}
/** A detail that may lack the similar works, which need a search of their own. */
export type Citations = Omit<Detail, 'related'> & Partial<Pick<Detail, 'related'>>
export type Query = {
  q: string
  field: string
  since: string
  oa: boolean
  sort: 'relevance' | 'year' | 'citations'
  method: 'hybrid' | 'lexical' | 'crossref' | 'semantic'
}
export const initial: Query = { q: '', field: '', since: '', oa: false, sort: 'relevance', method: 'hybrid' }
export const names: Record<string, string> = {
  'Computer Science': 'Informatik',
  Medicine: 'Medizin',
  'Arts and Humanities': 'Geisteswissenschaften',
  'Physics and Astronomy': 'Physik & Astronomie',
  'Environmental Science': 'Umweltwissenschaften',
  Neuroscience: 'Neurowissenschaften',
  'Social Sciences': 'Sozialwissenschaften',
  Mathematics: 'Mathematik',
  Psychology: 'Psychologie',
  Engineering: 'Ingenieurwesen',
  Energy: 'Energie',
  'Agricultural and Biological Sciences': 'Agrar- und Biowissenschaften',
  Chemistry: 'Chemie',
  'Chemical Engineering': 'Chemieingenieurwesen',
  'Biochemistry, Genetics and Molecular Biology': 'Biochemie und Genetik',
  'Health Professions': 'Gesundheitsberufe',
  'Business, Management and Accounting': 'Betriebswirtschaft',
  'Decision Sciences': 'Entscheidungswissenschaften',
  Dentistry: 'Zahnmedizin',
  'Earth and Planetary Sciences': 'Geowissenschaften',
  'Economics, Econometrics and Finance': 'Wirtschaftswissenschaften',
  'Immunology and Microbiology': 'Immunologie und Mikrobiologie',
  'Materials Science': 'Materialwissenschaften',
  Nursing: 'Pflege',
  'Pharmacology, Toxicology and Pharmaceutics': 'Pharmazie und Toxikologie',
  Veterinary: 'Veterinärmedizin',
}
export const fieldLabel = (field: string) => names[field] || field
export const number = (n: number) => n.toLocaleString('de-DE')
export const perPage = 12
export const yearOptions = [
  2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019, 2018, 2017, 2016, 2015, 2010, 2000, 1990,
]
// Route only questions typed on the start page. A mode chosen by the user
// always wins, and external services are never part of auto-selection.
export function isResearchQuestion(text: string) {
  const q = text.trim()
  const tokens = q.split(/\s+/u)
  return (
    tokens.length >= 3 &&
    (q.endsWith('?') ||
      /^(?:wie|wer|wann|wo|was|wieso|weshalb|warum|welch(?:e|en|er|es|em)|wodurch|inwiefern|wozu)\s/iu.test(
        q,
      ))
  )
}

export function params(query: Query) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(query))
    if (value && value !== initial[key as keyof Query]) search.set(key, String(value))
  return search
}
export function readQuery(search: URLSearchParams): Query {
  const method = search.get('method'),
    sort = search.get('sort')
  return {
    q: (search.get('q') || '').slice(0, 256),
    field: search.get('field') || '',
    since: search.get('since') || '',
    oa: search.get('oa') === 'true',
    sort: sort === 'year' || sort === 'citations' ? sort : 'relevance',
    method: method === 'crossref' || method === 'lexical' || method === 'semantic' ? method : 'hybrid',
  }
}

type CrossrefWork = {
  DOI?: string
  title?: string[]
  author?: (Partial<NameParts> & { name?: string })[]
  published?: { 'date-parts'?: number[][] }
  'container-title'?: string[]
  'is-referenced-by-count'?: number
}

// Crossref gives us name parts. OpenAlex supplies display names only, so never
// guess which word is the surname. A null entry denotes a literal group name.
type NameParts = { given: string; family: string; suffix: string }
type Citable = Paper & { authorParts?: (NameParts | null)[] }

function line(value: unknown) {
  return typeof value === 'string' ? value.replace(/[\s\p{Cc}]+/gu, ' ').trim() : ''
}

const entities: Record<string, string> = {
  amp: '&',
  lt: '<',
  gt: '>',
  quot: '"',
  apos: "'",
  nbsp: ' ',
  ndash: '–',
  mdash: '—',
  rsquo: '’',
  lsquo: '‘',
  ldquo: '“',
  rdquo: '”',
  times: '×',
  minus: '−',
  micro: 'µ',
  plusmn: '±',
  le: '≤',
  ge: '≥',
  deg: '°',
  alpha: 'α',
  beta: 'β',
  gamma: 'γ',
  Delta: 'Δ',
}

function plainText(value: unknown) {
  // Extract text from JATS fragments without putting remote markup in the DOM.
  // Leave comparisons such as "p < 0.05" intact.
  const decoded = line(value).replace(/&(#x[\da-f]+|#\d+|[a-z]+);/gi, (original, entity: string) => {
    if (!entity.startsWith('#')) return Object.hasOwn(entities, entity) ? entities[entity] : original
    const code = /^#x/i.test(entity) ? parseInt(entity.slice(2), 16) : Number(entity.slice(1))
    return code <= 0x10ffff && !(code >= 0xd800 && code <= 0xdfff) ? String.fromCodePoint(code) : original
  })
  return line(
    decoded
      .replace(/<!--[\s\S]*?-->|<(script|style)\b[^>]*>[\s\S]*?<\/\1\s*>/gi, '')
      .replace(/<\/?(?:jats:)?(?:p|break|br)\b[^<>]*>/gi, ' ')
      .replace(/<\/?[a-z][\w:.-]*(?:\s(?:[^<>"']|"[^"]*"|'[^']*')*)?\/?>/gi, ''),
  )
}

function firstText(values: unknown) {
  return Array.isArray(values) ? values.map(plainText).find(Boolean) || '' : ''
}

function publicationYear(value: unknown) {
  return typeof value === 'number' && Number.isInteger(value) && value > 0 && value <= 9999 ? value : 0
}

function fromCrossref(record: CrossrefWork): Citable | null {
  const doi = bareDoi(record?.DOI)
  const title = firstText(record?.title)
  if (!doi || !title) return null
  const authors: string[] = []
  const authorParts: (NameParts | null)[] = []
  for (const author of Array.isArray(record.author) ? record.author : []) {
    const name = plainText(author?.name)
    const given = plainText(author?.given)
    const family = plainText(author?.family)
    const suffix = plainText(author?.suffix)
    if (!name && !given && !family) continue
    authors.push(name || [given, family, suffix].filter(Boolean).join(' '))
    authorParts.push(name ? null : { given, family, suffix })
  }
  const count = record['is-referenced-by-count']
  const work: Citable = {
    id: 'doi:' + doi.toLowerCase(),
    title,
    authors,
    authorParts,
    year: publicationYear(record.published?.['date-parts']?.[0]?.[0]),
    venue: firstText(record['container-title']),
    doi,
    url: doiUrl(doi),
    citations: typeof count === 'number' && Number.isSafeInteger(count) && count >= 0 ? count : null,
    field: '',
    references: [],
    openAccess: null,
    source: 'Crossref',
    keywords: [],
  }
  return cleanMetadata(work)
}
/** The catalog rejected the query itself. Any other failed search is an outage. */
export class QueryError extends Error {}

export async function search(query: Query, offset: number, signal: AbortSignal, limit = perPage): Promise<Result> {
  if (!Number.isInteger(limit) || limit < 1 || limit > 50) throw Error('Bitte wähle 1 bis 50 Treffer.')
  const options = { signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]) }
  if (query.method === 'crossref') {
    const p = new URLSearchParams({
      'query.bibliographic': query.q,
      rows: String(limit),
      offset: String(offset),
      select: 'DOI,title,author,published,container-title,is-referenced-by-count',
    })
    if (query.since) p.set('filter', 'from-pub-date:' + query.since)
    if (query.sort !== 'relevance')
      p.set('sort', query.sort === 'year' ? 'published' : 'is-referenced-by-count')
    const result = await fetch('https://api.crossref.org/works?' + p, options)
    if (!result.ok) throw Error('Crossref antwortet nicht. Bitte versuche es später erneut.')
    const { message } = await result.json()
    return {
      items: (message.items as CrossrefWork[]).map(fromCrossref).filter((p) => p !== null),
      total: message['total-results'],
      size: 0,
      fields: [],
      method: 'crossref',
      // Crossref results do not pass through our list of notices.
      notices: { available: false },
    }
  }
  const p = params(query)
  p.set('limit', String(limit))
  p.set('offset', String(offset))
  const result = await fetch('/api/scholar?' + p, options)
  if (result.status === 400 || result.status === 422)
    throw new QueryError('Bitte prüfe deine Suchbegriffe und Filter.')
  if (!result.ok) throw Error('Der Katalog ist momentan nicht erreichbar.')
  const data: Result = await result.json()
  return { ...data, items: data.items.map(cleanMetadata) }
}
export const paperKey = (p: Paper) => bareDoi(p.doi).toLowerCase() || p.id

function referenceUrl(p: Paper, doi: string) {
  if (doi) return doiUrl(doi)
  try {
    const url = new URL(p.url)
    if (url.protocol !== 'https:' || url.username || url.password) return ''
    if (p.doi && /^(?:dx\.)?doi\.org$/i.test(url.hostname)) {
      return /^W\d+$/.test(p.id) ? 'https://openalex.org/' + p.id : ''
    }
    return url.href.replace(/[{}\\]/g, encodeURIComponent)
  } catch {
    return ''
  }
}

function sentence(text: string) {
  return !text || /[.!?…。！？]["'’”»)]*$/u.test(text) ? text : text + '.'
}

export function citation(p: Paper) {
  const authors = p.authors.map(line).filter(Boolean).join('; ')
  const year = publicationYear(p.year)
  const title = sentence(line(p.title))
  return [
    authors ? (year ? authors : sentence(authors)) : title,
    year && `(${year}).`,
    authors && title,
    sentence(line(p.venue)),
    referenceUrl(p, bareDoi(p.doi)),
  ]
    .filter(Boolean)
    .join(' ')
}

const texSymbols: Record<string, string> = {
  '\\': '\\textbackslash{}',
  '{': '\\textbraceleft{}',
  '}': '\\textbraceright{}',
  '^': '\\textasciicircum{}',
  '~': '\\textasciitilde{}',
  '<': '\\textless{}',
  '>': '\\textgreater{}',
  '|': '\\textbar{}',
}

function tex(text: string) {
  // Literal braces can unbalance the BibTeX parser even when prefixed by \\.
  return text.replace(/[{}\\^~<>|%&#_$]/g, (c) => texSymbols[c] ?? '\\' + c)
}

function authorName(p: Citable, i: number, format: 'bib' | 'ris') {
  const display = line(p.authors[i])
  if (!display) return ''
  const parts = p.authorParts?.[i]
  const family = line(parts?.family)
  const given = line(parts?.given)
  const suffix = line(parts?.suffix)
  const ordered = format === 'bib' ? [family, suffix, given] : [family, given, suffix]
  const name = family && given ? ordered.filter(Boolean).join(', ') : display
  if (format === 'ris') return name
  // BibTeX interprets an unprotected " and " as another author.
  return parts === null || /\band\b/i.test(name) ? '{' + tex(name) + '}' : tex(name)
}

function citeKey(p: Paper, doi: string) {
  const key = doi ? 'doi-' + doi.toLowerCase().replace('/', '-') : 'work-' + line(p.id)
  // Reversible escapes avoid conflating distinct punctuation or Unicode. Reserve
  // the colon for repeated copies of the same work in one export.
  return key.replace(/[^a-zA-Z0-9.-]/gu, (c) => '_' + c.codePointAt(0)!.toString(16) + '_')
}

export function bibliography(papers: Citable[], format: 'bib' | 'ris') {
  const copies = new Map<string, number>()
  const entries = papers.map((p) => {
    const title = line(p.title)
    const venue = line(p.venue)
    const authors = p.authors.map((_, i) => authorName(p, i, format)).filter(Boolean)
    const year = publicationYear(p.year)
    const doi = bareDoi(p.doi)
    const url = referenceUrl(p, doi)
    // Neither index provides a reliable publication type for every record.
    if (format === 'ris') {
      return [
        'TY  - GEN',
        title && 'TI  - ' + title,
        ...authors.map((name) => 'AU  - ' + name),
        year && 'PY  - ' + year,
        venue && 'T2  - ' + venue,
        doi && 'DO  - ' + doi,
        url && 'UR  - ' + url,
        'ER  - ',
      ]
        .filter(Boolean)
        .join('\r\n')
    }
    const base = citeKey(p, doi)
    const count = (copies.get(base) || 0) + 1
    copies.set(base, count)
    const key = count === 1 ? base : base + ':' + count
    const fields = {
      title: title && '{' + tex(title) + '}',
      author: authors.join(' and '),
      year,
      howpublished: tex(venue),
      // URL and DOI fields are verbatim in reference managers.
      doi: doi.replace(/[{}]/g, (c) => texSymbols[c]),
      url,
    }
    const metadata = Object.entries(fields)
      .filter(([, value]) => value)
      .map(([field, value]) => '  ' + field + ' = {' + value + '}')
    return '@misc{' + key + ',\n' + metadata.join(',\n') + '\n}'
  })
  const newline = format === 'ris' ? '\r\n' : '\n'
  return entries.length ? entries.join(newline + newline) + newline : ''
}
export function download(text: string, filename: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
