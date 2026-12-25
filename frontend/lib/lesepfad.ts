/** A provider-free, bounded reading list. The only network boundary is our catalog. */
import { catalogIdentifiers, quotedPhrases, titleWords } from './catalog-query'
import { isRetracted, noticeCheckText, noticeLine } from './notices'
import { cleanMetadata, withdrawn } from './publication'
import {
  citation,
  initial,
  number,
  paperKey,
  search,
  type CatalogStats,
  type Citations,
  type Paper,
  type Result,
} from './scholar'
import { isSavedPaper } from './scholar-library'
import type { NoticeCheck } from './types'
import type { ReadingQuery, ReadingResult, ReadingStage, ReadingTrail } from './lesepfad-types'

export const exampleQuestions = [
  'Welche Grundlagen hat Deep Learning?',
  'Wie funktionieren große Sprachmodelle?',
  'Wie lassen sich Wettervorhersagen mit neuronalen Netzen verbessern?',
]

// These are explicit topic aliases, not generated translations. The original
// question stays intact for multilingual retrieval. Every executed query is
// reported, including those that returned no candidates.
// Each pattern also recognizes the English subject in a retrieved title.
// A query can combine several topics. Matching only one of them must not
// drown out a paper that mentions their intersection.
const topics: [RegExp, string][] = [
  [/\b(?:deep learning|tief(?:es|en|e) lernen)\b/iu, 'deep learning'],
  [/\b(?:maschinelle[snm]? lernen|machine learning)\b/iu, 'machine learning'],
  [/\b(?:sprachmodell\w*|language models?|llms?)\b/iu, 'language model'],
  [/\b(?:neuronale[nms]? netz\w*|neural networks?)\b/iu, 'neural network'],
  [/\b(?:künstliche[nmr]? intelligenz|ki|artificial intelligence|ai)\b/iu, 'artificial intelligence'],
  [
    /\b(?:wettervorhersage\w*|wetterprognose\w*|weather forecast\w*|weather prediction)\b/iu,
    'weather forecasting',
  ],
  [/\b(?:klimawandel|klimaveränderung\w*|climate change)\b/iu, 'climate change'],
  [/\b(?:biodiversität|artenvielfalt|biodiversity)\b/iu, 'biodiversity'],
  [/\b(?:energieverbrauch|stromverbrauch|energy consumption)\b/iu, 'energy consumption'],
  [/\b(?:photovoltaik|solarenergie|solarzellen?|photovoltaics?|solar)\b/iu, 'solar'],
  [/\b(?:erneuerbare[nr]? energien?|renewable energy)\b/iu, 'renewable energy'],
  [/\b(?:batterie\w*|akkus?|battery)\b/iu, 'battery'],
  [/\b(?:urbanisierung|stadtentwicklung|urbani[sz]ation)\b/iu, 'urbanization'],
  [/\b(?:psychische[nr]? gesundheit|mentale[nr]? gesundheit|mental health)\b/iu, 'mental health'],
  [/\b(?:gedächtnis|erinnerungsvermögen|memory)\b/iu, 'memory'],
  [/\b(?:schlaf|schlafqualität|sleep)\b/iu, 'sleep'],
  [/\b(?:gehirn|hirn|brain)\b/iu, 'brain'],
  [/\b(?:neuroplastizität|neuroplasticity)\b/iu, 'neuroplasticity'],
  [/\b(?:hochschule\w*|hochschulbildung|higher education)\b/iu, 'higher education'],
  [/\b(?:lernerfolg|lernergebnisse?|learning outcomes?)\b/iu, 'learning outcomes'],
  [/\b(?:bildung|unterricht|schule\w*|education)\b/iu, 'education'],
  [/\b(?:produktivität|produktivitätsgewinn|productivity)\b/iu, 'productivity'],
  [/\b(?:arbeitsmarkt|beschäftigung|labou?r markets?|employment)\b/iu, 'labor market'],
  [/\b(?:homeoffice|heimarbeit|remote work\w*|work(?:ing)? from home|telework\w*)\b/iu, 'remote work'],
  [/\b(?:inflation|inflationsrate)\b/iu, 'inflation'],
  [/\b(?:soziale[nr]? medien|soziale[nr]? netzwerke?|social media)\b/iu, 'social media'],
  [/\b(?:datenschutz|privatsphäre|privacy)\b/iu, 'privacy'],
  [/\b(?:quantencomputer|quantencomputing|quantum computing)\b/iu, 'quantum computing'],
]
const functionWords =
  'a an and are as at by did do does for from how in is it of on or that the their there these this to was were what which why with '
