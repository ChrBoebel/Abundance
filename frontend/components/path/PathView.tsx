import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import Link from 'next/link'
import { initial, number, paperKey, params, type Paper } from '@/lib/scholar'
import type { ReadingQuery, ReadingResult, ReadingStage, PathViewProps } from '@/lib/lesepfad-types'
import Icon from '../Icon'
import { NoticeMark } from '../Notice'
import SiteHeader, { deepHref, pathLimit } from '../scholar/SiteHeader'
import { byline } from '../scholar/PaperRow'
import Plan from '../thread/Plan'
import ReadingPath from '../thread/ReadingPath'
import '../deepsearch/deepsearch.css'

const stations: { stage: ReadingStage; name: string }[] = [
  { stage: 'plan', name: 'Suchwege festlegen' },
  { stage: 'retrieve', name: 'Publikationen suchen' },
  { stage: 'cite', name: 'Zitationen folgen' },
  { stage: 'review', name: 'Lesepfad ordnen' },
]

function method({ method, translated }: ReadingQuery) {
  if (method === 'semantic') return translated ? 'KI-Suche E5, übersetzt' : 'KI-Suche E5'
  return method === 'hybrid' ? 'Hybride Suche' : method === 'lexical' ? 'Stichwortsuche' : 'Demo-Auswahl'
}

