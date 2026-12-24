import { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type FormEvent, type ReactNode, type RefObject } from 'react'
import Link from 'next/link'
import {
  fieldLabel,
  initial,
  names,
  number,
  paperKey,
  yearOptions,
  type Paper,
  type Query,
  type Result,
} from '@/lib/scholar'
import Icon from '../Icon'
import { useLive } from '../useLive'
import Scene from '../thread/Scene'
import { calm, narrow, trace } from '../thread/geometry'
import PaperDetail from './PaperDetail'
import PaperDialog from './PaperDialog'
import PaperRow from './PaperRow'
import Profile from './Profile'
import { deepHref, pathHref } from './SiteHeader'

type Props = {
  query: Query
  offset: number
  pageSize: number
  results?: Result
  /** Names the search that `results` belong to. */
  stamp: string
  error?: string
  /** Hits of the previous query stay visible until the next ones arrive. */
  loading: boolean
  confirmExternal: boolean
  semantic: boolean
  workspace: boolean
  draft: string
  onDraft: (value: string) => void
  onSubmit: (e: FormEvent) => void
  input: RefObject<HTMLInputElement | null>
  isSaved: (paper: Paper) => boolean
  bookmark: (paper: Paper) => void
  read: (paper: Paper) => void
  /** An alert for this search exists already. */
  watched: boolean
  watch: () => void
  navigate: (query: Query, offset?: number) => void
  external: (query: Query, allow: boolean) => void
  allowExternal: () => void
  retry: () => void
  about: () => void
  compare: () => void
  footer: ReactNode
}

const sorts = { relevance: 'Relevanz', citations: 'Zitationen', year: 'Jahr' } as const

function subscribe(change: () => void) {
  const media = matchMedia(narrow)
  media.addEventListener('change', change)
  return () => media.removeEventListener('change', change)
}
const usePhone = () =>
  useSyncExternalStore(
    subscribe,
    () => matchMedia(narrow).matches,
    () => false,
  )

