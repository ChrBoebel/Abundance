/** Read publication notices from the catalog, live events, reports and browser storage. */
import { bareDoi, doiUrl } from './doi'
import {
  ORIGINS,
  PUBLICATION_STATUSES,
  type ExcludedWork,
  type NoticeCheck,
  type PublicationNotice,
  type PublicationStatus,
} from './types'

type Row = Record<string, unknown>
const isRow = (value: unknown): value is Row =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

function isoDate(value: unknown): value is string {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const time = Date.parse(value + 'T00:00:00Z')
  return Number.isFinite(time) && new Date(time).toISOString().startsWith(value)
}

/** Accept only the public DOI resolver and encode the DOI again. */
function noticeUrl(value: unknown) {
  const doi = typeof value === 'string' && value.startsWith('https://doi.org/') ? bareDoi(value) : ''
  return doi && doiUrl(doi)
}

/** Return undefined if there is no notice or if its origin cannot be named. */
export function noticeFromUnknown(value: unknown): PublicationNotice | undefined {
  if (!isRow(value) || (value.source !== 'retraction_watch' && value.source !== 'page')) return undefined
  const { source, date, uncertain } = value
  const url = noticeUrl(value.url)
  return {
    // A status of a newer server still deserves a warning.
    status: PUBLICATION_STATUSES.find((status) => status === value.status) ?? 'unclear',
    source,
    ...(isoDate(date) ? { date } : {}),
    ...(url ? { url } : {}),
    // Anything unreadable here must not turn a possible match into a certain one.
    ...(uncertain === undefined || uncertain === null || uncertain === false ? {} : { uncertain: true }),
  }
}

/** Only this case may exclude a work. All other notices are warnings. */
export const isRetracted = (notice?: PublicationNotice) =>
  notice?.status === 'retracted' && !notice.uncertain

/**
 * Read the state of the check. Pass `complete: false` if a notice next to it was
 * unreadable, because a list with silent gaps must not count as a finished check.
 */
export function noticeCheckFromUnknown(value: unknown, complete = true): NoticeCheck | undefined {
  if (value === undefined || value === null) return complete ? undefined : { available: false }
  const row = isRow(value) ? value : {}
  return {
    available: complete && row.available === true,
    ...(isoDate(row.as_of) ? { as_of: row.as_of } : {}),
  }
}

/** Tell a missing notice from one that was sent but cannot be read. */
export const isNoticeReadable = (value: unknown) =>
  value === undefined || value === null || noticeFromUnknown(value) !== undefined

/**
 * Copy named fields of certainly retracted works. A row that is unreadable or has any
 * other notice is left out, since a list of exclusions would call it retracted.
 * `complete` is false then.
 */
export function excludedFromUnknown(value: unknown): { works: ExcludedWork[]; complete: boolean } {
  if (value === undefined || value === null) return { works: [], complete: true }
  if (!Array.isArray(value)) return { works: [], complete: false }
  const works = value.flatMap((row): ExcludedWork[] => {
    const notice = isRow(row) ? noticeFromUnknown(row.notice) : undefined
    if (!isRow(row) || !notice || !isRetracted(notice) || typeof row.title !== 'string') return []
    const title = row.title.replace(/[\p{Cc}\s]+/gu, ' ').trim()
    if (!title) return []
    const url = publicUrl(row.url)
    const origins = Array.isArray(row.origins) ? row.origins : []
    return [
      {
        title,
        ...(url ? { url } : {}),
        origins: ORIGINS.filter((origin) => origins.includes(origin)),
        notice,
        ...(typeof row.evidence_id === 'string' && row.evidence_id ? { evidence_id: row.evidence_id } : {}),
      },
    ]
  })
  return { works, complete: works.length === value.length }
}

const PAPER_GROUPS = ['items', 'references', 'related', 'citedBy']

/** Clean every work of a catalog response and mark the check if a notice was unreadable. */
export function cleanCatalogNotices(payload: Row) {
  const works = [...PAPER_GROUPS.flatMap((key) => payload[key] ?? []), payload.paper].filter(isRow)
  let complete = true
  for (const work of works) {
    complete &&= isNoticeReadable(work.notice)
    const notice = noticeFromUnknown(work.notice)
    if (notice) work.notice = notice
    else delete work.notice
  }
  const check = noticeCheckFromUnknown(payload.notices, complete)
  if (check) payload.notices = check
  else delete payload.notices
}

// The same rule as `public_url` in backend/evals/record_run.py.
const SECRET_PARAMETER =
  /key|token|auth|secret|passw|signature|credential|session|jwt|^(?:sig|sid|code|x-amz-.*|x-goog-.*)$/i

/** Remove the fragment, and the whole query if it may carry access data. */
function publicUrl(value: unknown) {
  if (typeof value !== 'string') return ''
  try {
    const url = new URL(value)
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return ''
    url.hash = ''
    if ([...url.searchParams.keys()].some((name) => SECRET_PARAMETER.test(name))) url.search = ''
    return url.href
  } catch {
    return ''
  }
}

const statusNames: Record<PublicationStatus, string> = {
  retracted: 'Zurückgezogen',
  expression_of_concern: 'Bedenken der Redaktion',
  corrected: 'Korrigiert',
  reinstated: 'Rücknahme aufgehoben',
  unclear: 'Publikationsstatus unklar',
}

export function noticeText({ status, uncertain }: PublicationNotice) {
  if (!uncertain) return statusNames[status]
  const name = status === 'retracted' ? 'Möglicherweise zurückgezogen' : statusNames[status]
  return name + ', Zuordnung unsicher'
}

export const noticeSource = ({ source }: PublicationNotice) =>
  source === 'page' ? 'laut Seite der Publikation' : 'laut Retraction Watch'

export const noticeDate = (date: string) =>
  new Date(date).toLocaleDateString('de-DE', { dateStyle: 'long', timeZone: 'UTC' })

export const excludedText = (count: number) =>
  count === 1 ? '1 zurückgezogenes Werk ausgeschlossen' : count + ' zurückgezogene Werke ausgeschlossen'

/** One line for exports. The link is already encoded. */
export const noticeLine = (notice: PublicationNotice) =>
  [noticeText(notice) + ' ' + noticeSource(notice), notice.date && noticeDate(notice.date), notice.url && '<' + notice.url + '>']
    .filter(Boolean)
    .join(' · ')

/** Older data has no check at all. Then nothing is said about it. */
export function noticeCheckText(check?: NoticeCheck) {
  if (!check) return ''
  if (!check.available) return 'Hinweise auf zurückgezogene Arbeiten konnten nicht vollständig geprüft werden.'
  return 'Publikationshinweise nach Retraction Watch' + (check.as_of ? ', Stand ' + noticeDate(check.as_of) : '')
}
