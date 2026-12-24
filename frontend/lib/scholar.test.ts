import { afterEach, describe, it, expect, vi } from 'vitest'
import {
  isResearchQuestion,
  bibliography,
  citation,
  initial,
  params,
  readQuery,
  paperKey,
  search,
  type Paper,
} from './scholar'
import { bareDoi, doiUrl } from './doi'
import sample from './sample.json'

describe('scholarly records', () => {
  it('recognizes full questions while keeping short lookup terms literal', () => {
    expect(isResearchQuestion('Was ist ein digitaler Zwilling')).toBe(true)
    expect(isResearchQuestion(' Do transformers need attention? ')).toBe(true)
    for (const q of ['Wie', 'Deep Learning', '10.1234/abc.d?x=y', 'Wer ist', 'Wiechers et al']) {
      expect(isResearchQuestion(q)).toBe(false)
    }
  })

  it('round-trips a shareable local query including filters', () => {
    const query = {
      ...initial,
      q: 'Review & analysis',
      field: 'Social Sciences',
      oa: true,
      since: '2020',
      sort: 'citations' as const,
    }
    expect(readQuery(params(query))).toEqual(query)
  })
})

const work: Paper = {
  ...sample[0],
  id: 'W123',
  title: 'Wie viel CO₂?',
  venue: 'Énergie & société',
  authors: ['Ada Müller', '王小青'],
  year: 2024,
  doi: '10.1234/Climat_2',
  url: 'https://doi.org/10.1234/Climat_2',
}

function keys(papers: Paper[]) {
  return Array.from(bibliography(papers, 'bib').matchAll(/^@misc\{([^,]+),/gm), (match) => match[1])
}

describe('reference exports', () => {
  it('uses stable, collision-free keys across exports and repeated works', () => {
    const other = { ...work, doi: '10.1234/Climat-2' }
    const local = { ...work, doi: '', url: 'https://openalex.org/W123' }
    const alias = { ...work, doi: 'https://doi.org/10.1234/CLIMAT_2' }
    expect(paperKey(alias)).toBe(paperKey(work))
    const [a, b, c] = keys([work, other, local])
    expect(c).toBe('work-W123')
    expect(new Set([a, b, c]).size).toBe(3)
    expect(keys([local, other, alias, work])).toEqual([c, b, a, a + ':2'])
    expect(new Set(keys(sample)).size).toBe(sample.length)
  })

  it('keeps UTF-8, case, title symbols and literal author names in BibTeX', () => {
    const bib = bibliography(
      [
        {
          ...work,
          title: 'CO₂ {x} & 5% #1 $2 ^ ~ _ \\alpha }',
          authors: ['Zoë Müller', 'Earth and Water Group'],
        },
      ],
      'bib',
    )
    expect(bib).toContain('title = {{CO₂ \\textbraceleft{}x\\textbraceright{} \\& 5\\% \\#1 \\$2')
    expect(bib).toContain(
      '\\textasciicircum{} \\textasciitilde{} \\_ \\textbackslash{}alpha \\textbraceright{}',
    )
    expect(bib).toContain('author = {Zoë Müller and {Earth and Water Group}}')
    expect(bib).toContain('doi = {10.1234/Climat_2}')
    expect(bib).toContain('url = {https://doi.org/10.1234/Climat_2}')
    expect(bib.match(/\{/g)?.length).toBe(bib.match(/\}/g)?.length)
  })

  it('writes one RIS tag per line and one terminator per work, including dirty metadata', () => {
    const p = {
      ...work,
      title: 'A & B\nER  - fake',
      authors: ['Müller\r\nAU  - fake', ' ', '王小青'],
      venue: 'Énergie\u2028TY  - fake',
    }
    const ris = bibliography([p, work], 'ris')
    expect(ris).toContain('TI  - A & B ER - fake\r\nAU  - Müller AU - fake\r\nAU  - 王小青')
    expect(ris).toContain('PY  - 2024\r\nT2  - Énergie TY - fake\r\nDO  - 10.1234/Climat_2')
    expect(ris.match(/^ER  -/gm)).toHaveLength(2)
    expect(ris.match(/^TY  -/gm)).toHaveLength(2)
    expect(ris.replaceAll('\r\n', '')).not.toMatch(/[\n\r]/)
    expect(ris.endsWith('ER  - \r\n')).toBe(true)
  })

  it('omits unavailable metadata and avoids fabricating a journal or date', () => {
    const p = { ...work, authors: [], venue: '', year: 0, doi: '', url: 'https://openalex.org/W123' }
    expect(citation(p)).toBe('Wie viel CO₂? https://openalex.org/W123')
    expect(citation({ ...p, year: 2020 })).toBe('Wie viel CO₂? (2020). https://openalex.org/W123')
    expect(bibliography([p], 'bib')).toBe(
      '@misc{work-W123,\n  title = {{Wie viel CO₂?}},\n  url = {https://openalex.org/W123}\n}\n',
    )
    expect(bibliography([p], 'ris')).toBe(
      'TY  - GEN\r\nTI  - Wie viel CO₂?\r\nUR  - https://openalex.org/W123\r\nER  - \r\n',
    )
    expect(bibliography([], 'ris')).toBe('')
    expect(bibliography([], 'bib')).toBe('')
  })

  it('ignores only a raw query and fragment of a DOI link', () => {
    for (const doi of ['10.1234/climat_2', '10.1234/a?b', '10.1234/a#b', '10.1234/a%23b']) {
      for (const suffix of ['', '?utm_source=abc#reference', '#reference', '?', '?r=100%']) {
        expect(bareDoi(doiUrl(doi) + suffix)).toBe(doi)
      }
      expect(bareDoi(doi)).toBe(doi)
      expect(bareDoi(`doi:${doi}`)).toBe(doi)
    }
    for (const [value, doi] of [
      ['10.1234/a?utm_source=abc#reference', '10.1234/a?utm_source=abc#reference'],
      ['doi:10.1234/a#reference', '10.1234/a#reference'],
      ['https://doi.org/10.1234/a%3Futm_source=abc', '10.1234/a?utm_source=abc'],
      ['https://doi.org/10.1234/a%253Fb', '10.1234/a%3Fb'],
      ['https://doi.org/?doi=10.1234/a', ''],
      ['https://doi.org/#10.1234/a', ''],
      ['https://doi.org/%3F10.1234/a', ''],
    ]) {
      expect(bareDoi(value)).toBe(doi)
    }
    const link = { ...work, doi: 'https://doi.org/10.1234/Climat_2?utm_source=abc#reference' }
    expect(paperKey(link)).toBe(paperKey(work))
  })

  it('uses a single canonical DOI link and respects terminal punctuation in citations', () => {
    const p = { ...work, doi: 'doi: 10.1234/a?b#c', url: 'https://example.org/', venue: 'Société.' }
    expect(citation(p)).toBe(
      'Ada Müller; 王小青 (2024). Wie viel CO₂? Société. https://doi.org/10.1234/a%3Fb%23c',
    )
    const invalid = { ...p, doi: 'invalid', url: 'javascript:alert(1)' }
    expect(citation(invalid)).not.toContain('javascript:')
    expect(bibliography([invalid], 'ris')).not.toMatch(/^(?:UR|DO)  -/m)
  })
})

async function crossref(items: unknown[]) {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(Response.json({ message: { items, 'total-results': items.length } })),
  )
  return (await search({ ...initial, method: 'crossref' }, 0, new AbortController().signal)).items
}

