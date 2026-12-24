'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { PublicReport } from './Report'
import SiteHeader from './scholar/SiteHeader'
import Icon from './Icon'
import { publicReportFromUnknown } from '@/lib/research-records'
import type { PublicResearchReport } from '@/lib/types'

export default function SharedReportView({ token }: { token: string }) {
  const [report, setReport] = useState<PublicResearchReport | null>(null)
  const [status, setStatus] = useState('Lade geteilten Bericht…')

  useEffect(() => {
    const controller = new AbortController()
    const load = async () => {
      try {
        const response = await fetch(`/api/shared/${encodeURIComponent(token)}`, {
          cache: 'no-store',
          signal: controller.signal,
        })
        const payload = (await response.json()) as { report?: unknown }
        const parsed = publicReportFromUnknown(payload.report)
        if (!response.ok || !parsed) throw new Error('not found')
        setReport(parsed)
        setStatus('')
      } catch (error) {
        if (error instanceof Error && error.name === 'AbortError') return
        setStatus('Diese Freigabe ist ungültig, nicht mehr verfügbar oder der Dienst ist offline.')
      }
    }
    void load()
    return () => controller.abort()
  }, [token])

  if (report) return <PublicReport report={report} />
  return (
    <div className="page">
      <SiteHeader workspace />
      <main className="blank">
        <h1>Geteilte Analyse</h1>
        <p role="status">{status}</p>
        <Link className="btn" href="/">
          <Icon name="search" />
          Literatursuche öffnen
        </Link>
      </main>
    </div>
  )
}
