import { useEffect, useRef, useState } from 'react'
import { ArrowUp, FileText, FolderOpen, LockKeyhole } from 'lucide-react'
import { createReader, fileProblem, limits, type Answer } from '@/lib/reader'
import { Modal } from './Modal'
import './Reader.css'

class ReaderError extends Error {}

async function extract(file: File, signal: AbortSignal, progress: (message: string) => void) {
  const bytes = new Uint8Array(await file.arrayBuffer())
  if (!new TextDecoder().decode(bytes.subarray(0, 1024)).includes('%PDF-')) {
    throw new ReaderError('Das Dateiformat ist ungültig. Bitte wähle eine PDF-Datei.')
  }

  const pdfjs = await import('pdfjs-dist')
  signal.throwIfAborted()
  pdfjs.GlobalWorkerOptions.workerSrc = new URL(
    'pdfjs-dist/build/pdf.worker.min.mjs',
    import.meta.url,
  ).toString()
  const loading = pdfjs.getDocument({
    data: bytes,
    disableFontFace: true,
    useWorkerFetch: false,
    disableAutoFetch: true,
    verbosity: 0,
  })
  const cancel = () => {
    void loading.destroy().catch(() => undefined)
  }
  signal.addEventListener('abort', cancel, { once: true })
  try {
    const pdf = await loading.promise
    if (pdf.numPages > limits.pages) {
      throw new ReaderError('Bitte wähle einen Auszug mit höchstens 300 Seiten.')
    }
    const pages: string[] = []
    let characters = 0
    for (let number = 1; number <= pdf.numPages; number++) {
      signal.throwIfAborted()
      progress(`Lese Seite ${number} von ${pdf.numPages} …`)
      const page = await pdf.getPage(number)
      const stream = page.streamTextContent().getReader()
      const pieces: string[] = []
      while (true) {
        const { done, value } = await stream.read()
        if (done) break
        for (const item of value.items) {
          if (!('str' in item) || !item.str) continue
          characters += item.str.length + 1
          if (characters > limits.characters) {
            throw new ReaderError('Die PDF enthält zu viel Text. Bitte wähle einen kürzeren Auszug.')
          }
          pieces.push(item.str)
        }
      }
      pages.push(pieces.join(' ').replace(/\s+/g, ' ').trim())
      page.cleanup()
    }
    if (!pages.some((text) => text.length > 0)) {
      throw new ReaderError(
        'Kein lesbarer Text gefunden. Für Scans ist zuerst eine Texterkennung (OCR) nötig.',
      )
    }
    return { name: file.name, pages, answer: createReader(pages) }
  } finally {
    signal.removeEventListener('abort', cancel)
    if (!signal.aborted) await loading.destroy()
  }
}

const suggestions = [
  'Welche Methode wurde verwendet?',
  'Was sind die Ergebnisse?',
  'Welche Einschränkungen gibt es?',
]