const english = new Set(
  (
    functionWords +
    'can you into have has had be been between who when where influence influences affect affects effects ' +
    'affecting important value play role relate impact use using understand'
  ).split(' '),
)
const common = new Set(
  (
    functionWords +
    'als am an auf aus bei bis das dem den der des die diese dieser durch ein eine einer einen eines es für ' +
    'gibt haben hat im in ist mit oder sich sind so über um und von war waren was welche welcher welchen welches ' +
    'wie wo wozu warum wurde wurden zu zum zur zeigt zeigen sagt sagen beschreibt geht wichtigsten ' +
    'mich studien forschung literatur evidenz gibt es helfen effekt auswirkung auswirkungen kann können ' +
    'lassen lässt werden wird beeinflusst beeinflussen funktionieren funktioniert grundlagen ansätze'
  ).split(' '),
)

type Planned = { method: 'semantic' | 'hybrid' | 'lexical'; query: string; translate?: 'de-en' }
// Use a deliberately conservative hint, not an external language service.
// IDs, quoted titles and questions without a German signal are left alone.
const german =
  /[äöüß]|\b(?:wie|warum|wer|wann|wo|welche[rnsm]?|wieso|wodurch|inwiefern|sind|ist|kann|gibt|der|das|und|von|bei|sich|auf|durch|zwischen|werden|zur|zum|den|mit|eine[nrsm]?|aus|haben|hat|hilft|helfen|beeinflusst|beeinflussen|verbessert|verbessern|bedeutet|wissen|wirkt|wirken|lassen|mehr|ohne|nach|beim)\b/iu
function terms(query: string) {
  return (
    query
      .toLocaleLowerCase('de-DE')
      .normalize('NFC')
      .match(/[\p{L}\p{N}]+/gu) ?? []
  )
}

// Keep names such as CO2 and ChatGPT when replacing a topic with an alias.
// Avoid treating German capitalization alone as a technical term.
function namedTerms(question: string) {
  return (question.match(/[\p{L}\p{N}]+/gu) ?? [])
    .filter((term) => /[\p{L}\p{N}]\p{Lu}|\p{L}\p{N}|\p{N}\p{L}/u.test(term))
    .filter((term) => !topics.some(([pattern]) => pattern.test(term)))
    .map((term) => term.toLowerCase())
}

function keywordsForHybrid(question: string, words: string[]) {
  return [...new Set([...namedTerms(question), ...words])].slice(0, 16).join(' ')
}

