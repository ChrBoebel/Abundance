// All passages retain their original page numbers and offsets in the extracted text.
export type Passage = { page: number; text: string; start: number }
export type Answer = { question: string; hits: Passage[]; terms: string[] }

const ignored = new Set(
  (
    'an and are as at by did do does for from how in is it of on or that the their there these this to was were what which why with ' +
    'aber als am an auch auf aus bei bis das dem den der des die diese dieser dieses durch ein eine einer einen es fur ' +
    'gibt haben hat im in ist mit oder sich sind so uber um und von war waren was welche welcher welchen welches ' +
    'wie wo wozu warum wurde wurden zu zum zur zeigt zeigen sagt sagen beschreibt geht wichtigsten ' +
    'paper studie dokument pdf autoren study authors document'
  ).split(' '),
)

// Section headings are common targets for questions in a different language.
const groups = [
  'methode methoden method methods methodology methodik vorgehen design',
  'ergebnis ergebnisse ergebnissen result results findings befunde',
  'grenzen grenze einschrankungen einschrankung limitation limitations schwachen',
  'schlussfolgerung schlussfolgerungen fazit conclusion conclusions',
  'zusammenfassung abstract summary',
  'stichprobe stichprobengrosse sample population teilnehmer participants',
  'diskussion discussion',
  'daten data dataset datensatz',
  'risiko risiken risk risks',
]
const aliases = new Map(
  groups.flatMap((group) => {
    const words = group.split(' ')
    return words.map((word) => [word, words[0]] as const)
  }),
)

function words(value: string) {
  const text = value.normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase().replaceAll('ß', 'ss')
  return (text.match(/[\p{L}\p{N}]+/gu) ?? [])
    .filter((word) => word.length > 1 && !ignored.has(word))
    .map((word) => aliases.get(word) ?? word)
}

export function passages(pages: string[]): Passage[] {
  const excerpts: Passage[] = []
  pages.forEach((text, index) => {
    let start = 0
    while (start < text.length) {
      let end = start + 480
      if (end < text.length) {
        const sentence = text.lastIndexOf('. ', end - 1)
        const space = text.lastIndexOf(' ', end)
        if (sentence >= start + 200) end = sentence + 1
        else if (space >= start + 200) end = space
      }
      excerpts.push({ page: index + 1, start, text: text.slice(start, end) })
      start = end + Number(text[end] === ' ')
    }
  })
  return excerpts
}

export function createReader(pages: string[]) {
  const frequency = new Map<string, number>()
  const entries = passages(pages).map((hit) => {
    const terms = new Set(words(hit.text))
    for (const term of terms) frequency.set(term, (frequency.get(term) ?? 0) + 1)
    return { hit, terms }
  })

  return (question: string, previous?: Answer): Answer => {
    const followUp =
      /^(und|and|dazu|dabei)\b|\b(diese[nmsr]?|dazu|darauf|davon|damit|dabei|this|those|these|their|its)\b/i.test(
        question,
      )
    const requested = [...new Set(words(question))].slice(0, 20)
    const context = followUp ? (previous?.terms ?? []) : []
    const score = (terms: Set<string>, query: string[]) =>
      query.reduce((value, term) => {
        if (!terms.has(term)) return value
        return value + 1 + Math.log((entries.length + 1) / (1 + (frequency.get(term) ?? 0)))
      }, 0)
    const hits = entries
      .map(({ hit, terms }) => {
        const match = score(terms, requested)
        return { hit, value: match ? match + 0.6 * score(terms, context) : 0 }
      })
      .filter((row) => row.value > 0)
      .sort((a, b) => b.value - a.value)
      .slice(0, 3)
      .map((row) => row.hit)
    return { question, hits, terms: requested }
  }
}

export const limits = { bytes: 20 * 1024 * 1024, pages: 300, characters: 1_500_000 }

export function fileProblem(file: Pick<File, 'name' | 'size' | 'type'>) {
  if (file.size === 0) return 'Diese Datei ist leer.'
  if (file.size > limits.bytes) return 'Bitte wähle eine PDF mit höchstens 20 MB.'
  if (file.type !== 'application/pdf' && !/\.pdf$/i.test(file.name)) return 'Bitte wähle eine PDF-Datei.'
  return ''
}
