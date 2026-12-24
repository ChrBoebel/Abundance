import { useRef, type FormEvent, type MouseEvent, type RefObject } from 'react'
import Link from 'next/link'
import { fieldLabel, initial, names, number, params, type CatalogStats, type Query } from '@/lib/scholar'
import Icon, { type ThreadIcon } from '../Icon'
import { useLive } from '../useLive'
import Scene from '../thread/Scene'
import Tangle from '../thread/Tangle'
import { deepHref, pathHref } from './SiteHeader'

/** Three free ways to search. None of them calls a paid service. */
export type Mode = 'literature' | 'meaning' | 'path'

type Props = {
  stats?: CatalogStats
  workspace: boolean
  semantic: boolean
  mode: Mode
  onMode: (mode: Mode) => void
  draft: string
  onDraft: (value: string) => void
  onSubmit: (e: FormEvent) => void
  pulled: boolean
  input: RefObject<HTMLInputElement | null>
  search: (query: Query) => void
  open: (place: 'library' | 'matrix' | 'alerts' | 'reader') => void
}

const modes: Record<Mode, { name: string; icon: ThreadIcon; hint: string; samples: string[] }> = {
  literature: {
    name: 'Literatursuche',
    icon: 'search',
    hint: 'Findet deine Wörter in Titel, Autor, Thema und DOI',
    samples: ['Deep Learning', 'Climate Change', 'Neuroplasticity'],
  },
  meaning: {
    name: 'KI-Suche',
    icon: 'meaning',
    hint: 'Findet Werke mit ähnlicher Bedeutung, auch in anderen Sprachen',
    samples: ['Klimawandel', 'Maschinelles Lernen', 'Solarenergie'],
  },
  path: {
    name: 'Lesepfad',
    icon: 'path',
    hint: 'Sucht mehrfach, folgt Zitationen und ordnet bis zu sechs Werke zum Einstieg',
    samples: ['Wie lernen neuronale Netze?', 'Was bewirkt der Klimawandel?'],
  },
}
const example: Query = { ...initial, q: 'Deep Learning' }

/** What is being searched, and how much of it. The figures come from the active catalogue. */
function Stock({ stats }: { stats?: CatalogStats }) {
  const works = 'wissenschaftliche Werke'
  if (!stats) return <p className="stock">Durchsuche {works} aus {Object.keys(names).length} Fächern.</p>
  const fields = Object.values(stats.fields).filter(Boolean).length
  return (
    <p className="stock">
      Durchsuche{' '}
      <b>
        {number(stats.size)} {works}
      </b>{' '}
      aus {fields} Fächern
      {stats.preview
        ? ', eine kleine Auswahl zum Ausprobieren.'
        : stats.links > 0
          ? `, verknüpft durch ${number(stats.links)} Zitationen.`
          : '.'}
    </p>
  )
}

