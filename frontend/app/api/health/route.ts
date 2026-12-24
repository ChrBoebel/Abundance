/** Health check for the frontend and its research backend dependency. */
import { NextResponse } from 'next/server'

const BACKEND_URL = process.env.RESEARCH_BACKEND_URL || 'http://127.0.0.1:8000'

// Forward known values only. Corpus paths and other settings stay on the server.
function retrieval({
  retrieval_mode: mode,
  corpus_kind: corpus,
  rag_embeddings: embeddings,
}: Record<string, unknown>) {
  if (mode === 'web') return { retrieval_mode: mode }
  if ((mode === 'local' || mode === 'hybrid') && (corpus === 'sample' || corpus === 'configured'))
    return {
      retrieval_mode: mode,
      corpus_kind: corpus,
      ...(embeddings === 'local' || embeddings === 'openrouter' ? { rag_embeddings: embeddings } : {}),
    }
  return {}
}

export async function GET() {
  // Only an explicitly catalog-only installation should probe the public index.
  // Never substitute the bundled sample for a failed dependency in monitoring.
  const catalog = process.env.ABUNDANCE_CATALOG_ONLY === '1'
  const path = catalog ? '/api/v1/scholar/stats' : '/ready'
  try {
    const response = await fetch(new URL(path, BACKEND_URL), {
      cache: 'no-store',
      signal: AbortSignal.timeout(3000),
    })
    if (!response.ok) throw new Error(`Backend returned ${response.status}`)
    const backend = await response.json()
    const ready = catalog
      ? Number.isSafeInteger(backend.size) && backend.size > 0
      : backend.status === 'ready'
    if (!ready) throw new Error('Backend is not ready')
    return NextResponse.json({
      status: 'healthy',
      frontend: 'healthy',
      backend: 'healthy',
      ...(catalog
        ? { service: 'catalog', works: backend.size }
        : { backendVersion: backend.version, ...retrieval(backend) }),
      timestamp: new Date().toISOString(),
    })
  } catch {
    return NextResponse.json(
      {
        status: 'degraded',
        frontend: 'healthy',
        backend: 'unavailable',
        timestamp: new Date().toISOString(),
      },
      { status: 503 },
    )
  }
}
