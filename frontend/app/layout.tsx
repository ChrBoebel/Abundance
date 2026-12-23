/**
 * Root Layout
 */
import { Inter, Playfair_Display } from 'next/font/google'
import { headers } from 'next/headers'
import { connection } from 'next/server'
import { Providers } from '@/components/Providers'
import './globals.css'
import './report.css'

const inter = Inter({ subsets: ['latin'], variable: '--font-inter' })
const playfairDisplay = Playfair_Display({
  subsets: ['latin'],
  variable: '--font-playfair',
  weight: ['400', '500', '600', '700'],
})

export const metadata = {
  metadataBase: new URL(process.env.APP_ORIGIN || 'http://localhost:' + (process.env.PORT || '4290')),
  title: 'Abundance — Wissenschaftliche Literatursuche',
  description: 'Wissenschaftliche Publikationen finden, Zitierungen erkunden und Studien vergleichen.',
}

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  // A per-request render lets Next.js attach the CSP nonce generated in proxy.ts
  // to its framework scripts.
  await connection()
  const nonce = (await headers()).get('x-nonce') ?? undefined

  return (
    <html lang="de" suppressHydrationWarning>
      <body className={`${playfairDisplay.variable} ${inter.variable} h-screen flex flex-col`}>
        <Providers nonce={nonce}>{children}</Providers>
      </body>
    </html>
  )
}
