// A small standalone fallback, also used to test the reader without FastAPI.
import { readFileSync, writeFileSync } from 'node:fs'
const fields = new Map()
const works = readFileSync('../backend/data/sample.jsonl', 'utf8')
  .trim()
  .split('\n')
  .map((line) => JSON.parse(line))
  .filter((work) => {
    const count = fields.get(work.field) || 0
    fields.set(work.field, count + 1)
    return count % 4 === 1 || work.id === 'W2064675550'
  })
const ids = new Set(works.map((w) => w.id))
writeFileSync(
  'lib/sample.json',
  JSON.stringify(works.map((w) => ({ ...w, references: w.references.filter((id) => ids.has(id)) }))) + '\n',
)

// Keep only screened titles and aggregate votes for the public methodology view.
// The full registry, including disagreements and unranked targets, stays in evals.
const { cases } = JSON.parse(readFileSync('../backend/evals/title_pool_de.json', 'utf8'))
const rankings = cases.map(({ query, top5, candidates }) => {
  const keys = [...new Set(Object.values(top5).flat())]
  const papers = keys.map((id) => {
    const { title, votes } = candidates[id]
    return { id, title, grade: [...votes].sort()[1] }
  })
  return { query, papers, top5 }
})
writeFileSync('lib/rankings.json', JSON.stringify(rankings) + '\n')
