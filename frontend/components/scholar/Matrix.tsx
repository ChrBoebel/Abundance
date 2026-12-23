import { useState } from 'react'
import { ArrowLeft, ArrowUpRight, Download, GitCompare, ScanSearch } from 'lucide-react'
import { download, paperKey, type Paper } from '@/lib/scholar'
import { blankNote, compareNotes, matrixCsv, readNote, stances, type Note } from '@/lib/matrix'
import './Matrix.css'

const storageKey = (id: string) => 'abundance.matrix.v1.' + id

function loadNotes(papers: Paper[]) {
  const notes: Record<string, Note> = {}
  let failed = false
  for (const paper of papers) {
    const id = paperKey(paper)
    try {
      notes[id] = readNote(localStorage.getItem(storageKey(id)))
    } catch {
      failed = true
    }
  }
  return { notes, failed }
}

function RowLinks({ numbers }: { numbers: number[] }) {
  return numbers.map((n) => (
    <a key={n} href={'#matrix-row-' + n} aria-label={'Zu Publikation ' + n}>
      #{n}
    </a>
  ))
}

function Suggestions({ id, values }: { id: string; values: string[] }) {
  return (
    <datalist id={id}>
      {[...new Set(values.filter(Boolean))].map((v) => (
        <option key={v} value={v} />
      ))}
    </datalist>
  )
}

