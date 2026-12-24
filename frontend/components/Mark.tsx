/** The logo: a single thread lays the letter a and keeps running. */
export default function Mark({ busy = false }: { busy?: boolean }) {
  return (
    <svg className="logo" viewBox="0 0 64 64" data-busy={busy || undefined} aria-hidden="true">
      <path pathLength={1} d="M76 49H58C50 49 46 45 46 37V15V32C46 41.500 38.500 49 29 49A17 17 0 1 1 46 32" />
    </svg>
  )
}
