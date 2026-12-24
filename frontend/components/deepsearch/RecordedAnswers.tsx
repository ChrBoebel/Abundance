import { useEffect, useRef, useState } from 'react'
import recorded from '@/lib/recorded-answers.json'
import Icon from '../Icon'
import { narrow, trace } from '../thread/geometry'
import './answers.css'

type Passage = { id: string; title: string; url?: string; label: string; text: string }
type Case = {
  question: string
  sentences: { text: string; passages: string[] }[]
  passages: Passage[]
  note?: string
}
type RecordedAnswers = { recordedAt: string; model: string; corpus: string; docs?: string; cases: Case[] }

const { recordedAt, model, corpus, docs, cases }: RecordedAnswers = recorded
const day = new Date(recordedAt + 'T12:00:00').toLocaleDateString('de-DE', {
  day: 'numeric',
  month: 'long',
  year: 'numeric',
})

/** Passages of one study share its title. */
function studies(passages: Passage[]) {
  const groups = new Map<string, Passage[]>()
  for (const passage of passages) groups.set(passage.title, [...(groups.get(passage.title) ?? []), passage])
  return [...groups.values()]
}

/** A few answers of the local model, recorded once. Nothing here starts a request. */
export default function RecordedAnswers() {
  const [index, setIndex] = useState(0)
  return (
    <section className="wide answers" aria-labelledby="answers-title">
      <h2 className="headline" id="answers-title">
        Antwort mit Belegen
      </h2>
      <p className="answersIntro">
        Ein kleines lokales Sprachmodell antwortet, der Faden führt zu den Textstellen, auf die es sich beruft. Das ist
        eine Aufzeichnung vom {day}, hier läuft kein Modell.
      </p>
      <div className="answersPick" role="group" aria-label="Aufgezeichnete Frage wählen">
        {cases.map(({ question }, i) => (
          <button key={question} className="btn small wrap" aria-pressed={i === index} onClick={() => setIndex(i)}>
            {question}
          </button>
        ))}
      </div>
      <Answer key={index} entry={cases[index]} />
      <footer>
        <ul className="facts">
          <li>{model}</li>
          <li>{corpus}</li>
        </ul>
        {docs && (
          <a className="textLink" href={docs} target="_blank" rel="noreferrer">
            So entstand die Aufzeichnung
            <Icon name="out" />
          </a>
        )}
      </footer>
    </section>
  )
}

function Answer({ entry: { sentences, passages, note } }: { entry: Case }) {
  const area = useRef<HTMLDivElement>(null)
  const lines = useRef<SVGSVGElement>(null)
  const drawn = useRef(false)
  const [threads, setThreads] = useState<{ key: string; d: string }[]>([])
  const [active, setActive] = useState<string>()

  useEffect(() => {
    const node = area.current
    if (!node) return
    const measure = () => {
      if (matchMedia(narrow).matches) return setThreads([])
      const origin = node.getBoundingClientRect()
      setThreads(
        sentences.flatMap((sentence, i) => {
          const from = node.querySelector(`[data-sentence="${i}"]`)?.getBoundingClientRect()
          return sentence.passages.flatMap((id) => {
            const to = node.querySelector(`[data-passage="${CSS.escape(id)}"]`)?.getBoundingClientRect()
            if (!from || !to) return []
            const [x1, y1] = [from.right - origin.left, from.top - origin.top + 21]
            const [x2, y2] = [to.left - origin.left, to.top - origin.top + 21]
            const bend = (x2 - x1) * 0.55
            return { key: i + ' ' + id, d: `M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}` }
          })
        }),
      )
    }
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [sentences])

  useEffect(() => {
    if (drawn.current || !threads.length) return
    drawn.current = true
    lines.current?.querySelectorAll('path').forEach((path, i) => trace(path, 700, i * 140))
  }, [threads])

  // Editorial remarks carry their source in front of the first dot.
  const [origin, remark] = note?.includes(' · ') ? note.split(/ · (.*)/) : ['', note]
  return (
    <div className="answer" ref={area} data-none={!sentences.length || undefined} aria-live="polite">
      <svg ref={lines} aria-hidden="true">
        {threads.map(({ key, d }) => (
          <path key={key} className="thread" data-on={active && key.endsWith(' ' + active) ? '' : undefined} d={d} />
        ))}
      </svg>
      <div className="answerText">
        <h3>{sentences.length ? 'Das Modell antwortet' : 'Das Modell antwortet nicht'}</h3>
        {sentences.map((sentence, i) => (
          <p key={sentence.text} data-sentence={i}>
            {sentence.text}
          </p>
        ))}
        {!sentences.length && (
          <svg className="looseEnd" viewBox="0 0 420 70" aria-hidden="true">
            <path className="thread" d="M2 35H190C240 35 236 8 262 8S282 60 308 60 330 30 352 30" />
            <circle cx={362} cy={30} r={8} />
          </svg>
        )}
        {remark && (
          <aside>
            {origin && <b>{origin}</b>}
            {remark}
          </aside>
        )}
      </div>
      {passages.length > 0 && (
        <div className="answerSources">
          <h3>Belegstellen</h3>
          {studies(passages).map((group) => (
            <article key={group[0].title}>
              {group.map((passage) => (
                <blockquote
                  key={passage.id}
                  data-passage={passage.id}
                  onMouseEnter={() => setActive(passage.id)}
                  onMouseLeave={() => setActive(undefined)}
                >
                  <p>„{passage.text}“</p>
                  <small>{passage.label}</small>
                </blockquote>
              ))}
              {group[0].url ? (
                <a className="work" href={group[0].url} target="_blank" rel="noopener noreferrer">
                  <u>{group[0].title}</u>
                </a>
              ) : (
                <p>{group[0].title}</p>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  )
}