export function planReading(
  question: string,
  stats: Pick<CatalogStats, 'preview' | 'semanticAvailable' | 'translationAvailable'>,
): Planned[] {
  const q = question.trim().normalize('NFC')
  if (q.length < 3 || q.length > 256 || !terms(q).length)
    throw Error('Bitte gib eine Frage mit 3 bis 256 Zeichen ein.')
  const keys = catalogIdentifiers(q)
  if (keys.length > 3) throw Error('Bitte suche nach höchstens drei Publikationskennungen auf einmal.')
  if (keys.length) return keys.map((query) => ({ method: 'lexical', query }))
  const phrases = [...new Set(quotedPhrases(q))]
  if (phrases.length > 3) throw Error('Bitte verwende höchstens drei wörtliche Suchanfragen.')
  if (phrases.some((phrase) => terms(phrase).length > 16))
    throw Error('Bitte beschränke die genaue Wortfolge auf 16 Wörter.')
  const plan: Planned[] = phrases.map((query) => ({ method: 'lexical', query }))
  if (phrases[0] === q) return plan
  const keywords = [...new Set(terms(q).filter((t) => t.length > 1 && !common.has(t)))].slice(0, 16)
  if (!keywords.length) {
    if (plan.length) return plan
    throw Error('Bitte ergänze ein Stichwort oder den Titel einer Arbeit.')
  }
  const aliases = topics
    .filter(([pattern]) => pattern.test(q))
    .slice(0, 3)
    .map(([, value]) => value)
  function add(method: Planned['method'], query: string) {
    if (
      !query ||
      query.length > 256 ||
      plan.some((row) => row.query === query && (stats.preview || row.method === method))
    )
      return
    plan.push({ method, query })
  }
  if (stats.semanticAvailable) {
    add('semantic', q)
    if (stats.translationAvailable && german.test(q))
      plan.push({ method: 'semantic', query: q, translate: 'de-en' })
  }
  const query = aliases.length ? keywordsForHybrid(q, aliases.flatMap(terms)) : keywords.join(' ')
  add('hybrid', query)
  if (stats.preview && aliases.length > 1) {
    // All terms are mandatory in the bundled selection. Offer broader
    // starting points if an intersection is absent from that small set.
    for (const aspect of aliases) add('lexical', aspect)
  } else {
    add('lexical', aliases.length > 1 ? query : keywords.join(' '))
  }
  return plan.slice(0, 3)
}

// A preprint and its published article. Both keep their own DOI and data.
// The rule only decides whether they take one or two places, so when in doubt they are different works.
const articles = ['a', 'an', 'the']
const prepositions = ['of', 'on', 'in', 'for', 'to']
// arXiv, bioRxiv and medRxiv, Research Square, SSRN, OSF, ChemRxiv and Preprints.org
const preprintDoi =
  /^10\.(?:48550\/arxiv\.|(?:1101|64898)\/\d|21203\/rs\.|2139\/ssrn\.|312(?:19|34|35)\/osf\.|26434\/chemrxiv|20944\/preprints)/iu
const genre = /^(?:reviews?|surveys?|overviews?|introductions?|tutorials?|guides?|perspectives?|stud(?:y|ies))$/

/** Keep signs, percentages and questions. A capital A inside a title can be a name, as in vitamin A. */
function exactWords(title: string) {
  const text = title.normalize('NFC')
  return [...text.matchAll(/[\p{L}\p{M}\p{N}]+|[\p{S}?%‰-]/gu)].map(({ 0: word, index }) =>
    word === 'A' && /[\p{L}\p{N}]\s+$/u.test(text.slice(0, index)) ? word : word.toLowerCase(),
  )
}

function sameTitle(first: string, second: string) {
  // "If A, then B" and "If A, B" say the same. Anywhere else "then" can mean a time or an order.
  const withoutThen = (title: string) =>
    exactWords(title.replace(/^(\s*if\s[^,:;.?!]+,)\s+then\s/iu, '$1 ')).join(' ')
  const [short, long] = [first, second].map(exactWords).sort((a, b) => a.length - b.length)
  const content = short.filter((word) => word.length > 2 && !common.has(word) && !english.has(word))
  if (new Set(content).size < 4) return false
  const at = long.findIndex((word, i) => word !== short[i])
  if (at < 0) return true
  const rest = long.slice(at + 1).join(' ')
  if (long.length === short.length) {
    // "Effects of" and "effects on" are opposites. After "a survey" both mean the same.
    const words = genre.test(long[at - 1] ?? '') ? [articles, prepositions] : [articles]
    return rest === short.slice(at + 1).join(' ') && words.some((set) => set.includes(long[at]) && set.includes(short[at]))
  }
  if (rest !== short.slice(at).join(' ')) return false
  if (long[at] === 'then') return [first, second].every((title) => withoutThen(title) === short.join(' '))
  return [...articles, 'and'].includes(long[at])
}

