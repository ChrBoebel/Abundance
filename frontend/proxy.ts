/** Apply an optimistic session check before protected routes are rendered. */
import { NextResponse } from 'next/server'
import type { NextRequest } from 'next/server'
import { getIronSession } from 'iron-session'
import type { SessionData } from './lib/types'
import { getSessionOptions, workspaceConfigured } from './lib/session'
import { isHttpLoopback } from './lib/request-security'

function buildContentSecurityPolicy(nonce: string): string {
  const isDevelopment = process.env.NODE_ENV === 'development'
  return [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${isDevelopment ? " 'unsafe-eval'" : ''}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    "connect-src 'self' https://api.crossref.org",
    "worker-src 'self' blob:",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    ...(isDevelopment || isHttpLoopback(process.env.APP_ORIGIN) ? [] : ['upgrade-insecure-requests']),
  ].join('; ')
}

function secureResponse(response: NextResponse, policy: string): NextResponse {
  response.headers.set('Content-Security-Policy', policy)
  return response
}

export async function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.randomUUID()).toString('base64')
  const policy = buildContentSecurityPolicy(nonce)
  const requestHeaders = new Headers(request.headers)
  requestHeaders.set('x-nonce', nonce)
  requestHeaders.set('Content-Security-Policy', policy)

  const response = NextResponse.next({
    request: { headers: requestHeaders },
  })

  const publicPaths = new Set([
    '/',
    '/icon.svg',
    '/analyse',
    '/deepsearch',
    '/lesepfad',
    '/api/scholar',
    '/opengraph-image.png',
    '/login',
    '/api/auth/login',
    '/api/health',
  ])
  const isSharedCapability =
    request.nextUrl.pathname.startsWith('/shared/') || request.nextUrl.pathname.startsWith('/api/shared/')
  const isPublicPath = publicPaths.has(request.nextUrl.pathname) || isSharedCapability

  if (isSharedCapability) {
    response.headers.set('Referrer-Policy', 'no-referrer')
    response.headers.set('X-Robots-Tag', 'noindex, nofollow')
  }
  if (isPublicPath) {
    return secureResponse(response, policy)
  }

  const session = workspaceConfigured()
    ? await getIronSession<SessionData>(request, response, getSessionOptions())
    : null

  if (!session?.authenticated) {
    if (request.nextUrl.pathname.startsWith('/api/')) {
      return secureResponse(NextResponse.json({ error: 'Unauthorized' }, { status: 401 }), policy)
    }
    return secureResponse(NextResponse.redirect(new URL('/login', request.url)), policy)
  }

  return secureResponse(response, policy)
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico|abundance-mark.svg).*)'],
}
