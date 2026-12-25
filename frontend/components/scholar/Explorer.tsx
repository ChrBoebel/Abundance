'use client'

import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import dynamic from 'next/dynamic'
import {
  initial,
  isResearchQuestion,
  number,
  paperKey,
  params,
  perPage,
  QueryError,
  readQuery,
  search,
  type CatalogStats,
  type Paper,
  type Query,
  type Result,
} from '@/lib/scholar'
import { alertKey, restoreLibrary, type Alert } from '@/lib/scholar-library'
import Icon from '../Icon'
import { calm } from '../thread/geometry'
import Alerts from './Alerts'
import Catalog from './Catalog'
import Home, { type Mode } from './Home'
import Library from './Library'
import Matrix from './Matrix'
import PaperDialog from './PaperDialog'
import Results from './Results'
import SiteHeader, { pathHref } from './SiteHeader'

const Reader = dynamic(() => import('./Reader'))
type Page = 'home' | 'results' | 'library' | 'alerts' | 'matrix'
type View = { page: Page; query: Query; offset: number }
type Dialog = 'fields' | 'about' | 'comparison' | 'reader' | 'paper' | null
// Enough hits on one page to make the citations between them visible.
const pageSize = 36
// An abandoned search still occupies the catalog for a while, so quick filter changes share one.
const settle = 225

