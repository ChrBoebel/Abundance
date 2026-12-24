import { publicationWarning } from '@/lib/publication'
import type { Paper } from '@/lib/scholar'
import Icon from '../Icon'
import { NoticeMark } from '../Notice'

export const byline = (paper: Paper, count = 3) =>
  paper.authors.slice(0, count).join(', ') + (paper.authors.length > count ? ' u. a.' : '')

interface Props {
  paper: Paper
  marked: boolean
  current: boolean
  /** How this hit relates to the selected one. */
  relation?: string
  show: () => void
  bookmark: () => void
}

export default function PaperRow({ paper: w, marked, current, relation, show, bookmark }: Props) {
  const warning = publicationWarning(w)
  return (
    <article className="sRow" data-current={current || undefined}>
      <h3>
        <button onClick={show} aria-current={current || undefined}>
          {w.title}
        </button>
      </h3>
      <span className="sYear">{w.year || 'o. J.'}</span>
      <button
        className={'iconBtn sSave' + (marked ? ' on' : '')}
        aria-label={(marked ? 'Entfernen: ' : 'Speichern: ') + w.title}
        aria-pressed={marked}
        onClick={bookmark}
      >
        <Icon name="save" />
      </button>
      <p>
        {byline(w)}
        {w.venue && (w.authors.length ? ', ' : '') + w.venue}
        <NoticeMark notice={w.notice} />
        {warning && <strong>{warning}</strong>}
        {relation && <em>{relation}</em>}
      </p>
    </article>
  )
}