describe('Crossref metadata', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('extracts Unicode text, structured names and safe resolver URLs from remote metadata', async () => {
    const [p] = await crossref([
      {
        DOI: '10.1234/Étude/Label?x#1%',
        title: ['<jats:p>CO<sub>2</sub> &amp; &#x3B2; &#177; 3</jats:p><script>hidden</script>p &lt; 0.05'],
        author: [
          { given: '<b>Zoë</b>', family: 'de la Rosa', suffix: 'Jr.' },
          { name: 'Research and Development Group' },
          { family: '王' },
        ],
        published: { 'date-parts': [[2021, 2]] },
        'container-title': ['<b>Énergie</b> &amp; société'],
        'is-referenced-by-count': 0,
      },
    ])
    expect(p).toMatchObject({
      title: 'CO2 & β ± 3 p < 0.05',
      venue: 'Énergie & société',
      authors: ['Zoë de la Rosa Jr.', 'Research and Development Group', '王'],
      year: 2021,
      citations: 0,
      openAccess: null,
      url: 'https://doi.org/10.1234/%C3%89tude/Label%3Fx%231%25',
    })
    expect(bibliography([p], 'bib')).toContain(
      'author = {de la Rosa, Jr., Zoë and {Research and Development Group} and 王}',
    )
    expect(bibliography([p], 'ris')).toContain(
      'AU  - de la Rosa, Zoë, Jr.\r\nAU  - Research and Development Group',
    )
  })

  it('skips invalid works independently and leaves unknown metadata empty', async () => {
    const items = await crossref([
      null,
      { DOI: 'https://wrong.example/10.1234/abc', title: ['Wrong origin'] },
      { DOI: '10.1234/../not-a-work', title: ['Normalized away'] },
      { DOI: '10.1234/\ud800', title: ['Malformed Unicode'] },
      { DOI: '10.1234/x', title: ['<i></i>'] },
      { DOI: '10.1234/x', title: 'invalid' },
      {
        DOI: 'https://doi.org/10.1234/abc%23xyz',
        title: ['', 'Known title.'],
        author: [null, {}, { name: ' ' }],
        published: { 'date-parts': [['later']] },
        'is-referenced-by-count': -1,
      },
    ])
    expect(items).toHaveLength(1)
    expect(items[0]).toMatchObject({
      title: 'Known title.',
      year: 0,
      authors: [],
      citations: null,
      doi: '10.1234/abc#xyz',
      url: 'https://doi.org/10.1234/abc%23xyz',
    })
  })

  it('keeps long author lists and comparison signs inside formatted titles', async () => {
    const author = Array.from({ length: 102 }, (_, i) => ({ name: 'Group ' + i }))
    const [p] = await crossref([
      {
        DOI: '10.1234/abc',
        title: ['<i title="x > y">&alpha;</i> &lt; 0.1 &amp; &beta; &gt; 0.2'],
        author,
      },
    ])
    expect(p.title).toBe('α < 0.1 & β > 0.2')
    expect(bibliography([p], 'ris').match(/^AU  -/gm)).toHaveLength(102)
    expect(bibliography([p], 'bib')).toContain('and {Group 101}')
  })
})
