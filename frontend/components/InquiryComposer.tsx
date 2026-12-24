'use client'

import Icon from './Icon'

const examples = [
  'Wann verbessert KI die Qualität im Kundenservice?',
  'Wie wirkt sich hybrides Arbeiten auf die Mitarbeiterbindung aus?',
  'Welche Maßnahmen senken die Kündigungsrate digitaler Abos?',
]

export default function InquiryComposer({
  ready: live,
  question,
  onChange,
  onSubmit,
}: {
  /** False until the question in the address and the saved choice of model have been read. */
  ready: boolean
  question: string
  onChange: (question: string) => void
  onSubmit: (question: string) => void
}) {
  return (
    <div className="composer">
      <form
        onSubmit={(event) => {
          event.preventDefault()
          if (question.trim().length >= 3) onSubmit(question.trim())
        }}
      >
        <textarea
          id="inquiry"
          required
          minLength={3}
          maxLength={8000}
          value={question}
          readOnly={!live}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              event.currentTarget.form?.requestSubmit()
            }
          }}
          aria-label="Forschungsfrage"
          placeholder="Welche Entscheidung möchtest du vorbereiten?"
        />
        <div>
          <small>Im gemeinsamen Verlauf sichtbar</small>
          <button type="submit" className="btn primary big" disabled={question.trim().length < 3}>
            DeepSearch starten <Icon name="arrow" />
          </button>
        </div>
      </form>
      <div className="examples">
        {examples.map((example) => (
          <button
            key={example}
            className="btn small wrap"
            disabled={!live}
            data-early={!live || undefined}
            onClick={() => {
              onChange(example)
              document.getElementById('inquiry')?.focus()
            }}
          >
            <Icon name="workspace" />
            {example}
          </button>
        ))}
      </div>
    </div>
  )
}
