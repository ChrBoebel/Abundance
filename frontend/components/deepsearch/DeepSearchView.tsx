import { useEffect, useRef, type FormEvent, type KeyboardEvent } from 'react'
import Link from 'next/link'
import { number } from '@/lib/scholar'
import Icon from '../Icon'
import { useLive } from '../useLive'
import SiteHeader, { pathLimit } from '../scholar/SiteHeader'
import Cord from '../thread/Cord'
import RecordedAnswers from './RecordedAnswers'
import RunInsight from './RunInsight'
import './deepsearch.css'

export const deepLimit = 8000
const samples = [
  'Wie verändern KI-Assistenten die Arbeit erfahrener Softwareentwickler?',
  'Senkt Homeoffice die Fluktuation, ohne der Leistung zu schaden?',
]

type Props = {
  question: string
  onQuestion: (value: string) => void
  /** Opens the editable draft in the workspace. Missing without a configured access. */
  onPrepare?: () => void
  /** Uses the question in the free search. */
  onPath: () => void
  error: string
}

export default function DeepSearchView({ question, onQuestion, onPrepare, onPath, error }: Props) {
  const field = useRef<HTMLTextAreaElement>(null)
  const box = useRef<HTMLDivElement>(null)
  // The page is often entered with a fragment, which Next.js treats as a scroll target.
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [])
  const live = useLive()
  const access = Boolean(onPrepare)
  const length = question.trim().length
  const limit = access ? deepLimit : pathLimit
  const long = length > limit

  function go(run: () => void, limit: number) {
    if (length < 3) field.current?.focus()
    else if (length <= limit) run()
  }
  function submit(e?: FormEvent) {
    e?.preventDefault()
    go(onPrepare ?? onPath, limit)
  }
  function keys(e: KeyboardEvent) {
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
    e.preventDefault()
    submit()
  }
  return (
    <div className="page deep">
      <SiteHeader area="deep" workspace={access} />
      <main>
        <div className="stage deepStage">
          <div className="ask">
            <h1 className="display">Welcher Frage gehst du nach?</h1>
            <p className="deepLead">
              DeepSearch durchsucht Katalog, Textstellen und Web in einem Lauf, schreibt einen Bericht mit Belegen und
              sucht gezielt nach Einwänden.
            </p>
            <form onSubmit={submit}>
              <div className="askBox deepBox" ref={box}>
                <textarea
                  ref={field}
                  aria-label="Forschungsfrage"
                  aria-describedby="deep-count deep-terms"
                  aria-invalid={long || undefined}
                  placeholder="Was soll geprüft werden?"
                  value={question}
                  readOnly={!live}
                  onChange={(e) => onQuestion(e.target.value)}
                  onKeyDown={keys}
                />
                <div>
                  <span id="deep-count" data-long={long || undefined}>
                    {long
                      ? `${number(length - limit)} Zeichen zu lang`
                      : `${number(length)} von ${number(limit)} Zeichen`}
                  </span>
                  <button className="btn primary big" disabled={long || !live} data-early={!live || undefined}>
                    {access ? 'DeepSearch vorbereiten' : 'Kostenlos suchen'}
                    <Icon name="arrow" />
                  </button>
                </div>
              </div>
            </form>
            {error && (
              <p className="deepError" role="alert">
                {error}
              </p>
            )}
            {access ? (
              <div className="deepTerms" id="deep-terms">
                <p>Ein Lauf kostet Geld. Modell und Umfang wählst du im nächsten Schritt, erst dort startest du.</p>
                <button className="textLink" disabled={length > pathLimit || !live} onClick={() => go(onPath, pathLimit)}>
                  <Icon name="path" />
                  Lieber kostenlos einen Lesepfad suchen
                </button>
              </div>
            ) : (
              <div className="deepTerms" id="deep-terms">
                <p>
                  <b>Dies ist die öffentliche Demo.</b> DeepSearch nutzt kostenpflichtige Modelle und ist hier nicht
                  freigeschaltet. Deine Frage führt stattdessen kostenlos zu einem Lesepfad. Was DeepSearch leistet und
                  wo es Lücken lässt, zeigen die Aufzeichnungen weiter unten.
                </p>
                <Link className="textLink" href="/workspace" prefetch={false}>
                  <Icon name="workspace" />
                  Eigenen Zugang einrichten
                </Link>
              </div>
            )}
            <div className="askSamples deepSamples">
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
                    <Icon name={access ? 'deep' : 'path'} />
                    {sample}
                  </button>
                ))}
              </div>
            </div>
          </div>
          <Cord box={box} />
        </div>

        <RunInsight />
        <RecordedAnswers />

        <section className="wide deepWhich">
          <h2 className="headline">Suche oder DeepSearch?</h2>
          <div className="ways deepPair">
            <article>
              <Icon name="search" />
              <h3>Suche</h3>
              <p>Kostenlos. Findet Literatur und zeigt Zitationen, schreibt aber keine Antwort.</p>
              <ul>
                <li>
                  <Link className="textLink" href="/">
                    Literatursuche
                  </Link>
                  <span>für Titel, Autor, Fachbegriff oder DOI</span>
                </li>
                <li>
                  <Link className="textLink" href="/lesepfad">
                    Lesepfad
                  </Link>
                  <span>für den Einstieg in eine Frage</span>
                </li>
              </ul>
            </article>
            <article data-here>
              <Icon name="deep" />
              <h3>DeepSearch</h3>
              <p>Jeder Lauf kostet Geld. Schreibt einen Bericht mit Quellen. Eine KI vergleicht die Aussagen mit den gelesenen Texten.</p>
              <ul>
                <li>
                  <Link className="textLink" href="/analyse">
                    Beispielanalyse
                  </Link>
                  <span>so ist ein Bericht aufgebaut, von der Redaktion verfasst</span>
                </li>
              </ul>
            </article>
          </div>
        </section>
      </main>
      <div className="wide">
        <footer className="siteFooter">
          <span>Ein Bericht ersetzt nicht den Blick in die Quellen.</span>
          <Link href="/">Suche</Link>
          <Link href="/lesepfad">Lesepfad</Link>
          <Link href="/analyse">Beispielanalysen</Link>
          <a target="_blank" rel="noreferrer" href="https://github.com/ChrBoebel/Abundance">
            GitHub
          </a>
        </footer>
      </div>
    </div>
  )
}
