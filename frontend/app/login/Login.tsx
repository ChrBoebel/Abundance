/**
 * Login Page
 */
'use client'

import { useState } from 'react'
import Link from 'next/link'
import { Brand } from '@/components/Report'
import Icon from '@/components/Icon'
import Skein from '@/components/thread/Skein'

export default function Login({ available }: { available: boolean }) {
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    setLoading(true)

    try {
      const response = await fetch('/api/auth/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password }),
      })

      if (response.ok) {
        // Request the workspace with the new session, bypassing the cached login redirect.
        window.location.replace('/workspace' + window.location.hash)
        return
      }
      setError(
        response.status === 401
          ? 'Dieses Passwort stimmt nicht.'
          : response.status === 429
            ? 'Zu viele Versuche. Bitte später erneut versuchen.'
            : 'Anmeldung aktuell nicht verfügbar.',
      )
    } catch {
      setError('Verbindungsfehler')
    }
    setLoading(false)
  }

  return (
    <main className="signIn">
      <Skein />
      <div>
        <Brand />
        <h1>Arbeitsbereich</h1>
        {available ? (
          <>
            <p>
              Mit dem Zugangspasswort kannst du eigene DeepSearch-Läufe starten und den gemeinsamen Verlauf öffnen.
            </p>
            <form onSubmit={handleSubmit}>
              {error && (
                <p role="alert" className="metadataWarning">
                  {error}
                </p>
              )}
              <label htmlFor="password">Passwort</label>
              <div className="signInField">
                <input
                  type={showPassword ? 'text' : 'password'}
                  id="password"
                  className="field"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete="current-password"
                  required
                />
                <button
                  type="button"
                  className="iconBtn"
                  onClick={() => setShowPassword(!showPassword)}
                  aria-label={showPassword ? 'Passwort verbergen' : 'Passwort anzeigen'}
                  aria-pressed={showPassword}
                >
                  <Icon name={showPassword ? 'hide' : 'show'} />
                </button>
              </div>
              <button type="submit" disabled={loading} className="btn primary big">
                {loading ? 'Anmeldung läuft …' : 'Anmelden'} <Icon name="arrow" />
              </button>
            </form>
          </>
        ) : (
          <>
            <p>
              Die Literatursuche und die Bibliothek sind frei zugänglich. Für DeepSearch brauchst du einen
              eingerichteten Arbeitsbereich mit Zugang zu den Such- und KI-Diensten.
            </p>
            <a
              className="btn primary big"
              href="https://github.com/ChrBoebel/Abundance#quick-start"
              target="_blank"
              rel="noreferrer"
            >
              Einrichtung auf GitHub <Icon name="arrow" />
            </a>
          </>
        )}
        <Link href="/" className="textLink">
          <Icon name="back" /> Zur Literatursuche
        </Link>
      </div>
    </main>
  )
}