function onlyFiltersChanged(a: Query, b: Query) {
  return (
    a.q === b.q &&
    a.sort === b.sort &&
    a.method === b.method &&
    (a.field !== b.field || a.since !== b.since || a.oa !== b.oa)
  )
}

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
      Math.min(9972, Math.floor((Number.parseInt(p.get('offset') || '0') || 0) / pageSize) * pageSize),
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
  const router = useRouter()
  const [restored, setRestored] = useState(false)
  const [view, setView] = useState(() => locationView(initialSearch))
  const [stats, setStats] = useState<CatalogStats>()
  const { page, query, offset } = view
  const [draft, setDraft] = useState(view.query.q)
  const [manualMode, setManualMode] = useState<Mode>()
  const [saved, setSaved] = useState<Paper[]>([])
  const [alerts, setAlerts] = useState<Alert[]>([])
  const savedKeys = new Set(saved.map(paperKey))
  const [dialog, setDialog] = useState<Dialog>(null)
  const [paper, setPaper] = useState<Paper>()
  const [trail, setTrail] = useState<Paper[]>([])
  const [response, setResponse] = useState<{ view: View; data?: Result; error?: string }>()
  const [notice, setNotice] = useState('')
  const [refresh, setRefresh] = useState(0)
  const [externalEnabled, setExternalEnabled] = useState(false)
  const [pulled, setPulled] = useState(false)
  const confirmExternal = page === 'results' && query.method === 'crossref' && !externalEnabled
  const box = useRef<HTMLInputElement>(null)
  const toast = useRef<ReturnType<typeof setTimeout>>(undefined)
  const leaving = useRef<ReturnType<typeof setTimeout>>(undefined)
  // The first answer is requested while the thread is still being pulled straight.
  const early = useRef<{ key: string; answer: Promise<Result> }>(undefined)
  const previous = useRef<Query>(undefined)
  const results = response?.view === view ? response.data : undefined
  const error = response?.view === view ? response.error : undefined
  const loading = page === 'results' && !confirmExternal && response?.view !== view
  const isHome = page === 'home'
  const hasSemantic = Boolean(results?.semanticAvailable || stats?.semanticAvailable)
  const mode = manualMode ?? (hasSemantic && isResearchQuestion(draft) ? 'meaning' : 'literature')
  const match = alerts.find((a) => alertKey(a.query) === alertKey(query))
  const message = useCallback((text: string) => {
    clearTimeout(toast.current)
    setNotice(text)
    toast.current = setTimeout(() => setNotice(''), 3600)
  }, [])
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
      clearTimeout(leaving.current)
      setPulled(false)
      setExternalEnabled(false)
      setView(next)
      setDraft(next.query.q)
      setDialog(null)
      setManualMode(undefined)
    }
    function keyboard(e: KeyboardEvent) {
      const typing = (e.target as Element).matches?.('input, textarea, select')
      const find = (e.key === 'k' && (e.metaKey || e.ctrlKey)) || (e.key === '/' && !typing)
      if (find && box.current && !document.querySelector('dialog[open]')) {
        e.preventDefault()
        box.current.focus()
        box.current.select()
      }
    }
    const catalog = new AbortController()
    fetch('/api/scholar?stats=1', { signal: catalog.signal })
      .then((r) => (r.ok ? r.json() : undefined))
      .then((data) => {
        if (!catalog.signal.aborted) setStats(data)
      })
      .catch(() => undefined)
    let active = true
    // Before any click: a work saved earlier than this would replace the stored library.
    queueMicrotask(() => {
      if (!active) return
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
      clearTimeout(leaving.current)
      catalog.abort()
      active = false
      window.removeEventListener('popstate', sync)
      window.removeEventListener('keydown', keyboard)
    }
  }, [message])
  useEffect(() => {
    const before = previous.current
    previous.current = page === 'results' ? query : undefined
    if (confirmExternal || page !== 'results') return
    const controller = new AbortController()
    const ready = early.current
    early.current = undefined
    function load() {
      const answer =
        ready?.key === alertKey(query) && !offset
          ? ready.answer
          : search(query, offset, controller.signal, pageSize)
      answer
        .then((data) => {
          if (!controller.signal.aborted) setResponse({ view, data })
        })
        .catch((cause) => {
          if (!controller.signal.aborted)
            setResponse({
              view,
              error:
                query.method === 'crossref'
                  ? 'Crossref ist momentan nicht erreichbar.'
                  : query.method === 'semantic'
                    ? 'Die mehrsprachige Suche ist hier nicht verfügbar.'
                    : cause instanceof QueryError
                      ? 'Bitte verwende höchstens 16 verschiedene Suchbegriffe und prüfe deine Filter.'
                      : 'Der Katalog ist momentan nicht erreichbar.',
            })
        })
    }
    let timer: ReturnType<typeof setTimeout> | undefined
    if (before && query.method !== 'crossref' && onlyFiltersChanged(before, query))
      timer = setTimeout(load, settle)
    else load()
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [view, page, query, offset, refresh, confirmExternal])
  function navigate(page: Page, query: Query = initial, offset = 0) {
    const p = params(query)
    if (page !== 'home') p.set('view', page)
    if (offset) p.set('offset', String(offset))
    history.pushState(null, '', p.size ? '/?' + p : '/')
    clearTimeout(leaving.current)
    setPulled(false)
    if (query.method !== 'crossref') setExternalEnabled(false)
    setView({ page, query, offset })
    setDraft(query.q)
    setDialog(null)
    setManualMode(undefined)
    window.scrollTo(0, 0)
  }
  /** Leaves the start page: the tangle becomes one straight line. */
  function leave(query: Query) {
    if (calm()) return navigate('results', query)
    early.current = { key: alertKey(query), answer: search(query, 0, new AbortController().signal, pageSize) }
    // The rejection is handled where the answer is used.
    early.current.answer.catch(() => undefined)
    setPulled(true)
    clearTimeout(leaving.current)
    leaving.current = setTimeout(() => navigate('results', query), 300)
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    const q = draft.trim()
    if (!isHome) navigate('results', { ...query, q })
    else if (mode === 'literature') leave({ ...query, q })
    else if (q.length < 3) box.current?.focus()
    else if (mode === 'path') router.push(pathHref(q))
    else leave({ ...initial, method: 'semantic', q })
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
          {
            query,
            ids: results.items.slice(0, perPage).map(paperKey),
            date: new Date().toISOString(),
            size: results.size,
          },
          ...alerts,
        ]
    setAlerts(next)
    message(match ? 'Suchauftrag gelöscht' : 'Suchauftrag gespeichert')
    persist('alerts', next)
  }
  function read(w?: Paper) {
    setPaper(w)
    setDialog('reader')
  }
  function external(query: Query, allow: boolean) {
    setExternalEnabled(allow)
    navigate('results', query)
  }
  const footer = (
    <footer className="siteFooter">
      <span>
        {stats ? `${number(stats.size)} Publikationen, ` : ''}Daten aus OpenAlex (CC0)
      </span>
      <button onClick={() => setDialog('about')}>Daten & Methodik</button>
      <button onClick={() => setDialog('comparison')}>Suchvergleich</button>
      <Link href="/analyse">Beispielanalysen</Link>
      {workspace && (
        <Link href="/workspace" prefetch={false}>
          Arbeitsbereich
        </Link>
      )}
      <a target="_blank" rel="noreferrer" href="https://github.com/ChrBoebel/Abundance">
        GitHub
      </a>
    </footer>
  )
  return (
    <div className="page scholar">
      <SiteHeader
        area={page === 'alerts' ? 'watch' : page === 'library' || page === 'matrix' ? 'library' : 'search'}
        workspace={workspace}
        saved={saved.length}
        question={isHome || page === 'results' ? draft : ''}
        busy={loading || pulled}
        go={(place) => navigate(({ search: 'home', library: 'library', watch: 'alerts' } as const)[place])}
      />
      {isHome ? (
        <Home
          stats={stats}
          workspace={workspace}
          semantic={hasSemantic}
          mode={mode}
          onMode={(value) => {
            setManualMode(value)
            box.current?.focus()
          }}
          draft={draft}
          onDraft={setDraft}
          onSubmit={submit}
          pulled={pulled}
          input={box}
          search={(q) => navigate('results', q)}
          open={(place) => (place === 'reader' ? read() : navigate(place))}
        />
      ) : page === 'results' ? (
        <Results
          query={query}
          offset={offset}
          pageSize={pageSize}
          results={results ?? (loading ? response?.data : undefined)}
          stamp={response ? alertKey(response.view.query) + ' ' + response.view.offset : ''}
          error={error}
          loading={loading}
          confirmExternal={confirmExternal}
          semantic={hasSemantic}
          workspace={workspace}
          draft={draft}
          onDraft={setDraft}
          onSubmit={submit}
          input={box}
          isSaved={(w) => savedKeys.has(paperKey(w))}
          bookmark={bookmark}
          read={read}
          watched={Boolean(match)}
          watch={watch}
          navigate={(next, offset) => navigate('results', next, offset)}
          external={external}
          allowExternal={() => setExternalEnabled(true)}
          retry={() => setRefresh(refresh + 1)}
          about={() => setDialog('about')}
          compare={() => setDialog('comparison')}
          footer={footer}
        />
      ) : (
        <main className={page === 'matrix' ? 'wide shelfPage' : 'narrow shelfPage'}>
          {!restored ? (
            <p role="status">Lokale Einträge werden geladen …</p>
          ) : page === 'alerts' ? (
            <Alerts
              alerts={alerts}
              update={(next) => {
                setAlerts(next)
                persist('alerts', next)
              }}
              open={(q) => (q === initial ? navigate('home') : navigate('results', q))}
            />
          ) : page === 'matrix' ? (
            <Matrix papers={saved} back={() => navigate('library')} />
          ) : (
            <Library
              papers={saved}
              open={(w) => {
                setTrail([])
                setPaper(w)
                setDialog('paper')
              }}
              remove={bookmark}
              read={() => read()}
              matrix={() => navigate('matrix')}
              search={() => navigate('home')}
            />
          )}
        </main>
      )}
      {page !== 'results' && <div className="wide">{footer}</div>}
      {(dialog === 'fields' || dialog === 'about' || dialog === 'comparison') && (
        <Catalog
          stats={stats}
          initialTab={dialog}
          close={() => setDialog(null)}
          explore={(field) => navigate('results', { ...initial, field, sort: 'citations' })}
        />
      )}
      {paper && dialog === 'paper' && (
        <PaperDialog
          key={paper.id}
          paper={paper}
          workspace={workspace}
          cite={false}
          close={() => setDialog(null)}
          open={(work) => {
            setTrail((previous) => [...previous.slice(-19), paper])
            setPaper(work)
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
        <div className="toast" role="status">
          <Icon name="check" />
          {notice}
        </div>
      )}
    </div>
  )
}