export default function Home({
  stats,
  workspace,
  semantic,
  mode,
  onMode,
  draft,
  onDraft,
  onSubmit,
  pulled,
  input,
  search,
  open,
}: Props) {
  const live = useLive()
  const box = useRef<HTMLDivElement>(null)
  const floor = useRef<HTMLDivElement>(null)
  const counts = stats?.fields
  const fields = Object.keys(counts ?? names).sort((a, b) =>
    counts ? counts[b] - counts[a] : fieldLabel(a).localeCompare(fieldLabel(b), 'de'),
  )
  const follow = (run: () => void) => (e: MouseEvent) => {
    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return
    e.preventDefault()
    run()
  }
  const question = mode !== 'literature'
  const tools: { icon: ThreadIcon; name: string; text: string; run?: () => void; href?: string }[] = [
    { icon: 'pdf', name: 'PDF befragen', text: 'Fundstellen mit Seitenzahl, direkt im Browser', run: () => open('reader') },
    { icon: 'matrix', name: 'Evidenzmatrix', text: 'Befunde nebeneinander prüfen', run: () => open('matrix') },
    { icon: 'watch', name: 'Suchaufträge', text: 'Sehen, was seit dem letzten Mal neu ist', run: () => open('alerts') },
    workspace
      ? { icon: 'workspace', name: 'Arbeitsbereich', text: 'Deine DeepSearch-Berichte und neue Läufe', href: '/workspace' }
      : { icon: 'report', name: 'Beispielanalysen', text: 'So liest sich ein Bericht mit Quellen und Einwänden', href: '/analyse' },
  ]
  return (
    <main>
      <div className="stage">
        <div className="ask">
          <h1 className="display">Womit fängst du an?</h1>
          <Stock stats={stats} />
          <form onSubmit={onSubmit} role="search">
            <div className="askBox" ref={box}>
              <Icon name={modes[mode].icon} />
              <input
                ref={input}
                aria-label={question ? 'Forschungsfrage' : 'Literatur suchen'}
                autoComplete="off"
                maxLength={256}
                placeholder={question ? 'Was möchtest du verstehen?' : 'Titel, Thema, Autor oder DOI'}
                value={draft}
                readOnly={!live}
                onChange={(e) => onDraft(e.target.value)}
              />
              <button
                className="btn primary big"
                aria-label="Suchen"
                disabled={!live || (question && draft.trim().length < 3)}
                data-early={!live || undefined}
              >
                <span>Suchen</span>
                <Icon name="arrow" />
              </button>
            </div>
          </form>
          <div className="askOptions">
            <div className="seg" role="group" aria-label="Suchverfahren">
              {(Object.keys(modes) as Mode[])
                .filter((key) => key !== 'meaning' || semantic)
                .map((key) => (
                  <button
                    key={key}
                    type="button"
                    aria-pressed={mode === key}
                    disabled={!live}
                    onClick={() => onMode(key)}
                  >
                    <Icon name={modes[key].icon} />
                    {modes[key].name}
                  </button>
                ))}
            </div>
            <Link className="btn askDeep" href={deepHref(draft)}>
              <Icon name="deep" />
              Mit DeepSearch prüfen
            </Link>
          </div>
          <div className="askSamples" ref={floor}>
            {modes[mode].hint}
            <div>
              {modes[mode].samples.map((q) =>
                mode === 'path' ? (
                  <Link key={q} className="btn small" href={pathHref(q)} prefetch={false}>
                    <Icon name="path" />
                    {q}
                  </Link>
                ) : (
                  <button
                    key={q}
                    className="btn small"
                    disabled={!live}
                    data-early={!live || undefined}
                    onClick={() => search({ ...initial, q, method: mode === 'meaning' ? 'semantic' : 'hybrid' })}
                  >
                    <Icon name={modes[mode].icon} />
                    {q}
                  </button>
                ),
              )}
            </div>
          </div>
        </div>
        <Tangle box={box} floor={floor} slack={pulled ? 1 : Math.min(0.86, draft.length / 26)} />
      </div>

      <section className="wide ways" aria-label="Arbeitsweisen">
        <a href={'/?view=results&' + params(example)} onClick={follow(() => search(example))}>
          <Scene name="links" />
          <b>Zusammenhänge sehen</b>
          <p>Linien zeigen, welche Treffer einander zitieren. So findest du die Arbeit, auf die sich viele beziehen.</p>
          <span>
            Beispielsuche öffnen
            <Icon name="arrow" />
          </span>
        </a>
        <Link href="/lesepfad">
          <Scene name="path" />
          <b>Einer Frage nachgehen</b>
          <p>Der Lesepfad sucht auf mehreren Wegen, folgt Zitationen und zeigt dir, womit du anfängst.</p>
          <span>
            Lesepfad öffnen
            <Icon name="arrow" />
          </span>
        </Link>
        <Link href="/?view=library" onClick={follow(() => open('library'))}>
          <Scene name="shelf" />
          <b>Beisammenhalten</b>
          <p>Speichere, was du brauchst, und nimm es als BibTeX oder RIS mit in deine Literaturverwaltung.</p>
          <span>
            Bibliothek öffnen
            <Icon name="arrow" />
          </span>
        </Link>
      </section>

      <section className="tools" aria-label="Werkzeuge">
        <ul className="wide">
          {tools.map(({ icon, name, text, run, href }) => (
            <li key={name}>
              {href ? (
                <Link href={href} prefetch={false}>
                  <Icon name={icon} />
                  <b>{name}</b>
                  <span>{text}</span>
                </Link>
              ) : (
                <button onClick={run}>
                  <Icon name={icon} />
                  <b>{name}</b>
                  <span>{text}</span>
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section className="wide">
        <h2 className="headline">In einem Fach stöbern</h2>
        <div className="fields">
          {fields.map((field) => (
            <button
              key={field}
              className="btn"
              onClick={() => search({ ...initial, field, sort: 'citations' })}
            >
              {fieldLabel(field)}
              {counts && <span>{number(counts[field])}</span>}
            </button>
          ))}
        </div>
      </section>
    </main>
  )
}
