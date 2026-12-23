'use client'

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useTheme } from 'next-themes'
import Link from 'next/link'
import Image from 'next/image'
import dynamic from 'next/dynamic'
import {
  ArrowRight,
  ArrowUpRight,
  Search,
  Check,
  X,
  Moon,
  Sun,
  ArrowLeft,
  FileText,
  Download,
  ChevronRight,
  ChevronLeft,
  Info,
  BellPlus,
  BookOpen,
} from 'lucide-react'
import {
  bibliography,
  download,
  fieldLabel,
  initial,
  isResearchQuestion,
  names,
  number,
  paperKey,
  params,
  perPage,
  yearOptions,
  readQuery,
  search,
  type CatalogStats,
  type Paper,
  type Query,
  type Result,
} from '@/lib/scholar'
import { alertKey, restoreLibrary, type Alert } from '@/lib/scholar-library'
import { withdrawn } from '@/lib/publication'
import Alerts from './Alerts'
import PaperRow from './PaperRow'
import { Symbol } from './Symbol'
import Catalog from './Catalog'
import horizon from '../horizon.png'
import plates from './plates.png'
import PaperDialog from './PaperDialog'
import Matrix from './Matrix'
import Profile from './Profile'

const Reader = dynamic(() => import('./Reader'))
type Page = 'home' | 'results' | 'library' | 'alerts' | 'matrix'
type View = { page: Page; query: Query; offset: number }
const topics = Object.keys(names).slice(0, 6)
const topicTitles = [
  'Informatik',
  'Medizin',
  'Geisteswissenschaften',
  'Physik',
  'Umwelt',
  'Neurowissenschaften',
]
type Dialog = 'fields' | 'about' | 'comparison' | 'reader' | 'paper' | 'citation' | null
function locationView(search: string): View {
  const p = new URLSearchParams(search)
  const page = p.get('view')
  if (!p.has('q') && !['library', 'alerts', 'matrix', 'results'].includes(page || '')) {
    return { page: 'home', query: initial, offset: 0 }
  }
  return {
    page:
      page === 'library' || page === 'alerts' || page === 'matrix' || page === 'results'
        ? page
        : p.has('q')
          ? 'results'
          : 'home',
    query: readQuery(p),
    offset: Math.max(
      0,
      Math.min(9996, Math.floor((Number.parseInt(p.get('offset') || '0') || 0) / perPage) * perPage),
    ),
  }
}

