/**
 * Login Page
 */
'use client'

import { useState } from 'react'
import Link from 'next/link'
import { Brand } from '@/components/Report'
import alpine from '@/components/alpine.png'
import Image from 'next/image'
import { Eye, EyeOff, ArrowRight, ArrowLeft, AlertCircle } from 'lucide-react'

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
      <Image src={alpine} alt="" priority sizes="100vw" />
      <div>
        <Brand />
        <h1 className="workspaceTitle">Arbeitsbereich</h1>
        {available ? (
          <>
            <p>
              Mit dem Zugangspasswort kannst du eigene Recherchen starten und den gemeinsamen Verlauf öffnen.
            </p>
            <form onSubmit={handleSubmit} className="space-y-4 sm:space-y-6">
              {error && (
                <div
                  role="alert"
                  className="p-4 rounded-lg flex items-center gap-3"
                  style={{ background: 'rgba(239, 68, 68, 0.1)', border: '1px solid rgba(239, 68, 68, 0.3)' }}
                >
                  <AlertCircle className="w-5 h-5 text-red-400" />
                  <span className="text-red-400 text-sm font-medium">{error}</span>
                </div>
              )}

              <div className="space-y-2">
                <label htmlFor="password" className="block text-sm font-medium opacity-80">
                  Passwort
                </label>
                <div className="relative">
                  <input
                    type={showPassword ? 'text' : 'password'}
                    id="password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Passwort eingeben..."
                    autoComplete="current-password"
                    required
                    className="w-full px-4 py-3 pr-12 rounded-lg border focus:outline-none focus:ring-2 transition"
                    style={{
                      background: 'hsl(var(--background))',
                      borderColor: 'hsl(var(--border))',
                      color: 'hsl(var(--foreground))',
                    }}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword(!showPassword)}
                    aria-label={showPassword ? 'Passwort verbergen' : 'Passwort anzeigen'}
                    aria-pressed={showPassword}
                    className="absolute right-3 top-1/2 -translate-y-1/2 p-2 rounded hover:bg-gray-700 transition"
                  >
                    {showPassword ? (
                      <EyeOff className="w-5 h-5 opacity-50" />
                    ) : (
                      <Eye className="w-5 h-5 opacity-50" />
                    )}
                  </button>
                </div>
              </div>

              <button type="submit" disabled={loading} className="reportPrimary w-full">
                {loading ? 'Anmeldung läuft…' : 'Anmelden'} <ArrowRight size={17} />
              </button>
            </form>
          </>
        ) : (
          <>
            <p>
              Die Literatursuche und die Bibliothek sind frei zugänglich. Für eigene Recherchen brauchst du einen
              eingerichteten Arbeitsbereich mit Zugang zu den Such- und KI-Diensten.
            </p>
            <a
              className="reportPrimary w-full"
              href="https://github.com/ChrBoebel/Abundance#quick-start"
              target="_blank"
              rel="noreferrer"
            >
              Einrichtung auf GitHub <ArrowRight size={17} />
            </a>
          </>
        )}
        <Link href="/" className="back">
          <ArrowLeft size={16} /> Zur Literatursuche
        </Link>
      </div>
    </main>
  )
}
