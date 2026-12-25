import { useEffect, useRef, useState } from 'react'
import { cleanMetadata, publicationQuestion, publicationWarning, withdrawn } from '@/lib/publication'
import { bibliography, citation, download, fieldLabel, number, type Detail, type Paper } from '@/lib/scholar'
import Icon from '../Icon'
import { narrow } from '../thread/geometry'
import { NoticeLine, NoticeMark, NoticeState } from '../Notice'
import { byline } from './PaperRow'

export type PaperDetailProps = {
  paper: Paper
  workspace: boolean
  marked: boolean
  /** Works visited on the way here, the last one is shown. */
  trail?: Paper[]
  cite?: boolean
  /** The list beside it already says that the status was not checked. */
  listed?: boolean
  open: (w: Paper) => void
  bookmark: (w: Paper) => void
  read: () => void
}

export default function PaperDetail({ paper, workspace, marked, trail = [], cite = false, listed, open, bookmark, read }: PaperDetailProps) {
  const [citing, setCiting] = useState(cite)
  const [copy, setCopy] = useState('Kopieren')
  // The answer names its work, so a late one can never show up under the next title.
  const [answer, setAnswer] = useState<{ id: string; detail: Detail | null; failed?: true }>()
  const [attempt, setAttempt] = useState(0)
  const { detail, failed } = answer?.id === paper.id ? answer : {}
  // A saved work keeps the notice of the day it was saved. The catalogue knows better.
  const notice = detail?.notices?.available ? detail.paper.notice : (detail?.paper.notice ?? paper.notice)
  const warning = publicationWarning(notice ? { ...paper, notice } : paper)
  const question = workspace ? publicationQuestion(paper) : ''
  const local = paper.source !== 'Crossref'
  const place = paper.venue || (paper.field ? fieldLabel(paper.field) : '')

  useEffect(() => {
    if (!local) return
    const id = paper.id
    const controller = new AbortController()
    // Stepping through a list with the arrow keys should not load every work on the way.
    const timer = setTimeout(() => {
      fetch('/api/scholar?id=' + encodeURIComponent(id), {
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]),
      })
        .then((r) => {
          if (r.ok) return r.json()
          // The catalog does not have this work. Trying again would not change that.
          if (r.status === 400 || r.status === 404) return null
          throw Error('outage')
        })
        .then((d: Detail | null) => {
          if (!controller.signal.aborted)
            setAnswer({
              id,
              detail: d && {
                ...d,
                paper: cleanMetadata(d.paper),
                references: d.references.map(cleanMetadata),
                citedBy: d.citedBy.map(cleanMetadata),
                related: d.related.filter((work) => !withdrawn(work)).map(cleanMetadata),
              },
            })
        })
        .catch(() => {
          if (!controller.signal.aborted) setAnswer({ id, detail: null, failed: true })
        })
    }, 80)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [paper.id, local, attempt])

  return (
    <div className="detail">
      {trail.length > 1 && (
        <nav className="trail" aria-label="Weg durch die Zitationen">
          {trail.slice(-4).map((work) => (
            <button
              key={work.id}
              className={'btn small' + (work.id === paper.id ? ' on' : '')}
              aria-current={work.id === paper.id || undefined}
              title={work.title}
              onClick={() => open(work)}
            >
              <span>{work.title}</span>
            </button>
          ))}
        </nav>
      )}
      <p className="detailWhere">
        {place && place + ', '}
        {paper.year || 'o. J.'}
      </p>
      <h3 className="sPaperTitle">{paper.title}</h3>
      <p>{byline(paper, 8)}</p>
      <NoticeLine notice={notice} box />
      {!listed && <NoticeState check={detail?.notices} />}
      {warning && <p className="metadataWarning">{warning}</p>}
      <ul className="facts">
        {paper.citations !== null && (
          <li>
            <b>{number(paper.citations)}</b> Zitationen
          </li>
        )}
        {paper.field && paper.venue && <li>{fieldLabel(paper.field)}</li>}
        {paper.openAccess && (
          <li>
            <Icon name="open" />
            Open Access
          </li>
        )}
        {!local && <li>{paper.source}</li>}
      </ul>
      <div className="actions">
        <button className={'btn ' + (marked ? 'on' : 'primary')} aria-pressed={marked} onClick={() => bookmark(paper)}>
          <Icon name="save" />
          {marked ? 'Gespeichert' : 'Speichern'}
        </button>
        <button className="btn" aria-expanded={citing} onClick={() => setCiting(!citing)}>
          <Icon name="cite" />
          Zitieren
        </button>
        <a className="btn" target="_blank" rel="noreferrer" href={paper.url}>
          <Icon name="text" />
          {paper.openAccess ? 'Zum Volltext' : 'Zur Publikation'}
        </a>
        <button className="btn" onClick={read}>
          <Icon name="pdf" />
          PDF befragen
        </button>
      </div>
      {citing && (
        <section className="citeBox" aria-label="Zitieren">
          <textarea
            className="field"
            readOnly
            rows={3}
            aria-label="Literaturangabe"
            value={citation(paper)}
            onFocus={(e) => e.target.select()}
          />
          <div className="actions">
            <button
              className="btn small"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(citation(paper))
                  setCopy('Kopiert')
                } catch {
                  setCopy('Bitte Text markieren')
                }
              }}
            >
              <Icon name={copy === 'Kopiert' ? 'check' : 'copy'} />
              {copy}
            </button>
            {(['bib', 'ris'] as const).map((format) => (
              <button
                key={format}
                className="btn small"
                onClick={() => download(bibliography([paper], format), 'abundance.' + format)}
              >
                <Icon name="file" />
                {format === 'bib' ? 'BibTeX' : 'RIS für Zotero'}
              </button>
            ))}
          </div>
        </section>
      )}
      {question && (
        <p className="detailDraft">
          <a className="textLink" href={'/workspace#' + encodeURIComponent(question)}>
            <Icon name="workspace" /> DeepSearch zur Publikation vorbereiten
          </a>
        </p>
      )}
      {paper.keywords?.length > 0 && <p className="keywords">{paper.keywords.join(', ')}</p>}
      {local &&
        (detail ? (
          <Network paper={paper} detail={detail} open={open} />
        ) : (
          <>
            <p className="detailWait" role="status">
              {failed
                ? 'Das Zitationsnetz ist momentan nicht erreichbar.'
                : detail === null
                  ? 'Keine Verbindungen verfügbar.'
                  : 'Zitationsnetz wird geladen …'}
            </p>
            {failed && (
              <div className="actions">
                <button
                  className="btn small"
                  onClick={() => {
                    setAnswer(undefined)
                    setAttempt(attempt + 1)
                  }}
                >
                  Erneut versuchen
                </button>
              </div>
            )}
          </>
        ))}
    </div>
  )
}

