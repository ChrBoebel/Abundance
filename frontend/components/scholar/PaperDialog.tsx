import { cleanMetadata, publicationQuestion, publicationWarning, withdrawn } from '@/lib/publication'
import { useEffect, useState } from 'react'
import { ArrowUpRight, Bookmark, Copy, Download, FileText, Quote } from 'lucide-react'
import { bibliography, citation, download, fieldLabel, number, type Detail, type Paper } from '@/lib/scholar'
import { Modal } from './Modal'
import { Symbol } from './Symbol'

interface Props {
  paper: Paper
  workspace: boolean
  cite: boolean
  marked: boolean
  close: () => void
  back?: () => void
  open: (w: Paper) => void
  bookmark: (w: Paper) => void
  read: () => void
}
export default function PaperDialog({
  paper,
  workspace,
  marked,
  close,
  open,
  bookmark,
  read,
  cite,
  back,
}: Props) {
  const [citationOpen, setCitation] = useState(cite)
  const [copy, setCopy] = useState('Kopieren')
  const [detail, setDetail] = useState<Detail | null>()
  const warning = publicationWarning(paper)
  const question = workspace ? publicationQuestion(paper) : ''
  const local = paper.source !== 'Crossref'
  useEffect(() => {
    if (!local) return
    const controller = new AbortController()
    fetch('/api/scholar?id=' + encodeURIComponent(paper.id), { signal: controller.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((d: Detail | null) => {
        if (!controller.signal.aborted)
          setDetail(
            d && {
              ...d,
              paper: cleanMetadata(d.paper),
              references: d.references.map(cleanMetadata),
              citedBy: d.citedBy.map(cleanMetadata),
              related: d.related.filter((work) => !withdrawn(work)).map(cleanMetadata),
            },
          )
      })
      .catch(() => {
        if (!controller.signal.aborted) setDetail(null)
      })
    return () => controller.abort()
  }, [paper.id, local])
  return (
    <Modal title="Publikation" close={close} back={back}>
      <div className="sMeta">
        {paper.year || 'o. J.'} · {paper.source}
        {paper.field && ' · ' + fieldLabel(paper.field)}
        {paper.openAccess && <b>Open Access</b>}
      </div>
      {warning && <p className="metadataWarning">{warning}</p>}
      <h3 className="sPaperTitle">{paper.title}</h3>
      <p>
        {paper.authors.slice(0, 8).join(', ')}
        {paper.authors.length > 8 ? ' et al.' : ''}
      </p>
      <p>
        {paper.venue}
        {paper.citations !== null && ' · ' + number(paper.citations) + ' Zitationen'}
      </p>
      <a target="_blank" rel="noreferrer" href={paper.url}>
        {paper.doi || 'Bei OpenAlex öffnen'} <ArrowUpRight size={15} />
      </a>
      <div className="sTools sPaperTools">
        <button className="sPrimary" onClick={() => bookmark(paper)}>
          <Bookmark fill={marked ? 'currentColor' : 'none'} />
          {marked ? 'Gespeichert' : 'Speichern'}
        </button>
        <button className="sPlain" aria-expanded={citationOpen} onClick={() => setCitation(!citationOpen)}>
          <Quote />
          Zitieren
        </button>
        <button className="sPlain" onClick={read}>
          <FileText />
          PDF befragen
        </button>
      </div>
      {citationOpen && (
        <section className="sCite">
          <textarea
            readOnly
            aria-label="Literaturangabe"
            value={citation(paper)}
            onFocus={(e) => e.target.select()}
          />
          <div className="sTools">
            <button
              className="sText"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(citation(paper))
                  setCopy('Kopiert')
                } catch {
                  setCopy('Bitte Text markieren')
                }
              }}
            >
              <Copy />
              {copy}
            </button>
            {(['bib', 'ris'] as const).map((f) => (
              <button
                key={f}
                className="sText"
                onClick={() => download(bibliography([paper], f), 'abundance.' + f)}
              >
                <Download />
                {f === 'bib' ? 'BibTeX' : 'RIS für Zotero'}
              </button>
            ))}
          </div>
        </section>
      )}
      {question && (
        <p>
          <a
            className="sText"
            href={'/workspace#' + encodeURIComponent(question)}
            aria-describedby="paperDraft"
          >
            <Symbol name="analysis" /> Recherche zur Publikation vorbereiten <ArrowUpRight />
          </a>
          <small id="paperDraft">
            Im Arbeitsbereich kannst du die Frage prüfen und ändern, bevor du die Recherche startest.
          </small>
        </p>
      )}
      {paper.keywords?.length > 0 && <p>{paper.keywords.join(' · ')}</p>}
      {local &&
        (detail ? (
          <Network detail={detail} open={open} />
        ) : (
          <p role="status">
            {detail === null ? 'Keine Verbindungen verfügbar.' : 'Zitationsnetz wird geladen …'}
          </p>
        ))}
    </Modal>
  )
}

