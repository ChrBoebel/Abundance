import { publicationWarning } from '@/lib/publication'
import { ArrowUpRight, Bookmark, FileText, LockKeyholeOpen, Quote } from 'lucide-react'
import { number, type Paper } from '@/lib/scholar'
import { Symbol } from './Symbol'

interface Props {
  paper: Paper
  marked: boolean
  show: (paper: Paper, mode?: 'paper' | 'citation') => void
  bookmark: (paper: Paper) => void
}

export default function PaperRow({ paper: w, marked, show, bookmark }: Props) {
  const warning = publicationWarning(w)
  return (
    <article className="sRow">
      <div className="sBadge">
        <FileText size={22} />
      </div>
      <div>
        <div className="sMeta">
          {w.year || 'o. J.'}
          {w.venue && <span>{w.venue}</span>}
          {w.openAccess && (
            <b>
              <LockKeyholeOpen size={13} />
              Open Access
            </b>
          )}
        </div>
        {warning && <p className="metadataWarning">{warning}</p>}
        <h3>
          <button onClick={() => show(w)}>{w.title}</button>
        </h3>
        <p>
          {w.authors.slice(0, 4).join(', ')}
          {w.authors.length > 4 ? ' et al.' : ''}
        </p>
        <div className="sRowInfo">
          {w.citations !== null && (
            <button onClick={() => show(w)}>
              <Symbol name="network" />
              {number(w.citations)} Zitationen
            </button>
          )}
          <button onClick={() => show(w, 'citation')}>
            <Quote />
            Zitieren
          </button>
          <a target="_blank" rel="noreferrer" href={w.url}>
            Original <ArrowUpRight />
          </a>
        </div>
      </div>
      <button
        className="sSave"
        aria-label={(marked ? 'Entfernen – ' : 'Speichern – ') + w.title}
        aria-pressed={marked}
        onClick={() => bookmark(w)}
      >
        <Bookmark size={20} fill={marked ? 'currentColor' : 'none'} />
      </button>
    </article>
  )
}
