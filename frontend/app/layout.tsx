/**
 * Root Layout
 */
import { Geist, Source_Serif_4 } from 'next/font/google'
import { headers } from 'next/headers'
import { connection } from 'next/server'
import { Providers } from '@/components/Providers'
import './globals.css'
import './report.css'
import '@/components/deepsearch/run.css'

// The tool speaks in a grotesque, the literature in a serif: a title is always
// recognisable as text from a publication.
const geist = Geist({ subsets: ['latin', 'latin-ext'], variable: '--font-geist' })
const serif = Source_Serif_4({ subsets: ['latin', 'latin-ext'], variable: '--font-source' })

export const metadata = {
  metadataBase: new URL(process.env.APP_ORIGIN || 'http://localhost:' + (process.env.PORT || '4290')),
  title: 'Abundance · Wissenschaftliche Literatursuche',
  description: 'Wissenschaftliche Publikationen finden, Zitierungen erkunden und Studien vergleichen.',
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // A per-request render lets Next.js attach the CSP nonce generated in proxy.ts
  // to its framework scripts.
  await connection()
  const nonce = (await headers()).get('x-nonce') ?? undefined

  return (
    <html lang="de" className={`${geist.variable} ${serif.variable}`} suppressHydrationWarning>
      <body className="h-screen flex flex-col">
        <Providers nonce={nonce}>{children}</Providers>
      </body>
    </html>
  )
}