/** Only a missing middle initial may differ. */
function sameAuthor(first: string, second: string) {
  const [short, long] = [first, second].map(terms).sort((a, b) => a.length - b.length)
  if (short.length < 2 || short[0] !== long[0] || short.at(-1) !== long.at(-1)) return false
  const middle = long.slice(1, -1)
  return short.length === 2 ? middle.every((name) => name.length === 1) : short.join(' ') === long.join(' ')
}

function sameWork(a: Paper, b: Paper) {
  return (
    // A notice belongs to one record. Hiding that record would hide the warning.
    !a.notice &&
    !b.notice &&
    // Two journal articles with their own DOIs always count as two works.
    Boolean(a.doi && b.doi) &&
    !a.doiWarning &&
    !b.doiWarning &&
    preprintDoi.test(a.doi) !== preprintDoi.test(b.doi) &&
    a.year > 0 &&
    a.year === b.year &&
    a.authors.length > 1 &&
    a.authors.length === b.authors.length &&
    a.authors.every((name, i) => sameAuthor(name, b.authors[i])) &&
    sameTitle(a.title, b.title)
  )
}

/** Fill the places in ranking order. A second version waits until no other work is left. */
function pickVaried(papers: Paper[], question: string) {
  if (
    papers.length <= 6 ||
    catalogIdentifiers(question).length ||
    quotedPhrases(question).length ||
    /\b(?:arxiv|preprint|fassung|version)/iu.test(question)
  )
    return papers.slice(0, 6)
  // The pair must be clear: a preprint that fits two articles hides neither of them.
  const asked = ' ' + titleWords(question) + ' '
  const eligible = papers.filter(({ title }) => !asked.includes(' ' + titleWords(title) + ' '))
  const matches = new Map(eligible.map((p) => [p, eligible.filter((other) => sameWork(other, p))]))
  const works: Paper[] = []
  const versions: Paper[] = []
  for (const paper of papers) {
    const pair = matches.get(paper)
    if (pair?.length === 1 && matches.get(pair[0])?.length === 1 && works.includes(pair[0])) versions.push(paper)
    else works.push(paper)
  }
  const chosen = new Set([...works, ...versions].slice(0, 6))
  return papers.filter((paper) => chosen.has(paper))
}

type HitList = { step: ReadingQuery; items: Paper[]; notices?: NoticeCheck }
export function selectPapers(groups: HitList[], question = '') {
  // A rank is meaningful only within one method. Fuse reciprocal ranks,
  // giving the translated query priority when a German translation pass
  // completed. Never compare the models' raw similarity scores.
  const combined = new Map<string, { paper: Paper; score: number }>()
  // Another copy of a retracted work may lack the notice.
  const retracted = new Set(
    groups.flatMap(({ items }) => items.filter((item) => isSavedPaper(item) && isRetracted(item.notice)).map(paperKey)),
  )
  const translated = groups.find(({ step, items }) => step.translated && items.length)?.step.query
  for (const { step, items } of groups) {
    if (step.method === 'semantic' && !step.translated && translated === step.query) continue
    const weight = step.method === 'semantic' && (!translated || step.translated) ? 2 : 1
    const seen = new Set<string>()
    for (const [rank, item] of items.entries()) {
      if (!isSavedPaper(item) || !/^W\d+$/.test(item.id) || withdrawn(item)) continue
      const key = paperKey(item)
      if (seen.has(key) || retracted.has(key)) continue
      seen.add(key)
      const row = combined.get(key) ?? { paper: cleanMetadata(item), score: 0 }
      row.score += weight / (10 + rank + 1)
      combined.set(key, row)
    }
  }
  const rows = [...combined.values()]
  const aspects = topics.filter(([pattern]) => pattern.test(question)).slice(0, 3)
  for (const row of rows) {
    if (aspects.length > 1 && aspects.every(([pattern]) => pattern.test(row.paper.title))) {
      row.score *= 2
    }
  }
  const quoted = new Set(quotedPhrases(question).map(titleWords).filter(Boolean))
  const complete = (paper: Paper) => Number(quoted.size > 0 && quoted.has(titleWords(paper.title)))
  rows.sort((a, b) => complete(b.paper) - complete(a.paper) || b.score - a.score)
  return { candidates: rows.length, papers: pickVaried(rows.map((row) => row.paper), question) }
}