export default function Explorer({
  workspace,
  initialSearch,
}: {
  workspace: boolean
  initialSearch: string
}) {
  const { resolvedTheme, setTheme } = useTheme()
  const [restored, setRestored] = useState(false)
  const [view, setView] = useState(() => locationView(initialSearch))
  const [stats, setStats] = useState<CatalogStats>()
  const { page, query, offset } = view
  const [draft, setDraft] = useState(view.query.q)
  const [manualMode, setManualMode] = useState<boolean>()
  const [saved, setSaved] = useState<Paper[]>([])
  const [alerts, setAlerts] = useState<Alert[]>([])
  const savedKeys = new Set(saved.map(paperKey))
  const [dialog, setDialog] = useState<Dialog>(null)
  const [paper, setPaper] = useState<Paper>()
  const [trail, setTrail] = useState<Paper[]>([])
  const [response, setResponse] = useState<{ view: View; data?: Result; error?: string }>()
  const [notice, setNotice] = useState('')
  const [filter, setFilter] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [externalEnabled, setExternalEnabled] = useState(false)
  const confirmExternal = page === 'results' && query.method === 'crossref' && !externalEnabled
  const box = useRef<HTMLInputElement>(null)
  const toast = useRef<ReturnType<typeof setTimeout>>(undefined)
  const results = response?.view === view ? response.data : undefined
  const error = response?.view === view ? response.error : undefined
  const isHome = page === 'home'
  const semantic = query.method === 'semantic'
  const hasSemantic = results?.semanticAvailable || stats?.semanticAvailable
  const ai = isHome && (manualMode ?? Boolean(hasSemantic && isResearchQuestion(draft)))
  const match = alerts.find((a) => alertKey(a.query) === alertKey(query))
  function message(text: string) {
    clearTimeout(toast.current)
    setNotice(text)
    toast.current = setTimeout(() => setNotice(''), 3600)
  }
  function persist(key: string, data: unknown) {
    try {
      localStorage.setItem('abundance.' + key, JSON.stringify(data))
    } catch {
      message('Speicher nicht verfügbar. Änderungen gelten nur bis zum Neuladen.')
    }
  }
  useEffect(() => {
    function sync() {
      const next = locationView(location.search)
      setExternalEnabled(false)
      setView(next)
      setDraft(next.query.q)
      setDialog(null)
      setFilter(false)
      setManualMode(undefined)
    }
    function keyboard(e: KeyboardEvent) {
      if (
        (e.metaKey || e.ctrlKey) &&
        e.key === 'k' &&
        box.current &&
        !document.querySelector('dialog[open]')
      ) {
        e.preventDefault()
        box.current.focus()
      }
    }
    const catalog = new AbortController()
    fetch('/api/scholar?stats=1', { signal: catalog.signal })
      .then((r) => (r.ok ? r.json() : undefined))
      .then((data) => {
        if (!catalog.signal.aborted) setStats(data)
      })
      .catch(() => undefined)
    const id = requestAnimationFrame(() => {
      try {
        const local = restoreLibrary(localStorage)
        setSaved(local.saved)
        setAlerts(local.alerts)
        if (local.damaged) message('Einige lokale Einträge konnten nicht gelesen werden.')
      } catch {
        message('Lokale Einträge konnten nicht gelesen werden.')
      } finally {
        setRestored(true)
      }
    })
    window.addEventListener('popstate', sync)
    window.addEventListener('keydown', keyboard)
    return () => {
      clearTimeout(toast.current)
      catalog.abort()
      cancelAnimationFrame(id)
      window.removeEventListener('popstate', sync)
      window.removeEventListener('keydown', keyboard)
    }
  }, [])
  useEffect(() => {
    if (confirmExternal || (page !== 'results' && page !== 'home')) return
    const controller = new AbortController()
    search(page === 'home' ? { ...initial, sort: 'citations' } : query, offset, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setResponse({ view, data })
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setResponse({
            view,
            error:
              query.method === 'crossref'
                ? 'Crossref ist momentan nicht erreichbar.'
                : query.method === 'semantic'
                  ? 'Die mehrsprachige Suche ist hier nicht verfügbar.'
                  : 'Bitte verwende höchstens 16 verschiedene Suchbegriffe und prüfe deine Filter.',
          })
      })
    return () => controller.abort()
  }, [view, page, query, offset, refresh, confirmExternal])
  function navigate(page: Page, query: Query = initial, offset = 0) {
    const p = params(query)
    if (page !== 'home') p.set('view', page)
    if (offset) p.set('offset', String(offset))
    history.pushState(null, '', p.size ? '/?' + p : '/')
    if (query.method !== 'crossref') setExternalEnabled(false)
    setView({ page, query, offset })
    setDraft(query.q)
    setDialog(null)
    setManualMode(undefined)
    setFilter(false)
    window.scrollTo(0, 0)
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    const q = draft.trim()
    if (ai) {
      if (q.length < 3) {
        box.current?.focus()
        return
      }
      if (hasSemantic) navigate('results', { ...initial, method: 'semantic', q })
      else if (workspace) {
        // A browser navigation preserves the private fragment across the login redirect.
        const destination = new URL('/workspace', window.location.origin)
        destination.hash = encodeURIComponent(q)
        window.location.assign(destination)
      } else navigate('results', { ...initial, q })
    } else navigate('results', { ...query, q })
  }
  function bookmark(w: Paper) {
    const exists = savedKeys.has(paperKey(w))
    const next = exists ? saved.filter((item) => paperKey(item) !== paperKey(w)) : [w, ...saved]
    setSaved(next)
    message(exists ? 'Aus der Bibliothek entfernt' : 'In der Bibliothek gespeichert')
    persist('library', next)
  }
  function watch() {
    if (!results) return
    const next = match
      ? alerts.filter((a) => a !== match)
      : [
          { query, ids: results.items.map(paperKey), date: new Date().toISOString(), size: results.size },
          ...alerts,
        ]
    setAlerts(next)
    message(match ? 'Suchauftrag gelöscht' : 'Suchauftrag gespeichert')
    persist('alerts', next)
  }
  function show(w: Paper, mode: Dialog = 'paper') {
    setTrail([])
    setPaper(w)
    setDialog(mode)
  }
  const items = page === 'library' ? saved : (results?.items || []).filter((w) => !isHome || !withdrawn(w))
  const local = query.method !== 'crossref'
  const profile = page === 'results' && results?.profile && results.total > 0
  return (
    <div className="scholar">
      <header className="sHeader">
        <div className="sWrap">
          <Link
            href="/"
            className="sBrand"
            onClick={(e) => {
              e.preventDefault()
              navigate('home')
            }}
          >
            <Image src="/abundance-mark.svg" width={42} height={35} alt="" />
            Abundance
          </Link>
          <nav aria-label="Forschungsbereich">
            <button aria-pressed={page === 'home' || page === 'results'} onClick={() => navigate('home')}>
              <Symbol name="discover" />
              Entdecken
            </button>
            <button
              aria-pressed={page === 'library' || page === 'matrix'}
              onClick={() => navigate('library')}
            >
              <Symbol name="library" />
              Bibliothek{saved.length > 0 && <b>{saved.length}</b>}
            </button>
            <button aria-pressed={page === 'alerts'} onClick={() => navigate('alerts')}>
              <Symbol name="watch" />
              Suchaufträge
            </button>
          </nav>
          <div className="sActions">
            <button
              aria-label="Farbschema wechseln"
              title="Farbschema wechseln"
              onClick={() => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark')}
            >
              <Moon size={18} />
              <Sun size={18} />
            </button>
            <Link href={workspace ? '/workspace' : '/analyse'} className="sPrimary">
              {workspace ? 'Arbeitsbereich' : 'Beispielanalysen'} <ArrowUpRight size={16} />
            </Link>
          </div>
        </div>
      </header>
      <main>
        {(isHome || page === 'results') && (
          <section className={isHome ? 'sHero' : 'sCompact'}>
            {isHome && (
              <>
                <Image className="sLandscape" src={horizon} alt="" sizes="100vw" priority />
                <h1>
                  Was möchtest du <em>erforschen?</em>
                </h1>
              </>
            )}
            <form className="sForm" onSubmit={submit} role="search">
              <div className="sInput">
                <Search size={22} />
                <input
                  ref={box}
                  aria-label={ai ? 'Forschungsfrage' : 'Literatur suchen'}
                  maxLength={256}
                  placeholder={ai ? 'Stelle eine Forschungsfrage …' : 'Titel, Thema, Autor oder DOI …'}
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                />
                {draft ? (
                  <button
                    aria-label="Eingabe leeren"
                    type="button"
                    onClick={() => {
                      setDraft('')
                      box.current?.focus()
                    }}
                  >
                    <X size={18} />
                  </button>
                ) : (
                  <kbd>Ctrl K</kbd>
                )}
              </div>
              <div className="sFormBar">
                {isHome ? (
                  <div className="sModes">
                    <button
                      type="button"
                      aria-pressed={!ai}
                      onClick={() => {
                        setManualMode(false)
                        box.current?.focus()
                      }}
                    >
                      <BookOpen />
                      Literatursuche
                    </button>
                    {(workspace || hasSemantic) && (
                      <button
                        type="button"
                        aria-pressed={ai}
                        onClick={() => {
                          setManualMode(true)
                          box.current?.focus()
                        }}
                      >
                        <Symbol name="analysis" />
                        {hasSemantic ? 'KI-Suche' : 'KI-Recherche'}
                      </button>
                    )}
                    {!workspace && !hasSemantic && (
                      <button type="button" onClick={() => setDialog('about')}>
                        <Symbol name="network" /> Datenbestand
                      </button>
                    )}
                  </div>
                ) : (
                  <button
                    type="button"
                    className="sPlain"
                    aria-expanded={filter}
                    onClick={() => setFilter(!filter)}
                  >
                    <Info size={17} />
                    Suchhilfe
                  </button>
                )}
                <button
                  className="sGo"
                  aria-label={ai && !hasSemantic ? 'Zum Arbeitsbereich' : 'Suchen'}
                  disabled={ai && draft.trim().length < 3}
                >
                  <ArrowRight size={22} />
                </button>
              </div>
            </form>
            {isHome && (
              <div className="sQuick">
                {ai && hasSemantic ? (
                  <>
                    <span>Mehrsprachig</span>
                    {['Klimawandel', 'Maschinelles Lernen', 'Solarenergie'].map((q) => (
                      <button
                        key={q}
                        onClick={() => navigate('results', { ...initial, q, method: 'semantic' })}
                      >
                        {q}
                      </button>
                    ))}
                  </>
                ) : ai ? (
                  <span>
                    Im geschützten Arbeitsbereich · <Link href="/analyse">Beispiel ansehen</Link>
                  </span>
                ) : (
                  <>
                    <span>Vorschläge</span>
                    {['Deep Learning', 'Climate Change', 'Neuroplasticity'].map((q) => (
                      <button key={q} onClick={() => navigate('results', { ...initial, q })}>
                        {q}
                      </button>
                    ))}
                  </>
                )}
              </div>
            )}
          </section>
        )}
        <div className="sWrap sContent">
          {isHome && (
            <section className="sFields">
              <div className="sHeading">
                <h2>Fachgebiete</h2>
                <button className="sText" onClick={() => setDialog('fields')}>
                  Alle anzeigen <ArrowRight />
                </button>
              </div>
              <div className="sPlates">
                {topics.map((field, i) => (
                  <button
                    key={field}
                    onClick={() => navigate('results', { ...initial, field, sort: 'citations' })}
                    title={fieldLabel(field)}
                  >
                    <span>
                      <Image
                        src={plates}
                        alt=""
                        sizes="360px"
                        style={{ left: -(i % 3) * 100 + '%', top: i >= 3 ? '-100%' : 0 }}
                      />
                    </span>
                    {topicTitles[i]}
                  </button>
                ))}
              </div>
            </section>
          )}
          {page === 'results' && (
            <>
              <div className="sFilters">
                <button className="sText" onClick={() => navigate('home')}>
                  <ArrowLeft />
                  Entdecken
                </button>
                <select
                  aria-label="Suchverfahren"
                  value={query.method}
                  onChange={(e) => {
                    const external = e.target.value === 'crossref'
                    setExternalEnabled(external)
                    navigate('results', {
                      ...query,
                      field: external ? '' : query.field,
                      oa: external ? false : query.oa,
                      method: e.target.value as Query['method'],
                    })
                  }}
                >
                  <option value="hybrid">
                    {results?.method === 'sample' ? 'Offline-Auswahl' : 'Hybride Suche'}
                  </option>
                  {results?.method !== 'sample' && <option value="lexical">Stichwortsuche</option>}
                  {(hasSemantic || semantic) && <option value="semantic">KI-Suche · E5</option>}
                  <option value="crossref">Crossref · extern</option>
                </select>
                {local && (
                  <select
                    aria-label="Fachgebiet"
                    value={query.field}
                    onChange={(e) => navigate('results', { ...query, field: e.target.value })}
                  >
                    <option value="">Alle Fachgebiete</option>
                    {Object.keys(names)
                      .sort((a, b) => fieldLabel(a).localeCompare(fieldLabel(b), 'de'))
                      .map((f) => (
                        <option value={f} key={f}>
                          {fieldLabel(f)}
                        </option>
                      ))}
                  </select>
                )}
                <select
                  aria-label="Erscheinungsjahr"
                  value={query.since}
                  onChange={(e) => navigate('results', { ...query, since: e.target.value })}
                >
                  <option value="">Alle Jahre</option>
                  {yearOptions.map((y) => (
                    <option value={y} key={y}>
                      Ab {y}
                    </option>
                  ))}
                </select>
                {local && (
                  <label>
                    <input
                      type="checkbox"
                      checked={query.oa}
                      onChange={() => navigate('results', { ...query, oa: !query.oa })}
                    />{' '}
                    Open Access
                  </label>
                )}
                {query.q && local && !offset && (
                  <button
                    disabled={!results || results.method === 'sample'}
                    className="sText"
                    onClick={watch}
                  >
                    <BellPlus />
                    {match ? 'Suchauftrag löschen' : 'Suchauftrag anlegen'}
                  </button>
                )}
              </div>
              {(filter || !local || semantic) && (
                <div className="sHint">
                  {semantic
                    ? 'Multilingual E5 sucht nach ähnlichen Titeln in mehreren Sprachen. Die bis zu 100 Vorschläge sind nach Themenähnlichkeit ausgewählt.'
                    : !local
                      ? 'Bei dieser Suche gehen die Begriffe direkt an Crossref. Deine Bibliothek und Notizen bleiben auf dem Gerät.'
                      : 'Suche nach Titel, Fachbegriff, Autor oder DOI. Für eine zusammenhängende Wortfolge setze die gesamte Eingabe in Anführungszeichen, etwa „deep learning“. Englischsprachige Begriffe liefern oft mehr Treffer.'}{' '}
                  {semantic && <button onClick={() => setDialog('comparison')}>Suchvergleich</button>}
                  <button onClick={() => navigate('results', { ...initial, q: query.q })}>
                    {semantic || !local ? 'Zur Standardsuche' : 'Filter zurücksetzen'}
                  </button>
                </div>
              )}
            </>
          )}
          {!restored && ['library', 'matrix', 'alerts'].includes(page) ? (
            <p className="sMuted" role="status">
              Lokale Einträge werden geladen …
            </p>
          ) : page === 'alerts' ? (
            <Alerts
              alerts={alerts}
              update={(next) => {
                setAlerts(next)
                persist('alerts', next)
              }}
              open={(q) => navigate('results', q)}
            />
          ) : page === 'matrix' ? (
            <Matrix papers={saved} back={() => navigate('library')} />
          ) : (
            <>
              <div className="sHeading">
                {isHome ? (
                  <h2>Viel zitierte Publikationen</h2>
                ) : (
                  <h1>
                    {page === 'library'
                      ? 'Deine Bibliothek'
                      : results
                        ? number(results.total) + (semantic && query.q ? ' Titelvorschläge' : ' Treffer')
                        : 'Suchergebnisse'}
                  </h1>
                )}
                {page === 'library' ? (
                  <div className="sTools">
                    <button
                      className="sText"
                      onClick={() => {
                        setPaper(undefined)
                        setDialog('reader')
                      }}
                    >
                      <FileText />
                      PDF befragen
                    </button>
                    {saved.length > 0 && (
                      <>
                        <button
                          className="sText"
                          onClick={() => download(bibliography(saved, 'bib'), 'bibliothek.bib')}
                        >
                          <Download />
                          BibTeX
                        </button>
                        <button
                          className="sText"
                          onClick={() => download(bibliography(saved, 'ris'), 'bibliothek.ris')}
                        >
                          <Download />
                          RIS
                        </button>
                        <button className="sPrimary" onClick={() => navigate('matrix')}>
                          Evidenzmatrix
                        </button>
                      </>
                    )}
                  </div>
                ) : isHome ? (
                  <button
                    className="sText"
                    onClick={() => navigate('results', { ...initial, sort: 'citations' })}
                  >
                    Alle anzeigen <ArrowRight />
                  </button>
                ) : (
                  <select
                    aria-label="Sortierung"
                    value={query.sort}
                    onChange={(e) => navigate('results', { ...query, sort: e.target.value as Query['sort'] })}
                  >
                    <option value="relevance">Relevanz</option>
                    <option value="citations">Zitierungen</option>
                    <option value="year">Neueste zuerst</option>
                  </select>
                )}
              </div>
              {page === 'library' ? (
                <p className="sMuted">
                  Auf diesem Gerät gespeichert · RIS-Dateien lassen sich in Zotero importieren.
                </p>
              ) : (
                results && (
                  <button className="sMuted sStats" onClick={() => setDialog('about')}>
                    <Info size={14} />
                    {results.method === 'sample'
                      ? 'Vorschau · Stichwortsuche in der Offline-Auswahl'
                      : !local
                        ? 'Crossref · Externe Suche'
                        : 'OpenAlex · Lokaler Index'}
                    {results.size > 0 ? ' · ' + number(results.size) + ' Publikationen' : ''}
                  </button>
                )
              )}
              {page === 'results' && workspace && query.q && (
                <a className="sText startReport" href={'/workspace#' + encodeURIComponent(query.q)}>
                  <Symbol name="analysis" />
                  Frage im Arbeitsbereich vertiefen <ArrowUpRight />
                </a>
              )}
              <div className={profile ? 'withProfile' : ''}>
                {profile && results && (
                  <Profile
                    key={params(query).toString()}
                    result={results}
                    query={query}
                    change={(next) => navigate('results', next)}
                  />
                )}
                <div>
                  {page !== 'library' && !results ? (
                    <div role="status" className="sEmpty">
                      {confirmExternal ? (
                        <>
                          Du hast einen Link zur externen Suche geöffnet.
                          <button onClick={() => setExternalEnabled(true)}>Jetzt bei Crossref suchen</button>
                          <button onClick={() => navigate('results', { ...initial, q: query.q })}>
                            Lokal suchen
                          </button>
                        </>
                      ) : error ? (
                        <>
                          {error}
                          <button onClick={() => setRefresh(refresh + 1)}>Erneut versuchen</button>
                          {(semantic || !local) && (
                            <button onClick={() => navigate('results', { ...initial, q: query.q })}>
                              Zur lokalen Suche
                            </button>
                          )}
                        </>
                      ) : (
                        'Publikationen werden gesucht …'
                      )}
                    </div>
                  ) : items.length === 0 ? (
                    <div className="sEmpty">
                      {page === 'library'
                        ? 'Speichere Publikationen über das Lesezeichen.'
                        : 'Keine passenden Titel. Versuche andere Begriffe oder weniger Filter.'}
                      {page === 'results' && local && !semantic && hasSemantic && query.q && (
                        <button
                          onClick={() => navigate('results', { ...initial, q: query.q, method: 'semantic' })}
                        >
                          Ähnliche Titel mit KI finden
                        </button>
                      )}
                      <button
                        onClick={() => {
                          if (page === 'library') navigate('home')
                          else {
                            setExternalEnabled(local)
                            navigate('results', {
                              ...initial,
                              q: query.q,
                              method: local ? 'crossref' : 'hybrid',
                            })
                          }
                        }}
                      >
                        {page === 'library'
                          ? 'Literatur entdecken'
                          : local
                            ? 'Extern bei Crossref suchen'
                            : 'Lokal suchen'}
                      </button>
                    </div>
                  ) : (
                    items
                      .slice(0, isHome ? 5 : undefined)
                      .map((w) => (
                        <PaperRow
                          key={w.id}
                          paper={w}
                          marked={savedKeys.has(paperKey(w))}
                          show={show}
                          bookmark={bookmark}
                        />
                      ))
                  )}
                  {results && page === 'results' && results.total > perPage && (
                    <div className="sPages">
                      <button disabled={!offset} onClick={() => navigate(page, query, offset - perPage)}>
                        <ChevronLeft /> Zurück
                      </button>
                      Seite {Math.floor(offset / perPage) + 1}
                      <button
                        disabled={!items.length || offset + perPage >= Math.min(results.total, 10000)}
                        onClick={() => navigate(page, query, offset + perPage)}
                      >
                        Weiter <ChevronRight />
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      </main>
      <footer className="sWrap sFooter">
        <span>Abundance</span>
        <button onClick={() => setDialog('about')}>Daten & Methodik</button>
        <button onClick={() => setDialog('comparison')}>Suchvergleich</button>
        <Link href="/analyse">Beispielanalysen</Link>
        {workspace && (
          <Link href="/workspace" prefetch={false}>
            Arbeitsbereich
          </Link>
        )}
        <a target="_blank" rel="noreferrer" href="https://github.com/ChrBoebel/Abundance">
          GitHub ↗
        </a>
      </footer>
      {(dialog === 'fields' || dialog === 'about' || dialog === 'comparison') && (
        <Catalog
          stats={stats}
          initialTab={dialog}
          close={() => setDialog(null)}
          explore={(field) => navigate('results', { ...initial, field, sort: 'citations' })}
        />
      )}
      {paper && (dialog === 'paper' || dialog === 'citation') && (
        <PaperDialog
          key={paper.id + dialog}
          paper={paper}
          workspace={workspace}
          cite={dialog === 'citation'}
          close={() => setDialog(null)}
          open={(work) => {
            setTrail((previous) => [...previous.slice(-19), paper])
            setPaper(work)
            setDialog('paper')
          }}
          back={
            trail.length
              ? () => {
                  setPaper(trail.at(-1))
                  setTrail((previous) => previous.slice(0, -1))
                }
              : undefined
          }
          bookmark={bookmark}
          marked={savedKeys.has(paperKey(paper))}
          read={() => setDialog('reader')}
        />
      )}
      {dialog === 'reader' && <Reader title={paper?.title} close={() => setDialog(null)} />}
      {notice && (
        <div className="sToast" role="status">
          <Check size={17} />
          {notice}
        </div>
      )}
    </div>
  )
}