export default function Reader({ title, close }: { title?: string; close: () => void }) {
  const [book, setBook] = useState<Awaited<ReturnType<typeof extract>>>()
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [question, setQuestion] = useState('')
  const [messages, setMessages] = useState<Answer[]>([])
  const controller = useRef<AbortController | null>(null)
  const picker = useRef<HTMLInputElement>(null)
  const latest = useRef<HTMLElement>(null)
  const input = useRef<HTMLInputElement>(null)

  useEffect(() => () => controller.current?.abort(), [])
  useEffect(() => {
    latest.current?.scrollIntoView({ block: 'nearest' })
  }, [messages])

  function reset() {
    controller.current?.abort()
    setMessages([])
    setQuestion('')
    setError('')
    setStatus('')
    setBook(undefined)
  }

  async function open(file?: File) {
    if (!file) return
    reset()
    const issue = fileProblem(file)
    if (issue) {
      setError(issue)
      return
    }
    const job = new AbortController()
    controller.current = job
    setStatus('Öffne PDF …')
    try {
      const loaded = await extract(file, job.signal, setStatus)
      if (!job.signal.aborted) setBook(loaded)
    } catch (reason) {
      if (job.signal.aborted) return
      if (reason instanceof ReaderError) setError(reason.message)
      else if (reason instanceof Error && reason.name === 'PasswordException') {
        setError('Diese PDF ist passwortgeschützt. Öffne eine entsperrte Kopie.')
      } else
        setError(
          'Die PDF konnte nicht gelesen werden. Bitte prüfe die Datei oder versuche es mit einer anderen PDF.',
        )
    } finally {
      if (!job.signal.aborted) setStatus('')
    }
  }

  function ask(value: string) {
    if (!value.trim() || !book) return
    const reply = book.answer(value.trim(), messages.at(-1))
    setMessages([...messages.slice(-19), reply])
    setQuestion('')
    input.current?.focus()
  }

  return (
    <Modal title="PDF befragen" close={close}>
      <div className="sReader">
        <input
          hidden
          type="file"
          ref={picker}
          accept="application/pdf,.pdf"
          aria-label="PDF-Datei"
          onChange={(event) => {
            void open(event.target.files?.[0])
            event.target.value = ''
          }}
        />
        {status ? (
          <div className="sReadOpen">
            <p role="status">{status}</p>
            <button type="button" className="sText" onClick={reset}>
              Abbrechen
            </button>
          </div>
        ) : !book ? (
          <>
            {title && (
              <p className="sReadTarget">
                Wähle deine Kopie von <strong>{title}</strong>.
              </p>
            )}
            <div
              className="sReadOpen"
              onDragOver={(event) => event.preventDefault()}
              onDrop={(event) => {
                event.preventDefault()
                void open(event.dataTransfer.files[0])
              }}
            >
              <FileText size={38} strokeWidth={1.35} aria-hidden />
              <p>Ziehe eine PDF hierher oder öffne sie auf deinem Gerät.</p>
              <button type="button" className="sPrimary" onClick={() => picker.current?.click()}>
                <FolderOpen size={17} aria-hidden />
                PDF auswählen
              </button>
              <small>Bis 20 MB · 300 Seiten · mit auswählbarem Text</small>
            </div>
            {error && <p role="alert">{error}</p>}
          </>
        ) : (
          <>
            <div className="sReadFile">
              <FileText size={20} aria-hidden />
              <span>
                <strong>{book.name}</strong> · {book.pages.length}{' '}
                {book.pages.length === 1 ? 'Seite' : 'Seiten'}
              </span>
              <button type="button" className="sText" onClick={reset}>
                Entfernen
              </button>
            </div>
            {!messages.length && (
              <div className="sReadExamples">
                <p>Stelle eine Frage oder wähle ein Beispiel.</p>
                {suggestions.map((text) => (
                  <button key={text} onClick={() => ask(text)}>
                    {text}
                  </button>
                ))}
              </div>
            )}
            <div role="log" aria-label="Fragen und Fundstellen" className="sReadLog">
              {messages.map(({ question, hits }, i) => (
                <article key={i + question} ref={i === messages.length - 1 ? latest : undefined}>
                  <h3>{question}</h3>
                  {!hits.length && (
                    <p>Keine passende Textstelle gefunden. Probiere einen Begriff aus der PDF.</p>
                  )}
                  {hits.map(({ page, start, text }) => {
                    const source = book.pages[page - 1]
                    return (
                      <div key={page + '-' + start} className="sReadQuote">
                        <blockquote>
                          {start > 0 && '… '}
                          {text}
                          {start + text.length < source.length && ' …'}
                        </blockquote>
                        {source.length === text.length ? (
                          <span>Seite {page}</span>
                        ) : (
                          <details>
                            <summary>Seite {page} · Kontext lesen</summary>
                            <p>
                              {source.slice(Math.max(start - 500, 0), start)}
                              <mark>{text}</mark>
                              {source.slice(start + text.length, start + text.length + 500)}
                            </p>
                          </details>
                        )}
                      </div>
                    )
                  })}
                </article>
              ))}
            </div>
            <form
              className="sReadAsk"
              onSubmit={(event) => {
                event.preventDefault()
                ask(question)
              }}
            >
              <input
                ref={input}
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                maxLength={400}
                autoComplete="off"
                spellCheck={false}
                aria-label="Frage zur PDF"
                placeholder={messages.length ? 'Und welche Risiken gibt es?' : 'Frage zur PDF stellen …'}
              />
              <button
                type="submit"
                className="sPrimary"
                aria-label="Frage stellen"
                disabled={!question.trim()}
              >
                <ArrowUp size={19} aria-hidden />
              </button>
            </form>
          </>
        )}
        <p className="sReadNote">
          <LockKeyhole size={15} aria-hidden />
          <span>
            Die Suche zeigt passende Originalstellen mit Seitenzahl. PDF und Fragen bleiben im Browser und
            werden beim Schließen verworfen.
          </span>
        </p>
      </div>
    </Modal>
  )
}