export function traceLinks(papers: Paper[], details: Citations[]): ReadingTrail[] {
  const selected = new Map(papers.map((p) => [p.id, p]))
  const edges = new Map<string, ReadingTrail>()
  function add(from: Paper, to: Paper) {
    if (
      !isSavedPaper(from) ||
      !isSavedPaper(to) ||
      !/^W\d+$/.test(from.id) ||
      !/^W\d+$/.test(to.id) ||
      from.id === to.id ||
      paperKey(from) === paperKey(to) ||
      withdrawn(from) ||
      withdrawn(to)
    )
      return
    const key = from.id + ':' + to.id
    if (!edges.has(key)) edges.set(key, { from: cleanMetadata(from), to: cleanMetadata(to) })
  }
  function connectSelected(source: Paper, references?: string[]) {
    if (!Array.isArray(references)) return
    for (const id of references) {
      const target = selected.get(id)
      if (target) add(source, target)
    }
  }
  for (const paper of papers) connectSelected(paper, paper.links)
  for (const detail of details) {
    const seed = selected.get(detail.paper.id)
    if (!seed) continue
    // Both neighbor lists stop at 40. The detail's original reference
    // IDs can still confirm a direct link between selected publications.
    connectSelected(seed, detail.paper.references)
    for (const ref of detail.references) add(seed, ref)
    for (const work of detail.citedBy) add(work, seed)
  }
  // Prefer paths within the reading list. For additional neighbors give
  // each seed a turn, then prefer shared title terms and field. Neither
  // signal can introduce an edge that wasn't in the supplied graph.
  const rows = [...edges.values()]
  const mutual = rows.filter((link) => selected.has(link.from.id) && selected.has(link.to.id))
  const paths = mutual.slice(0, 4)
  for (const direction of ['from', 'to'] as const) {
    for (const paper of papers) {
      if (paths.length === 4) return paths
      const options = rows.filter((edge) => edge[direction].id === paper.id && !paths.includes(edge))
      const title = new Set(terms(paper.title).filter((t) => t.length > 2 && !common.has(t)))
      function affinity(edge: ReadingTrail) {
        const neighbor = direction === 'from' ? edge.to : edge.from
        const shared = new Set(terms(neighbor.title).filter((t) => title.has(t)))
        return shared.size + (paper.field && neighbor.field === paper.field ? 0.5 : 0)
      }
      let best: ReadingTrail | undefined
      let score = -1
      for (const edge of options) {
        const value = affinity(edge)
        if (value > score) {
          score = value
          best = edge
        }
      }
      if (best) paths.push(best)
    }
  }
  return paths
}

async function get<T>(key: string, signal: AbortSignal): Promise<T> {
  const response = await fetch('/api/scholar?' + key, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]),
  })
  if (!response.ok) throw Error('Der Katalog ist momentan nicht erreichbar.')
  return (await response.json()) as T
}

export type ReadingSources = {
  stats: (signal: AbortSignal) => Promise<CatalogStats>
  retrieve: (step: Planned, signal: AbortSignal) => Promise<Result>
  detail: (paper: Paper, signal: AbortSignal) => Promise<Citations>
}
const catalog: ReadingSources = {
  stats: (signal) => get('stats=1', signal),
  retrieve: (step, signal) =>
    step.translate
      ? get(
          new URLSearchParams({ q: step.query, method: step.method, translate: step.translate }).toString(),
          signal,
        )
      : search({ ...initial, q: step.query, method: step.method }, 0, signal),
  detail: (paper, signal) => get('id=' + encodeURIComponent(paper.id) + '&related=0', signal),
}

