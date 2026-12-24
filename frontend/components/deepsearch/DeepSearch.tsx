'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { pathHref } from '@/components/scholar/SiteHeader'
import DeepSearchView, { deepLimit } from './DeepSearchView'

/**
 * Prepares a DeepSearch run and never starts one. With access the question
 * moves on as an editable draft, without access it can be used in the free
 * search. This page sends no request of its own.
 */
export default function DeepSearch({ workspace }: { workspace: boolean }) {
  const router = useRouter()
  const [question, setQuestion] = useState('')
  const [error, setError] = useState('')
  const [ready, setReady] = useState(false)

  useEffect(() => {
    let active = true
    queueMicrotask(() => {
      if (!active) return
      // In one step with the question, so a typed text is never replaced by the one in the address.
      setReady(true)
      if (location.hash.length < 2) return
      try {
        setQuestion(decodeURIComponent(location.hash.slice(1)).slice(0, deepLimit))
      } catch {
        setError('Der übergebene Suchtext war ungültig. Bitte gib deine Frage hier ein.')
      }
      window.history.replaceState(window.history.state, '', '/deepsearch')
    })
    return () => {
      active = false
    }
  }, [])

  function prepare() {
    // A browser navigation keeps the fragment through the login redirect.
    const destination = new URL('/workspace', window.location.origin)
    destination.hash = encodeURIComponent(question.trim().replace(/\p{Cs}/gu, ''))
    window.location.assign(destination)
  }
  return (
    <DeepSearchView
      ready={ready}
      question={question}
      onQuestion={(value) => {
        setError('')
        setQuestion(value)
      }}
      onPrepare={workspace ? prepare : undefined}
      onPath={() => router.push(pathHref(question))}
      error={error}
    />
  )
}
