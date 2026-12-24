import { bareDoi } from './doi'

// Only recognized resolver hosts count as URLs. A DOI path embedded in an
// unrelated URL is not enough to convert an entire question into a lookup.
const identifier =
  /(?:^|[\s(\[<,;:“„"'])((?:(?:https?:\/\/)?(?:dx\.)?doi\.org\/10\.\d{4,9}(?:\/|%2f)|10\.\d{4,9}\/)[^\s"“”„]+|(?:(?:https?:\/\/)?openalex\.org\/W\d{1,20}|W\d{5,20})(?![\p{L}\p{N}_]))/giu

function trimSentenceEnd(text: string, before: string) {
  let value = text.replace(/[.?!,;:'’]$/u, '')
  for (const [open, close] of [
    ['(', ')'],
    ['[', ']'],
    ['<', '>'],
  ]) {
    // Strip only a closing delimiter that was opened outside the name.
    // Unmatched brackets and punctuation can be part of a registered DOI.
    const extra = Math.min(
      before.split(open).length - before.split(close).length,
      value.split(close).length - value.split(open).length,
    )
    for (let n = 0; n < extra && value.endsWith(close); n++) value = value.slice(0, -1)
  }
  return value
}

/** Preserve literal percent escapes in bare DOI names and decode resolver paths only once. */
export function catalogIdentifiers(input: string): string[] {
  const text = input.trim()
  if (/<\/a\b|href=|&quot;/iu.test(text)) return []
  if (/^W\d{1,20}$/i.test(text)) return [text]
  // Standalone bare DOIs may legitimately end with punctuation.
  if (/^10\.\d{4,9}\/\S+$/i.test(text) && bareDoi(text)) return [text]

  const found = new Map<string, string>()
  for (const match of text.matchAll(identifier)) {
    const start = match.index + match[0].length - match[1].length
    const value = match[1] === text ? text : trimSentenceEnd(match[1], text.slice(0, start))
    const work = /^(?:(?:https?:\/\/)?openalex\.org\/)?(W\d+)$/i.exec(value)
    if (work) {
      const key = work[1].toUpperCase()
      found.set(key, key)
      continue
    }
    const resolver = /^(?:https?:\/\/)?(?:dx\.)?doi\.org\//i
    const query = resolver.test(value)
      ? value.replace(resolver, 'https://doi.org/').split(/[?#]/, 1)[0]
      : value
    const key = bareDoi(query).toLowerCase()
    if (key && !found.has(key)) found.set(key, query)
  }
  return [...found.values()]
}

export function quotedPhrases(text: string) {
  return text.match(/"[^"]+"|„[^“]+“|“[^”]+”/gu) ?? []
}

/** Compare ordered tokens for whole-title ranking, without stripping stopwords or accents. */
export function titleWords(text: string) {
  return (
    text
      .normalize('NFC')
      .toLowerCase()
      .match(/[\p{L}\p{N}]+/gu) ?? []
  ).join(' ')
}