async function collect<T, V>(
  items: T[],
  operation: (item: T, previous: readonly V[]) => Promise<V>,
  signal: AbortSignal,
) {
  const done: V[] = []
  for (let i = 0; i < items.length; i += 2) {
    signal.throwIfAborted()
    const pair = await Promise.allSettled(items.slice(i, i + 2).map((item) => operation(item, done)))
    signal.throwIfAborted()
    for (const attempt of pair) if (attempt.status === 'fulfilled') done.push(attempt.value)
  }
  return done
}

export async function researchCatalog(
  question: string,
  signal: AbortSignal,
  onStage: (stage: ReadingStage) => void,
  provider: ReadingSources = catalog,
): Promise<ReadingResult> {
  const start = performance.now()
  signal.throwIfAborted()
  onStage('plan')
  const stats = await provider.stats(signal)
  signal.throwIfAborted()
  const plan = planReading(question, stats)
  const preview = Boolean(stats.preview)
  const limitations = [
    'Die Auswahl beruht auf Metadaten. Prüfe Studiendesign und Ergebnisse in den Originalarbeiten.',
  ]
  onStage('retrieve')
  const groups = await collect<Planned, HitList>(
    plan,
    async (planned, previous) => {
      // When both semantic passes finish, reuse the translator's actual
      // vocabulary in the last slot. A failed translation leaves the
      // original plan intact and never incurs a fourth catalog request.
      const translation = previous.find(({ step }) => step.translated)?.step.query
      let step = planned
      if (translation && planned.method === 'hybrid') {
        const words = terms(translation).filter((t) => t.length > 1 && !english.has(t))
        const query = keywordsForHybrid(question, words)
        if (words.length && query.length <= 256) step = { ...planned, query }
      }
      const data = await provider.retrieve(step, signal)
      if (data.size !== stats.size || (preview ? data.method !== 'sample' : data.method !== step.method))
        throw Error('Der Katalog hat sich geändert.')
      const translated = data.translatedQuery
      if (step.translate && (!translated?.trim() || translated.length > 256))
        throw Error('Fehlende Übersetzung.')
      return {
        step: {
          query: (step.translate && translated) || step.query,
          method: preview ? 'sample' : step.method,
          found: data.total,
          ...(step.translate ? { translated: true } : {}),
        },
        items: data.items.slice(0, 12),
        notices: data.notices,
      }
    },
    signal,
  )
  if (!groups.length)
    throw Error('Die Suche war nicht verfügbar. Bitte versuche es erneut oder verkürze deine Frage.')
  if (groups.length < plan.length)
    limitations.push('Ein Teil der geplanten Suchläufe ist ausgefallen. Die Auswahl ist unvollständig.')
  if (groups.some((g) => g.step.translated))
    limitations.push(
      'Die englische Suchfrage wurde lokal übersetzt. Fachbegriffe können dabei ihre Bedeutung verändern.',
    )
  if (preview) limitations.push('Diese Vorschau umfasst nur eine kleine Auswahl aus OpenAlex.')
  const { candidates, papers } = selectPapers(groups, question)
  if (!papers.length)
    throw Error(
      'Keine passenden Publikationen im verfügbaren Katalog. Versuche ein englisches Fachwort oder eine DOI.',
    )
  onStage('cite')
  const seeds = papers.slice(0, 3)
  const details = await collect(
    seeds,
    async (p) => {
      const detail = await provider.detail(p, signal)
      if (
        detail.paper.id !== p.id ||
        Boolean(detail.preview) !== preview ||
        !Array.isArray(detail.references) ||
        !Array.isArray(detail.citedBy)
      )
        throw Error('Abweichender Datensatz.')
      return detail
    },
    signal,
  )
  onStage('review')
  signal.throwIfAborted()
  const links = traceLinks(papers, details)
  // An older server sends no check. Then there is nothing to report about it.
  const checks = [...groups, ...details].flatMap((part) => part.notices ?? [])
  const [as_of] = checks.flatMap((check) => check.as_of ?? []).sort()
  const notices = checks.length
    ? { available: checks.every((check) => check.available), ...(as_of ? { as_of } : {}) }
    : undefined
  if (notices && !notices.available) limitations.push(noticeCheckText(notices))
  if (details.length < seeds.length)
    limitations.push('Das Zitationsnetz konnte nur teilweise geladen werden.')
  if (links.some(({ from, to }) => from.year > 0 && to.year > from.year))
    limitations.push(
      'Mindestens eine zitierte Arbeit hat im Katalog ein späteres Erscheinungsjahr als die zitierende Arbeit. Prüfe die Ausgaben und Datumsangaben im Original.',
    )
  limitations.push(
    links.length
      ? 'Eine Zitation belegt einen Verweis. Sie lässt offen, ob die Autoren eine Aussage stützen oder ihr widersprechen.'
      : 'Für die geprüften Titel konnten keine lokalen Zitationspfade angezeigt werden. Das Netz enthält nur einen Teil aller Verweise.',
  )
  const years = papers.map((p) => p.year).filter(Boolean)
  const open = papers.filter((p) => p.openAccess).length
  const fields = new Set(papers.map((p) => p.field).filter(Boolean)).size
  const unique = [...new Set(years)].sort((a, b) => a - b)
  const span = !unique.length
    ? ''
    : unique.length === 1
      ? ' · ' + unique[0]
      : ' · ' + unique[0] + '–' + unique[unique.length - 1]
  const summary = [
    papers.length === 1 ? 'Eine Publikation' : papers.length + ' Publikationen',
    fields ? ' aus ' + fields + (fields === 1 ? ' Fachgebiet' : ' Fachgebieten') : '',
    span,
    '. ',
    open ? open + ' mit Open-Access-Kennzeichnung.' : 'Keine ist im Katalog als frei zugänglich markiert.',
  ].join('')
  return {
    question,
    preview,
    size: stats.size,
    candidates,
    papers,
    links,
    summary,
    searches: groups.map((g) => g.step),
    limitations,
    ...(notices ? { notices } : {}),
    elapsedMs: Math.round(performance.now() - start),
  }
}