const words = (text: string) => text.toLowerCase().match(/\p{L}{4,}/gu) ?? []

/** Works on the same subject first, the most cited of them on top. */
function closest(works: Paper[], paper: Paper) {
  const topic = new Set(words(paper.title))
  const score = (work: Paper) =>
    words(work.title).filter((word) => topic.has(word)).length * 2 + Math.log10((work.citations ?? 0) + 1)
  return [...works].sort((a, b) => score(b) - score(a))
}

type Strands = { width: number; left: number[]; right: number[]; knot: number; phone: boolean }

function Network({ paper, detail, open }: { paper: Paper; detail: Detail; open: (p: Paper) => void }) {
  const { references, citedBy, related } = detail
  const [strands, setStrands] = useState<Strands>()
  const [all, setAll] = useState(false)
  const braid = useRef<HTMLDivElement>(null)
  const refs = detail.referenceCount ?? references.length
  const incoming = detail.citedByCount ?? citedBy.length
  const recorded = detail.paper.references.length
  const sides = [
    { name: 'Zitiert', works: closest(references, paper), total: refs, none: 'Keine lokalen Referenzen' },
    { name: 'Zitiert von', works: closest(citedBy, paper), total: incoming, none: 'Keine lokalen Zitationen' },
  ]

  useEffect(() => {
    const node = braid.current
    if (!node) return
    const measure = () => {
      const origin = node.getBoundingClientRect()
      const phone = matchMedia(narrow).matches
      const rows = (side: number) =>
        [...node.children[side * 2].querySelectorAll('li')].map((li) => li.getBoundingClientRect().top - origin.top + 18)
      const [left, right] = [rows(0), rows(1)]
      setStrands({
        width: origin.width,
        left,
        right,
        knot: phone
          ? node.children[1].getBoundingClientRect().top - origin.top + 10
          : 70 + Math.min(2.2, Math.max(left.length, right.length, 1) / 2) * 62,
        phone,
      })
    }
    const observer = new ResizeObserver(measure)
    for (const child of [node, ...node.children]) observer.observe(child)
    return () => observer.disconnect()
  }, [all])

  const middle = strands ? strands.width / 2 : 0
  const hidden = Math.max(references.length, citedBy.length) > 6
  return (
    <section className="network">
      <h3 className="sr-only">Zitationsnetz</h3>
      <div className="braid" ref={braid}>
        {sides.flatMap(({ name, works, total, none }, side) => [
          <div key={name} className={side ? 'braidRight' : 'braidLeft'}>
            <h4>
              {name} {total > 0 && <span>{number(total)}</span>}
            </h4>
            {works.length ? (
              <ul>
                {works.slice(0, all ? undefined : 6).map((work) => (
                  <li key={work.id}>
                    <button className="work" onClick={() => open(work)}>
                      <u>{work.title}</u>
                      <small>
                        {work.year || 'o. J.'}
                        {work.citations !== null && `, ${number(work.citations)} Zitationen`}
                      </small>
                      <NoticeMark notice={work.notice} />
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p>{none}</p>
            )}
          </div>,
          side === 0 && <div key="middle" className="braidMiddle" />,
        ])}
        {strands && (
          <svg aria-hidden="true">
            {strands.phone ? (
              <>
                <path
                  className="thread"
                  strokeWidth={2.6}
                  d={`M8 4V${Math.max(20, strands.knot, ...strands.left, ...strands.right)}`}
                />
                {[...strands.left, ...strands.right].map((y) => (
                  <circle key={y} className="braidStitch" cx={8} cy={y} r={4.5} />
                ))}
                <circle className="braidKnot" cx={8} cy={strands.knot} r={8} />
              </>
            ) : (
              <>
                {strands.left.map((y) => (
                  <path
                    key={'l' + y}
                    className="thread"
                    strokeWidth={1.7}
                    d={`M${middle - 36} ${y}C${middle - 14} ${y} ${middle - 26} ${strands.knot} ${middle} ${strands.knot}`}
                  />
                ))}
                {strands.right.map((y) => (
                  <path
                    key={'r' + y}
                    className="thread"
                    strokeWidth={1.7}
                    d={`M${middle} ${strands.knot}C${middle + 26} ${strands.knot} ${middle + 14} ${y} ${middle + 36} ${y}`}
                  />
                ))}
                <circle className="braidKnot" cx={middle} cy={strands.knot} r={9} />
              </>
            )}
          </svg>
        )}
      </div>
      {hidden && (
        <button className="btn small" aria-expanded={all} onClick={() => setAll(!all)}>
          <Icon name={all ? 'up' : 'down'} />
          {all ? 'Weniger zeigen' : 'Alle geladenen Arbeiten zeigen'}
        </button>
      )}
      <p className="networkNote">
        {detail.preview ? 'Vorschau: ' : ''}
        {recorded > 0
          ? `${number(refs)} von ${number(recorded)} Referenzen im lokalen Index.`
          : refs > 0
            ? `${number(refs)} Referenzen im lokalen Index.`
            : 'Keine Referenzen erfasst.'}
        {Math.max(refs, incoming) > 40 && ' Je Seite die 40 meistzitierten.'}
      </p>
      {related.length > 0 && (
        <div className="related">
          <h4>Ähnliche Titel</h4>
          <ul>
            {related.slice(0, 6).map((work) => (
              <li key={work.id}>
                <button className="work" onClick={() => open(work)}>
                  <u>{work.title}</u>
                  <small>
                    {byline(work, 1)}, {work.year || 'o. J.'}
                  </small>
                  <NoticeMark notice={work.notice} />
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
