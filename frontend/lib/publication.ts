import { bareDoi } from './doi'
import { isRetracted, noticeFromUnknown } from './notices'
import type { Paper } from './scholar'

function clean(value: string) {
  return value
    .normalize('NFC')
    .replace(/[\p{Cc}\s]+/gu, ' ')
    .trim()
}

// Keep the archive intact. A damaged DOI is omitted from display and exports,
// with the OpenAlex work ID retained as a traceable fallback.
export function cleanMetadata({ notice: saved, ...paper }: Paper): Paper {
  const notice = noticeFromUnknown(saved)
  const venue = clean(paper.venue)
  const parts = venue.split(' - ')
  const damaged = paper.doi && !bareDoi(paper.doi) && /^W\d+$/.test(paper.id)
  return {
    ...paper,
    ...(notice ? { notice } : {}),
    ...(damaged ? { doi: '', doiWarning: true as const, url: 'https://openalex.org/' + paper.id } : {}),
    title: clean(paper.title),
    authors: paper.authors.map(clean),
    keywords: paper.keywords.map(clean),
    venue: parts.length === 2 && parts[0] === parts[1] ? parts[0] : venue,
  }
}

export function publicationQuestion({ title, year, doi }: Pick<Paper, 'title' | 'year' | 'doi'>) {
  // Keep the untrusted title on one quoted line. Remove direction controls
  // and lone surrogates, including one left by a cut through a Unicode pair.
  const name = clean(title.slice(0, 512).replace(/[\p{Cf}\p{Cs}]/gu, ''))
  if (!name) return ''
  const reference = [
    JSON.stringify(name + (title.length > 512 ? '…' : '')),
    Number.isInteger(year) && year > 0 && year <= 9999 && `(${year})`,
    doi.length <= 256 && bareDoi(doi) && /^10\.\d{4,9}\/[^\s\\\p{C}"<>]+$/u.test(doi) && `· DOI ${doi}`,
  ]
    .filter(Boolean)
    .join(' ')
  return (
    `Publikation ${reference}\n\n` +
    'Welche Methoden verwendet die Arbeit, was wurde gemessen und mit welchen Ergebnissen? ' +
    'Wo liegen die Grenzen der Aussagekraft? Welche unabhängigen Studien stützen oder widerlegen die Befunde? ' +
    'Nenne die Quellen und kennzeichne fehlende Belege.'
  )
}

/** Works to leave out of reading lists and recommendations. Search still finds them. */
export const withdrawn = (paper: Paper) => isRetracted(paper.notice) || withdrawnTitle(paper.title)

function withdrawnTitle(value: string) {
  const title = clean(value)
  return (
    /^(?:withdrawn|retracted|notice of retraction)(?:\s*[:\-–—]|$)/iu.test(title) ||
    /^\[(?:retracted|withdrawn)\]/iu.test(title) ||
    /^article retracted(?:\s*:| due to\b|$)/iu.test(title) ||
    /^(?:[a-z0-9]+-\d+ )?abstract withdrawn$/iu.test(title)
  )
}

export function publicationWarning(paper: Paper) {
  // A notice is shown on its own and says more than the title.
  if (!paper.notice && withdrawnTitle(paper.title))
    return 'Hinweis auf Rücknahme im Titel. Bitte prüfe den Publikationsstatus im Original.'
  if (paper.doiWarning || (paper.doi && !bareDoi(paper.doi))) {
    return 'Die DOI in den Metadaten ist beschädigt. Bitte prüfe die Publikation bei OpenAlex.'
  }
  if ([paper.title, paper.venue, ...paper.authors].some((value) => value.includes('\uFFFD'))) {
    return 'Unvollständige Zeichen in den Metadaten. Bitte vor dem Zitieren im Original prüfen.'
  }
  return ''
}