function plain(text: string) {
  return text.replace(/[\s\p{Cc}]+/gu, ' ').replace(/([\\\[\]<>_*#~|`])/g, '\\$1')
}
export function readingPapers(result: ReadingResult) {
  const works = [...result.papers, ...result.links.flatMap(({ from, to }) => [from, to])]
  return [...new Map(works.map((work) => [paperKey(work), work])).values()]
}
export function readingMarkdown(result: ReadingResult) {
  const papers = readingPapers(result)
  const position = (paper: Paper) => 1 + papers.findIndex((p) => paperKey(p) === paperKey(paper))
  return [
    '# ' + plain(result.question),
    '',
    'Abundance Lesepfad · OpenAlex · ' +
      number(result.size) +
      ' Publikationen' +
      (result.preview ? ' · Vorschau' : ''),
    '',
    result.summary,
    '',
    '## Suchprotokoll',
    '',
    ...result.searches.map(
      (s) =>
        '- ' +
        s.method +
        (s.translated ? ' (lokal übersetzt)' : '') +
        ' · ' +
        plain(s.query) +
        ' · ' +
        number(s.found) +
        ' Treffer',
    ),
    '',
    '## Leseauswahl',
    '',
    ...papers.map(
      (p, i) => i + 1 + '. ' + plain(citation(p)) + (p.notice ? ' · ' + noticeLine(p.notice) : ''),
    ),
    ...(result.links.length
      ? [
          '',
          '## Zitationspfade',
          '',
          ...result.links.map(
            (link) => '- [' + position(link.from) + '] zitiert [' + position(link.to) + ']',
          ),
        ]
      : []),
    '',
    '## Grenzen',
    '',
    ...result.limitations.map((limit) => '- ' + plain(limit)),
    '',
  ].join('\n')
}
