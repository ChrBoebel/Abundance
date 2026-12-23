// Keep every bundled work but resolve references to local IDs only.
// The Next.js route imports this artifact exclusively on the server.
import { readFileSync, writeFileSync } from 'node:fs'
const works = readFileSync('../backend/data/sample.jsonl', 'utf8')
  .trim()
  .split('\n')
  .map((line) => JSON.parse(line))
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