export default function Results({ input, ...props }: Props) {
  const { query, offset, results, error, loading, confirmExternal, semantic, workspace, navigate, external } = props
  const live = useLive()
  const [help, setHelp] = useState(false)
  // Lives here, so the overview stays open while someone narrows the list with it.
  const [overview, setOverview] = useState(false)
  const local = query.method !== 'crossref'
  const meaning = query.method === 'semantic'
  const sample = results?.method === 'sample'
  const plain = { ...initial, q: query.q }
  return (
    <main className="results">
      <div className="resultBar">
        <form role="search" onSubmit={props.onSubmit}>
          <div className="resultBox">
            <Icon name={meaning ? 'meaning' : 'search'} />
            <input
              ref={input}
              aria-label="Literatur suchen"
              autoComplete="off"
              maxLength={256}
              placeholder="Titel, Thema, Autor oder DOI"
              value={props.draft}
              readOnly={!live}
              onChange={(e) => props.onDraft(e.target.value)}
            />
            {props.draft && (
              <button
                type="button"
                className="iconBtn"
                aria-label="Eingabe leeren"
                disabled={!live}
                onClick={() => {
                  props.onDraft('')
                  input.current?.focus()
                }}
              >
                <Icon name="close" />
              </button>
            )}
            <button
              className="btn primary small"
              aria-label="Suchen"
              disabled={!live}
              data-early={!live || undefined}
            >
              <Icon name="arrow" />
            </button>
          </div>
        </form>
        <Link className="btn resultDeep" href={deepHref(props.draft || query.q)}>
          <Icon name="deep" />
          Mit DeepSearch prüfen
        </Link>
      </div>
      <div className="filterBar">
        <div className="seg small" role="group" aria-label="Suchverfahren">
          <button
            aria-pressed={local && !meaning}
            disabled={!live}
            onClick={() => navigate({ ...query, method: 'hybrid' })}
          >
            <Icon name="search" />
            Literatursuche
          </button>
          {(semantic || meaning) && (
            <button
              aria-pressed={meaning}
              disabled={!live}
              onClick={() => navigate({ ...query, method: 'semantic' })}
            >
              <Icon name="meaning" />
              KI-Suche
            </button>
          )}
          <Link href={pathHref(query.q)} prefetch={false}>
            <Icon name="path" />
            Lesepfad
          </Link>
          <button
            aria-pressed={!local}
            disabled={!live}
            onClick={() => external({ ...query, field: '', oa: false, method: 'crossref' }, true)}
          >
            <Icon name="out" />
            Crossref
          </button>
        </div>
        {local && (
          <div className={'btn small select' + (query.field ? ' on' : '')}>
            <Icon name="field" />
            <select
              aria-label="Fachgebiet"
              value={query.field}
              disabled={!live}
              onChange={(e) => navigate({ ...query, field: e.target.value })}
            >
              <option value="">Alle Fächer</option>
              {Object.keys(names)
                .sort((a, b) => fieldLabel(a).localeCompare(fieldLabel(b), 'de'))
                .map((f) => (
                  <option value={f} key={f}>
                    {fieldLabel(f)}
                  </option>
                ))}
            </select>
            <Icon name="down" />
          </div>
        )}
        <div className={'btn small select' + (query.since ? ' on' : '')}>
          <Icon name="year" />
          <select
            aria-label="Erscheinungsjahr"
            value={query.since}
            disabled={!live}
            onChange={(e) => navigate({ ...query, since: e.target.value })}
          >
            <option value="">Alle Jahre</option>
            {yearOptions.map((y) => (
              <option value={y} key={y}>
                Ab {y}
              </option>
            ))}
          </select>
          <Icon name="down" />
        </div>
        {local && (
          <label className={'btn small chip' + (query.oa ? ' on' : '')}>
            <input
              type="checkbox"
              checked={query.oa}
              disabled={!live}
              onChange={() => navigate({ ...query, oa: !query.oa })}
            />
            <Icon name={query.oa ? 'check' : 'open'} />
            Open Access
          </label>
        )}
        <span className="filterGap" />
        {query.q && local && !offset && (
          <button
            className={'btn small' + (props.watched ? ' on' : '')}
            disabled={!results || loading || sample}
            onClick={props.watch}
          >
            <Icon name="watch" />
            {props.watched ? 'Suchauftrag löschen' : 'Suchauftrag anlegen'}
          </button>
        )}
        <button className={'btn small' + (help ? ' on' : '')} aria-expanded={help} onClick={() => setHelp(!help)}>
          <Icon name="help" />
          Suchhilfe
        </button>
      </div>
      {(help || !local || meaning || query.method === 'lexical') && (
        <div className="hint">
          <p>
            {meaning
              ? 'Multilingual E5 sucht nach ähnlichen Titeln in mehreren Sprachen. Die bis zu 100 Vorschläge sind nach Themenähnlichkeit ausgewählt.'
              : !local
                ? 'Bei dieser Suche gehen die Begriffe direkt an Crossref. Deine Bibliothek und Notizen bleiben auf dem Gerät.'
                : query.method === 'lexical'
                  ? 'Du suchst nur nach exakten Stichworten, ohne thematische Ähnlichkeit.'
                  : 'Suche nach Titel, Fachbegriff, Autor oder DOI. Für eine zusammenhängende Wortfolge setze die gesamte Eingabe in Anführungszeichen, etwa „deep learning“. Englischsprachige Begriffe liefern oft mehr Treffer.'}
          </p>
          {meaning && (
            <button className="textLink" onClick={props.compare}>
              Suchvergleich
            </button>
          )}
          {local && !meaning && query.method !== 'lexical' && !sample && (
            <button className="textLink" onClick={() => navigate({ ...query, method: 'lexical' })}>
              Nur exakte Stichworte
            </button>
          )}
          <button className="textLink" onClick={() => navigate(plain)}>
            {meaning || !local ? 'Zur Standardsuche' : 'Filter zurücksetzen'}
          </button>
        </div>
      )}
      {results && results.items.length > 0 ? (
        <Hits key={props.stamp} {...props} results={results} overview={overview} setOverview={setOverview} />
      ) : (
        <div className="message" role={error ? 'alert' : 'status'}>
          {confirmExternal ? (
            <>
              <h1>Suche bei Crossref</h1>
              <p>Du hast einen Link zur externen Suche geöffnet. Erst nach deiner Zustimmung gehen die Begriffe an Crossref.</p>
              <div className="actions">
                <button className="btn primary" onClick={props.allowExternal}>
                  Jetzt bei Crossref suchen
                </button>
                <button className="btn" onClick={() => navigate(plain)}>
                  Lokal suchen
                </button>
              </div>
            </>
          ) : error ? (
            <>
              <h1>Das hat nicht geklappt</h1>
              <p>{error}</p>
              <div className="actions">
                <button className="btn primary" onClick={props.retry}>
                  Erneut versuchen
                </button>
                {(meaning || !local) && (
                  <button className="btn" onClick={() => navigate(plain)}>
                    Zur lokalen Suche
                  </button>
                )}
              </div>
            </>
          ) : loading || !results ? (
            <p>Publikationen werden gesucht …</p>
          ) : (
            <>
              <Scene name="links" />
              <h1>Dazu ist nichts im Bestand</h1>
              <p>Versuche andere Begriffe oder weniger Filter. Englische Fachwörter finden oft mehr.</p>
              <div className="actions">
                {local && !meaning && semantic && query.q && (
                  <button className="btn primary" onClick={() => navigate({ ...plain, method: 'semantic' })}>
                    <Icon name="meaning" />
                    Ähnliche Titel mit KI finden
                  </button>
                )}
                <button
                  className="btn"
                  onClick={() => (local ? external({ ...plain, method: 'crossref' }, true) : navigate(plain))}
                >
                  {local && <Icon name="out" />}
                  {local ? 'Extern bei Crossref suchen' : 'Lokal suchen'}
                </button>
              </div>
            </>
          )}
          {workspace && query.q && !confirmExternal && results && !loading && (
            <a className="textLink" href={'/workspace#' + encodeURIComponent(query.q)}>
              <Icon name="workspace" />
              Frage im Arbeitsbereich vertiefen
            </a>
          )}
        </div>
      )}
    </main>
  )
}

