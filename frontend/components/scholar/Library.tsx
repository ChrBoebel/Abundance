import { bibliography, download, number, paperKey, type Paper } from '@/lib/scholar'
import Icon from '../Icon'
import { NoticeMark } from '../Notice'
import Scene from '../thread/Scene'
import { byline } from './PaperRow'

type Props = {
  papers: Paper[]
  open: (paper: Paper) => void
  remove: (paper: Paper) => void
  read: () => void
  matrix: () => void
  search: () => void
}

export default function Library({ papers, open, remove, read, matrix, search }: Props) {
  const pdf = (
    <button className="btn" onClick={read}>
      <Icon name="pdf" />
      PDF befragen
    </button>
  )
  if (!papers.length)
    return (
      <div className="blank">
        <Scene name="shelf" />
        <h1>Hier beginnt dein Faden</h1>
        <p>Gespeicherte Publikationen findest du hier wieder.</p>
        <div className="actions">
          <button className="btn primary" onClick={search}>
            Literatur entdecken
            <Icon name="arrow" />
          </button>
          {pdf}
        </div>
      </div>
    )
  return (
    <>
      <header className="pageHead">
        <h1>Dein Faden</h1>
        <p>
          {papers.length === 1 ? 'Eine Publikation' : number(papers.length) + ' Publikationen, die neueste oben'}.
          Gespeichert auf diesem Gerät, RIS-Dateien lassen sich in Zotero importieren.
        </p>
        <div className="actions">
          <button className="btn primary" onClick={matrix}>
            <Icon name="matrix" />
            Evidenzmatrix
          </button>
          {(['bib', 'ris'] as const).map((format) => (
            <button
              key={format}
              className="btn"
              onClick={() => download(bibliography(papers, format), 'bibliothek.' + format)}
            >
              <Icon name="file" />
              {format === 'bib' ? 'BibTeX' : 'RIS'}
            </button>
          ))}
          {pdf}
        </div>
      </header>
      <ol className="shelf">
        {papers.map((paper) => (
          <li key={paperKey(paper)}>
            <button className="work" onClick={() => open(paper)}>
              <u>{paper.title}</u>
              <small>
                {byline(paper)}
                {paper.authors.length > 0 && ', '}
                {paper.year || 'o. J.'}
                {paper.venue && ', ' + paper.venue}
              </small>
              <NoticeMark notice={paper.notice} />
            </button>
            <button className="iconBtn" aria-label={'Entfernen: ' + paper.title} onClick={() => remove(paper)}>
              <Icon name="trash" />
            </button>
          </li>
        ))}
      </ol>
    </>
  )
}
