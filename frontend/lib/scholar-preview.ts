import { type Paper } from './scholar'

const words = (value: string) =>
  value
    .toLowerCase()
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .match(/[\p{L}\p{N}]+/gu) ?? []

// The preview has no SQLite stemmer. It can still honor token order and
// boundaries within individual fields, including languages with diacritics.
export function previewMatcher(input: string) {
  const q = input.trim().toLowerCase()
  if (/^(?:"[\s\S]*"|„[\s\S]*“|“[\s\S]*”)$/u.test(q)) {
    const phrase = words(q)
    if (!phrase.length || phrase.length > 16) return () => false
    const needle = ' ' + phrase.join(' ') + ' '
    return (work: Paper) =>
      [work.title, work.authors.join(' '), work.keywords.join(' '), work.venue, work.field].some((value) =>
        (' ' + words(value).join(' ') + ' ').includes(needle),
      )
  }
  let key = q.replace(/^https?:\/\/(?:dx\.)?(?:doi|openalex)\.org\//, '').replace(/^doi:\s*/, '')
  if (/^https?:\/\/(?:dx\.)?doi\.org\//i.test(q)) {
    try {
      key = decodeURIComponent(key).toLowerCase()
    } catch {
      return () => false
    }
  }
  if (/^w\d+$/.test(key)) return (w: Paper) => w.id.toLowerCase() === key
  if (/^10\.\d{4,9}\/\S+$/.test(key)) return (w: Paper) => w.doi.toLowerCase() === key
  const terms = q.split(/\s+/).filter(Boolean)
  return (work: Paper) => {
    const metadata = [
      work.title,
      ...work.authors,
      ...work.keywords,
      work.doi,
      work.venue,
      work.field,
      work.id,
    ]
      .join(' ')
      .toLowerCase()
    return terms.every((term) => metadata.includes(term))
  }
}