const stem = 24 // distance from the top of a row to the middle of its first line

function Hits({
  results,
  query,
  offset,
  pageSize,
  loading,
  workspace,
  isSaved,
  bookmark,
  read,
  navigate,
  about,
  footer,
  overview,
  setOverview,
}: Omit<Props, 'input'> & { results: Result; overview: boolean; setOverview: (open: boolean) => void }) {
  const phone = usePhone()
  const { items, total } = results
  const [visited, setTrail] = useState<Paper[]>([])
  // Beside the list there is always one work open, on phones only the one that was tapped.
  const trail = visited.length || phone ? visited : items.slice(0, 1)
  const [opened, setOpened] = useState(false)
  const [rows, setRows] = useState<{ y: number[]; height: number; x: number }>()
  const list = useRef<HTMLElement>(null)
  const pane = useRef<HTMLElement>(null)
  const wire = useRef<SVGPathElement>(null)
  const drawn = useRef('')
  const paper = trail.at(-1)
  const selected = paper ? items.findIndex((w) => w.id === paper.id) : -1

  const links = useMemo(() => {
    const at = new Map(items.map((w, i) => [w.id, i]))
    return items.flatMap((w, i) =>
      (w.links ?? []).flatMap((id) => {
        const target = at.get(id)
        return target === undefined || target === i ? [] : [[i, target] as const]
      }),
    )
  }, [items])
  const relations = new Map<number, string>()
  if (selected >= 0) {
    for (const [from, to] of links) {
      if (from === selected) relations.set(to, 'Wird von der Auswahl zitiert')
      if (to === selected) relations.set(from, 'Zitiert die Auswahl')
    }
  }

  function pick(index: number) {
    setTrail([items[index]])
    if (phone) setOpened(true)
  }
  function follow(work: Paper) {
    const at = trail.findIndex((w) => paperKey(w) === paperKey(work))
    setTrail(at < 0 ? [...trail.slice(-19), work] : trail.slice(0, at + 1))
  }

  // Arrow keys walk through the hits, also while the cursor is still in the search field.
  useEffect(() => {
    function keys(e: KeyboardEvent) {
      if (phone || e.ctrlKey || e.metaKey || e.altKey || document.querySelector('dialog[open]')) return
      const target = e.target as HTMLElement
      const typing = target.matches('input:not([type=checkbox]), textarea, select')
      if (target.matches('select, textarea') || (typing && !['ArrowDown', 'ArrowUp'].includes(e.key))) return
      if (pane.current?.contains(target) && e.key.startsWith('Arrow')) return
      const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[e.key]
      if (step) {
        e.preventDefault()
        const next = Math.max(0, Math.min(items.length - 1, selected + step))
        const row = list.current?.querySelectorAll<HTMLElement>('.sRow')[next]
        row?.scrollIntoView({ block: 'nearest' })
        if (list.current?.contains(target)) row?.querySelector('button')?.focus({ preventScroll: true })
        setTrail([items[next]])
      } else if (e.key === 's' && paper) bookmark(paper)
    }
    document.addEventListener('keydown', keys)
    return () => document.removeEventListener('keydown', keys)
  })

  useEffect(() => {
    const node = list.current
    if (!node) return
    const measure = () => {
      const all = [...node.querySelectorAll<HTMLElement>('.sRow')]
      setRows({
        y: all.map((row) => row.offsetTop + stem),
        height: node.scrollHeight,
        x: parseFloat(getComputedStyle(node).getPropertyValue('--stem')),
      })
    }
    const observer = new ResizeObserver(measure)
    for (const child of [node, ...node.children]) if (child.tagName !== 'svg') observer.observe(child)
    return () => observer.disconnect()
  }, [])

  // The thread leaves the selected row, runs into the details and ends in the braid of citations.
  function connect() {
    const path = wire.current
    const canvas = path?.ownerSVGElement
    const left = list.current
    const right = pane.current
    if (!path || !canvas || !left || !right) return
    const origin = canvas.getBoundingClientRect()
    const row = left.querySelectorAll('.sRow')[selected]
    const start = (row ?? right.querySelector('.trail'))?.getBoundingClientRect()
    const title = right.querySelector('.sPaperTitle')?.getBoundingClientRect()
    if (!origin.width || !start || !title) {
      path.setAttribute('d', '')
      return
    }
    const knot = right.querySelector('.braidKnot')?.getBoundingClientRect()
    const braid = right.querySelector('.braid')?.getBoundingClientRect()
    const area = left.getBoundingClientRect()
    const height = area.height
    const lane = right.getBoundingClientRect().left - origin.left + 28
    const knotX = knot ? (knot.left + knot.right) / 2 - origin.left : 0
    const knotY = knot ? (knot.top + knot.bottom) / 2 - origin.top : 0
    const turn = braid ? braid.top - origin.top - 20 : title.top + 20 - origin.top
    const enter = knot ? `H${knotX - 20}Q${knotX} ${turn} ${knotX} ${turn + 20}V${knotY}` : ''
    let d: string
    if (!row) {
      const y = (start.top + start.bottom) / 2 - origin.top
      d = `M${lane + 26} ${y}H${lane + 16}Q${lane} ${y} ${lane} ${y + 16}V${turn - 20}`
      if (knot) d += `Q${lane} ${turn} ${lane + 20} ${turn}` + enter
    } else {
      const x = (rows?.x ?? 120) + area.left - origin.left
      const y = start.top + stem - origin.top
      const base = Math.max(-20, Math.min(height + 20, start.bottom - origin.top))
      const bend = Math.min(22, Math.abs(turn - base) / 2)
      const way = turn > base ? 1 : -1
      d =
        (y > -10 && y < height + 10
          ? `M${x} ${y}V${base - 16}Q${x} ${base} ${x + 16} ${base}`
          : `M${x + 22} ${base}`) +
        `H${lane - bend}Q${lane} ${base} ${lane} ${base + bend * way}V${turn - bend * way}`
      if (knot) d += `Q${lane} ${turn} ${lane + bend} ${turn}` + enter
    }
    path.setAttribute('d', d)
    const state = (paper?.id ?? '') + Boolean(knot)
    if (drawn.current !== state) {
      drawn.current = state
      path.getAnimations().forEach((a) => a.cancel())
      trace(path, 520, 0, 'cubic-bezier(.3,.6,.2,1)')
    }
  }
  const latest = useRef(connect)
  useLayoutEffect(() => {
    latest.current = connect
    if (!phone) connect()
  })
  useEffect(() => {
    if (phone) return
    const left = list.current
    const right = pane.current
    if (!left || !right) return
    let frame = 0
    const update = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => latest.current())
    }
    const resize = new ResizeObserver(update)
    resize.observe(left)
    resize.observe(right)
    // The braid appears once the citations of a work have been loaded.
    const change = new MutationObserver(update)
    change.observe(right, { childList: true, subtree: true })
    left.addEventListener('scroll', update, { passive: true })
    right.addEventListener('scroll', update, { passive: true })
    return () => {
      cancelAnimationFrame(frame)
      resize.disconnect()
      change.disconnect()
      left.removeEventListener('scroll', update)
      right.removeEventListener('scroll', update)
    }
  }, [phone])
  useEffect(() => {
    pane.current?.scrollTo({ top: 0, behavior: calm() ? 'auto' : 'smooth' })
  }, [paper?.id])

  const last = Math.min(total, 10000)
  const most = Math.max(1, ...items.map((w) => w.citations ?? 0))
  const arc = (from: number, to: number) => {
    if (!rows) return ''
    const width = Math.min(rows.x - 12, 12 + Math.abs(rows.y[from] - rows.y[to]) * 0.17) * 1.33
    return `M${rows.x} ${rows.y[from]}C${rows.x - width} ${rows.y[from]} ${rows.x - width} ${rows.y[to]} ${rows.x} ${rows.y[to]}`
  }
  const touches = ([from, to]: readonly [number, number]) => from === selected || to === selected
  const detail = paper && {
    paper,
    workspace,
    marked: isSaved(paper),
    bookmark,
    open: follow,
    read: () => read(paper),
  }
  return (
    <div className="panes" aria-busy={loading} inert={loading}>
      <section ref={list} className="hits" aria-label="Treffer">
        <header className="hitsHead">
          <h1>
            {number(total)}
            {query.method === 'semantic' && query.q ? ' Titelvorschläge' : ' Treffer'}
          </h1>
          <div className="seg small" role="group" aria-label="Sortierung">
            {(Object.keys(sorts) as (keyof typeof sorts)[]).map((sort) => (
              <button key={sort} aria-pressed={query.sort === sort} onClick={() => navigate({ ...query, sort })}>
                {sorts[sort]}
              </button>
            ))}
          </div>
          <button className="hitsSource" onClick={about}>
            {results.method === 'sample'
              ? 'Vorschau, Stichwortsuche in der Offline-Auswahl'
              : query.method === 'crossref'
                ? 'Externe Suche bei Crossref'
                : 'OpenAlex, lokaler Index'}
            {results.size > 0 && ` mit ${number(results.size)} Publikationen`}
          </button>
          {results.profile && total > 0 && (
            <Profile
              result={results}
              query={query}
              change={(next) => navigate(next)}
              expanded={overview}
              expand={setOverview}
            />
          )}
        </header>
        {rows && (
          <svg className="arcs" style={{ height: rows.height }} data-dense={links.length > 40 || undefined} aria-hidden="true">
            {[...links]
              .sort((a, b) => Number(touches(a)) - Number(touches(b)))
              .map(([from, to]) => (
                <path key={from + '-' + to} data-on={touches([from, to]) || undefined} d={arc(from, to)} />
              ))}
            {items.map((w, i) => (
              <circle
                key={w.id}
                data-on={i === selected || undefined}
                data-near={relations.has(i) || undefined}
                cx={rows.x}
                cy={rows.y[i]}
                r={4 + 6 * Math.sqrt((w.citations ?? 0) / most)}
              />
            ))}
          </svg>
        )}
        <div>
          {items.map((w, i) => (
            <PaperRow
              key={w.id}
              paper={w}
              marked={isSaved(w)}
              current={i === selected}
              relation={relations.get(i)}
              show={() => pick(i)}
              bookmark={() => bookmark(w)}
            />
          ))}
        </div>
        <div className="hitsEnd">
          {total > pageSize && (
            <nav aria-label="Seiten">
              <button className="btn small" disabled={!offset} onClick={() => navigate(query, offset - pageSize)}>
                <Icon name="prev" /> Zurück
              </button>
              <span>
                {number(offset + 1)} bis {number(Math.min(offset + pageSize, total))} von {number(total)}
              </span>
              <button
                className="btn small"
                disabled={offset + pageSize >= last}
                onClick={() => navigate(query, offset + pageSize)}
              >
                Weiter <Icon name="next" />
              </button>
            </nav>
          )}
          {workspace && query.q && (
            <a className="textLink" href={'/workspace#' + encodeURIComponent(query.q)}>
              <Icon name="workspace" />
              Frage im Arbeitsbereich vertiefen
            </a>
          )}
          {footer}
        </div>
      </section>
      {!phone && (
        <>
          <section ref={pane} className="pane" aria-label="Publikation">
            {detail && <PaperDetail key={detail.paper.id} {...detail} trail={trail} />}
          </section>
          <svg className="wire" aria-hidden="true">
            <path ref={wire} className="thread" strokeWidth={2.6} />
          </svg>
        </>
      )}
      {phone && opened && detail && (
        <PaperDialog
          key={detail.paper.id}
          {...detail}
          cite={false}
          close={() => setOpened(false)}
          back={trail.length > 1 ? () => setTrail(trail.slice(0, -1)) : undefined}
        />
      )}
    </div>
  )
}