function Network({ detail, open }: { detail: Detail; open: (p: Paper) => void }) {
  const { references, citedBy, related } = detail
  const groups = [
    { label: 'Referenzen', papers: references },
    { label: 'Zitiert von', papers: citedBy },
    { label: 'Ähnliche Titel', papers: related },
  ]
  const [group, setGroup] = useState(references.length ? 0 : citedBy.length ? 1 : 2)
  const [selected, select] = useState<Paper>()
  const nodes = [references, citedBy].flatMap((papers, column) => {
    const side = papers.slice(0, 5)
    return side.map((work, j) => ({
      work,
      x: 180 + (column ? 1 : -1) * (75 + (j % 2 ? 60 : 0)),
      y: 126 + (j - (side.length - 1) / 2) * 40,
      left: column === 0,
    }))
  })
  const refs = detail.referenceCount ?? references.length
  const incoming = detail.citedByCount ?? citedBy.length
  const allRefs = detail.paper.references.length
  return (
    <section className="sNetwork">
      <h3>
        <Symbol name="network" /> Zitationsnetz
      </h3>
      <small>
        {detail.preview ? 'Vorschau' : 'Lokaler Index'} ·{' '}
        {!detail.preview && allRefs > 0
          ? `${number(refs)} von ${number(allRefs)} Referenzen`
          : allRefs || refs
            ? `${number(refs)} Referenzen`
            : 'Keine Referenzen erfasst'}
        {' · '}
        {number(incoming)} zitierende {incoming === 1 ? 'Arbeit' : 'Arbeiten'}
      </small>
      {nodes.length > 0 ? (
        <div className="sPlot">
          <svg
            viewBox="0 0 360 232"
            role="group"
            aria-label="Zitierte Werke links und zitierende Werke rechts"
          >
            <text x="10" y="16">
              Referenzen
            </text>
            <text x="350" y="16" textAnchor="end">
              Zitiert von
            </text>
            {nodes.map(({ work, x, y }, i) => (
              <path
                key={i}
                d={'M180 126 Q' + x + ' 126 ' + x + ' ' + y}
                fill="none"
                pointerEvents="none"
                stroke={selected === work ? 'var(--sBlue)' : '#9daed3'}
                strokeWidth={selected === work ? 2 : 1}
              />
            ))}
            {nodes.map(({ work: w, x, y, left }, i) => {
              return (
                <g
                  key={w.id + i}
                  tabIndex={0}
                  role="button"
                  aria-label={String(i + 1) + (left ? ' · Referenz · ' : ' · Zitiert von · ') + w.title}
                  onFocus={() => select(w)}
                  onMouseEnter={() => select(w)}
                  onClick={() => open(w)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault()
                      open(w)
                    }
                  }}
                >
                  <title>{w.title}</title>
                  <circle cx={x} cy={y} r={24} fill="transparent" />
                  <circle cx={x} cy={y} r={15} fill={left ? '#375ccd' : '#14776a'} />
                  <text x={x} y={y + 4} textAnchor="middle" fill="white">
                    {i + 1}
                  </text>
                </g>
              )
            })}
            <circle cx={180} cy={126} r={24} fill="#172749" stroke="#90adee" />
            <text x="180" y="130" fill="white" textAnchor="middle">
              {detail.paper.year}
            </text>
          </svg>
          <small>{selected?.title || 'Wähle einen Punkt, um die zugehörige Arbeit zu öffnen.'}</small>
        </div>
      ) : (
        <p>Keine verknüpften Zitationen in diesem Ausschnitt.</p>
      )}
      <div className="sTools">
        {groups.map(({ label }, i) => (
          <button className="sPlain" key={label} aria-pressed={group === i} onClick={() => setGroup(i)}>
            {label}
          </button>
        ))}
      </div>
      {(group === 0 ? refs : group === 1 ? incoming : 0) > 40 && (
        <p>Die Liste zeigt die 40 am häufigsten zitierten Arbeiten im Index.</p>
      )}
      {groups[group].papers.map((w) => (
        <button className="sRelated" key={w.id} onClick={() => open(w)}>
          {w.title}
          <small>
            {w.year} · {w.authors[0]}
          </small>
        </button>
      ))}
      {!groups[group].papers.length && <p>Keine Einträge im lokalen Index.</p>}
    </section>
  )
}
