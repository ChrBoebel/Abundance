/**
 * Client-side providers wrapper
 */
'use client'

import { ThemeProvider } from 'next-themes'
import Lively from './Lively'

export function Providers({ children, nonce }: { children: React.ReactNode; nonce?: string }) {
  return (
    <ThemeProvider attribute="class" defaultTheme="light" enableSystem={false} nonce={nonce}>
      {children}
      <Lively />
    </ThemeProvider>
  )
}
