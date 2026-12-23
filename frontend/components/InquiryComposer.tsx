'use client'

import { ArrowUpRight, ArrowRight } from 'lucide-react'

const examples = [
  'Wann verbessert KI die Qualität im Kundenservice?',
  'Wie wirkt sich hybrides Arbeiten auf die Mitarbeiterbindung aus?',
  'Welche Maßnahmen senken die Kündigungsrate digitaler Abos?',
]

export default function InquiryComposer({
  question,
  onChange,
  onSubmit,
}: {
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
        <div className="flex items-center justify-between gap-2">
          <small>Im gemeinsamen Verlauf sichtbar</small>
          <button type="submit" className="reportPrimary" disabled={question.trim().length < 3}>
            Recherchieren <ArrowRight size={17} />
          </button>
        </div>
      </form>
      <div className="examples">
        {examples.map((example) => (
          <button
            key={example}
            onClick={() => {
              onChange(example)
              document.getElementById('inquiry')?.focus()
            }}
          >
            {example}
            <ArrowUpRight size={17} />
          </button>
        ))}
      </div>
    </div>
  )
}