export default function Matrix({ papers, back }: { papers: Paper[]; back: () => void }) {
  const [initial] = useState(() => loadNotes(papers))
  const [notes, setNotes] = useState(initial.notes)
  const [unsaved, setUnsaved] = useState(false)
  const rows = papers.map((paper) => ({ paper, note: notes[paperKey(paper)] ?? blankNote }))
  const { conflicts, highlighted, gaps } = compareNotes(rows)

  function update(id: string, change: Partial<Note>) {
    const note = { ...(notes[id] ?? blankNote), ...change }
    setNotes((current) => ({ ...current, [id]: note }))
    try {
      if (Object.values(note).some(Boolean)) localStorage.setItem(storageKey(id), JSON.stringify(note))
      else localStorage.removeItem(storageKey(id))
    } catch {
      setUnsaved(true)
    }
  }

  return (
    <section className="mx" aria-labelledby="matrix-title">
      <button className="sText" onClick={back}>
        <ArrowLeft size={16} />
        Bibliothek
      </button>
      <div className="sHeading">
        <h1 id="matrix-title">Evidenzmatrix</h1>
        {!!papers.length && (
          <button className="sPrimary" onClick={() => download(matrixCsv(rows), 'evidenzmatrix.csv')}>
            <Download size={16} />
            CSV exportieren
          </button>
        )}
      </div>
      {!papers.length ? (
        <p className="sEmpty">Speichere zuerst Publikationen in deiner Bibliothek.</p>
      ) : (
        <>
          <p className="mxIntro">
            Vergleiche die Studien anhand deiner eigenen Notizen. Verwende für dieselbe These und Messgröße
            jeweils den gleichen Wortlaut.
          </p>
          {initial.failed && (
            <p role="alert">Einige Notizen ließen sich nicht laden. Prüfe leere Zeilen vor dem Bearbeiten.</p>
          )}
          {unsaved ? (
            <p role="alert">
              Änderungen konnten nicht gespeichert werden. Exportiere die Matrix vor dem Verlassen als CSV.
            </p>
          ) : (
            <p className="mxLocal">
              Notizen bleiben in diesem Browser, auch wenn du einen Titel aus der Bibliothek entfernst.
            </p>
          )}
          <div className="mxChecks">
            <section>
              <h2>
                <GitCompare size={18} />
                Mögliche Widersprüche <span>{conflicts.length}</span>
              </h2>
              {conflicts.length ? (
                <>
                  <p>Prüfe, ob Stichproben und Methoden vergleichbar sind.</p>
                  <ul>
                    {conflicts.map((group) => (
                      <li key={JSON.stringify([group.claim, group.measure])}>
                        <strong>{group.claim}</strong> · {group.measure}
                        <br />
                        Dafür <RowLinks numbers={group.supports} /> · Dagegen{' '}
                        <RowLinks numbers={group.opposes} />
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <p>
                  Hier erscheinen gegensätzliche Einordnungen, sobald du für dieselbe These und Messgröße zwei
                  Ergebnisse festgehalten hast.
                </p>
              )}
            </section>
            <section>
              <h2>
                <ScanSearch size={18} />
                Mögliche Forschungslücken <span>{gaps.length}</span>
              </h2>
              {gaps.length ? (
                <ul>
                  {gaps.map((gap) => (
                    <li key={gap.row}>
                      <RowLinks numbers={[gap.row]} />
                      {gap.text}
                    </li>
                  ))}
                </ul>
              ) : (
                <p>
                  Welche Frage bleibt nach der Lektüre offen? Trage sie in der Spalte „Forschungslücke“ ein.
                </p>
              )}
            </section>
          </div>
          <Suggestions id="mx-claims" values={rows.map((row) => row.note.claim)} />
          <Suggestions id="mx-measures" values={rows.map((row) => row.note.measure)} />
          <div className="mxGrid">
            <div className="mxHead" aria-hidden="true">
              <span>Publikation</span>
              <span>These und Messgröße</span>
              <span>Studiendesign</span>
              <span>Ergebnis und Einordnung</span>
              <span>Forschungslücke</span>
            </div>
            {rows.map(({ paper, note }, i) => {
              const id = paperKey(paper)
              const n = i + 1
              return (
                <article
                  className="mxRow"
                  key={id}
                  id={'matrix-row-' + n}
                  tabIndex={-1}
                  aria-label={n + '. ' + paper.title}
                  data-conflict={highlighted.has(n)}
                >
                  <div className="mxPaper">
                    <small>
                      #{n} · {paper.year || 'o. J.'}
                    </small>
                    <a href={paper.url} target="_blank" rel="noreferrer">
                      {paper.title} <ArrowUpRight size={14} />
                    </a>
                    <small>
                      {paper.authors.slice(0, 2).join(', ')}
                      {paper.authors.length > 2 && ' et al.'}
                    </small>
                  </div>
                  <div>
                    <label>
                      <span>These</span>
                      <input
                        value={note.claim}
                        placeholder="These"
                        list="mx-claims"
                        onChange={(e) => update(id, { claim: e.target.value })}
                      />
                    </label>
                    <label>
                      <span>Messgröße</span>
                      <input
                        value={note.measure}
                        placeholder="Messgröße"
                        list="mx-measures"
                        onChange={(e) => update(id, { measure: e.target.value })}
                      />
                    </label>
                  </div>
                  <label>
                    <span>Studiendesign</span>
                    <textarea
                      rows={4}
                      value={note.design}
                      placeholder="Methode und Stichprobe"
                      onChange={(e) => update(id, { design: e.target.value })}
                    />
                  </label>
                  <div>
                    <label>
                      <span>Ergebnis</span>
                      <textarea
                        rows={2}
                        value={note.result}
                        placeholder="Befund, ggf. mit Seite"
                        onChange={(e) => update(id, { result: e.target.value })}
                      />
                    </label>
                    <label>
                      <span>Einordnung</span>
                      <select
                        value={note.stance}
                        onChange={(e) => update(id, { stance: e.target.value as Note['stance'] })}
                      >
                        {Object.entries(stances).map(([key, text]) => (
                          <option value={key} key={key}>
                            {text}
                          </option>
                        ))}
                      </select>
                    </label>
                    {highlighted.has(n) && <strong className="mxFlag">Widerspruch prüfen</strong>}
                  </div>
                  <label>
                    <span>Forschungslücke</span>
                    <textarea
                      rows={4}
                      value={note.gap}
                      placeholder="Offene Frage"
                      onChange={(e) => update(id, { gap: e.target.value })}
                    />
                  </label>
                </article>
              )
            })}
          </div>
        </>
      )}
    </section>
  )
}