function Reading({
  result,
  onOpen,
  onSave,
  isSaved,
  onExport,
  again,
}: { result: ReadingResult; again: () => void } & Pick<
  PathViewProps,
  'onOpen' | 'onSave' | 'isSaved' | 'onExport'
>) {
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => {
    window.scrollTo(0, 0)
    heading.current?.focus({ preventScroll: true })
  }, [result])
  const seconds = (result.elapsedMs / 1000).toLocaleString('de-DE', { maximumFractionDigits: 1 })
  const place = (paper: Paper) => result.papers.findIndex((p) => paperKey(p) === paperKey(paper)) + 1
  return (
    <section className="deepResult" aria-labelledby="deep-question">
      <ReadingPath>
        <header data-thread="start">
          <h1 id="deep-question" ref={heading} tabIndex={-1}>
            {result.question}
          </h1>
          <p>
            {number(result.size)} Publikationen in {seconds} Sekunden durchsucht
          </p>
        </header>
        <ul className="deepLog" aria-label="Suchprotokoll">
          {result.searches.map((run, i) => (
            <li key={run.method + i} data-thread="run">
              <b>{run.query}</b>
              <span>{method(run)}</span>
              <span>{number(run.found)} Treffer</span>
            </li>
          ))}
        </ul>
        <p className="deepJoin" data-thread="join">
          {number(result.candidates)} {result.candidates === 1 ? 'Kandidat' : 'Kandidaten'} gesichtet
        </p>
        {result.papers.length > 0 && (
          <ol className="deepPath" aria-label="Lesepfad">
            {result.papers.map((paper) => {
              const saved = isSaved(paper)
              return (
                <li key={paper.id} data-thread="stop">
                  <p>
                    {paper.year || 'o. J.'}
                    {paper.venue && ', ' + paper.venue}
                  </p>
                  <h2>
                    <button className="work" onClick={() => onOpen(paper)}>
                      <u>{paper.title}</u>
                    </button>
                  </h2>
                  <p>
                    {byline(paper, 2)}
                    {paper.citations !== null && ` · ${number(paper.citations)} Zitationen`}
                  </p>
                  <NoticeMark notice={paper.notice} />
                  <div className="actions">
                    <button
                      className={'btn small' + (saved ? ' on' : '')}
                      aria-label={(saved ? 'Gespeichert: ' : 'Speichern: ') + paper.title}
                      aria-pressed={saved}
                      onClick={() => onSave(paper)}
                    >
                      <Icon name="save" />
                      {saved ? 'Gespeichert' : 'Speichern'}
                    </button>
                    <a className="btn small" href={paper.url} target="_blank" rel="noreferrer">
                      <Icon name="text" />
                      {paper.openAccess ? 'Volltext' : 'Original'}
                    </a>
                  </div>
                </li>
              )
            })}
          </ol>
        )}
      </ReadingPath>

      <div className="deepAfter">
        <div>
          <p className="deepSummary">{result.summary}</p>
          <div className="actions">
            <button className="btn primary" onClick={again}>
              <Icon name="path" />
              Neue Frage
            </button>
            <Link className="btn" href={deepHref(result.question)}>
              <Icon name="deep" />
              Mit DeepSearch prüfen
            </Link>
          </div>
          <h2>Mitnehmen</h2>
          <div className="actions">
            {(
              [
                ['md', 'Markdown'],
                ['ris', 'RIS'],
                ['bib', 'BibTeX'],
              ] as const
            ).map(([format, label]) => (
              <button key={format} className="btn small" onClick={() => onExport(format)}>
                <Icon name="file" />
                {label}
              </button>
            ))}
          </div>
        </div>
        <div>
          <h2>Grenzen dieser Auswahl</h2>
          <ul className="deepLimits">
            {result.limitations.map((limit) => (
              <li key={limit}>{limit}</li>
            ))}
          </ul>
        </div>
      </div>

      {result.links.length > 0 && (
        <div className="deepTrails">
          <h2>Zitationspfade</h2>
          <ul>
            {result.links.map(({ from, to }) => (
              <li key={from.id + to.id}>
                {[from, to].map((paper, side) => (
                  <button key={paper.id} onClick={() => onOpen(paper)}>
                    <small>
                      {side === 0 ? 'Diese Arbeit' : 'zitiert'}
                      {place(paper) > 0 && `, Station ${place(paper)}`}
                    </small>
                    <span>{paper.title}</span>
                    <small>
                      {byline(paper, 1)}, {paper.year || 'o. J.'}
                    </small>
                    <NoticeMark notice={paper.notice} />
                  </button>
                ))}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}

export default function PathView({
  ready: live,
  question,
  onQuestion,
  samples,
  onStart,
  onCancel,
  stage,
  result,
  error,
  workspace,
  saved,
  semantic,
  onOpen,
  onSave,
  isSaved,
  onExport,
  notice,
}: PathViewProps & {
  /** False until the question in the address has been read. */
  ready: boolean
}) {
  const field = useRef<HTMLTextAreaElement>(null)
  const box = useRef<HTMLDivElement>(null)
  // The finished reading path makes room as soon as the reader wants to ask again.
  const [left, setLeft] = useState<ReadingResult | null>(null)

  const running = stage !== null
  const step = stations.findIndex((s) => s.stage === stage)
  const length = question.trim().length
  const long = length > pathLimit

  function submit(e?: FormEvent) {
    e?.preventDefault()
    if (running || long) return
    if (length < 3) field.current?.focus()
    else onStart()
  }
  function keys(e: KeyboardEvent) {
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
    e.preventDefault()
    submit()
  }
  function again() {
    setLeft(result)
    requestAnimationFrame(() => {
      window.scrollTo(0, 0)
      field.current?.focus({ preventScroll: true })
      field.current?.select()
    })
  }
  return (
    <div className="page deep">
      <SiteHeader area="search" workspace={workspace} saved={saved} question={question} busy={running} />
      {result && result !== left ? (
        <main>
          <Reading
            result={result}
            again={again}
            onOpen={onOpen}
            onSave={onSave}
            isSaved={isSaved}
            onExport={onExport}
          />
        </main>
      ) : (
        <main>
          <div className="stage deepStage">
            <div className="ask">
              <h1 className="display">Wo fängst du an zu lesen?</h1>
              <p className="deepLead">
                Bis zu sechs Arbeiten in sinnvoller Reihenfolge. Kostenlos.
              </p>
              <nav className="seg" aria-label="Suchverfahren">
                <Link href={length ? '/?' + params({ ...initial, q: question.trim() }) : '/'} prefetch={false}>
                  <Icon name="search" />
                  Literatursuche
                </Link>
                {semantic && (
                  <Link href={length ? '/?' + params({ ...initial, q: question.trim(), method: 'semantic' }) : '/'} prefetch={false}>
                    <Icon name="meaning" />
                    KI-Suche
                  </Link>
                )}
                <Link href="/lesepfad" aria-current="page">
                  <Icon name="path" />
                  Lesepfad
                </Link>
              </nav>
              <form onSubmit={submit}>
                <div className="askBox deepBox" ref={box}>
                  <textarea
                    ref={field}
                    aria-label="Forschungsfrage"
                    aria-describedby="deep-count"
                    aria-invalid={long || undefined}
                    placeholder="Was möchtest du verstehen?"
                    value={question}
                    readOnly={running || !live}
                    onChange={(e) => onQuestion(e.target.value)}
                    onKeyDown={keys}
                  />
                  <div>
                    <span id="deep-count" data-long={long || undefined}>
                      {long
                        ? `${number(length - pathLimit)} Zeichen zu lang`
                        : length > pathLimit * 0.8 && `Noch ${number(pathLimit - length)} Zeichen`}
                    </span>
                    {/* Separate keys: a reused element would turn into the submit button during the click. */}
                    {running ? (
                      <button key="cancel" type="button" className="btn big" onClick={onCancel}>
                        <Icon name="stop" />
                        Abbrechen
                      </button>
                    ) : (
                      <button
                        key="start"
                        className="btn primary big"
                        disabled={long || !live}
                        data-early={!live || undefined}
                      >
                        Lesepfad finden
                        <Icon name="arrow" />
                      </button>
                    )}
                  </div>
                </div>
              </form>
              {error && (
                <p className="deepError" role="alert">
                  {error}
                </p>
              )}
              {running ? (
                <ol className="deepStations" role="status" aria-label="Fortschritt">
                  {stations.map((s, i) => (
                    <li
                      key={s.stage}
                      data-state={i < step ? 'done' : i === step ? 'now' : undefined}
                      aria-current={i === step ? 'step' : undefined}
                    >
                      {s.name}
                    </li>
                  ))}
                </ol>
              ) : (
                <div className="askSamples deepSamples">
                  <p>Zum Beispiel</p>
                  <div>
                    {samples.map((sample) => (
                      <button
                        key={sample}
                        className="btn small wrap"
                        disabled={!live}
                        data-early={!live || undefined}
                        onClick={() => {
                          onQuestion(sample)
                          field.current?.focus()
                        }}
                      >
                        <Icon name="path" />
                        {sample}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>
            <Plan box={box} stage={stage} />
          </div>
        </main>
      )}
      <div className="wide">
        <footer className="siteFooter">
          <span>Daten aus OpenAlex (CC0)</span>
          <Link href="/">Literatursuche</Link>
          <Link href="/deepsearch">DeepSearch</Link>
          <Link href="/analyse">Beispielanalysen</Link>
          <a target="_blank" rel="noreferrer" href="https://github.com/ChrBoebel/Abundance">
            GitHub
          </a>
        </footer>
      </div>
      <div role="status">
        {notice && (
          <p className="toast">
            <Icon name="check" />
            {notice}
          </p>
        )}
      </div>
    </div>
  )
}
