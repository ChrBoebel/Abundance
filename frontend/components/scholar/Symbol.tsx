const paths = {
  discover: 'M12 2a10 10 0 1 1 0 20 10 10 0 1 1 0-20ZM16.7 7.3l-3.1 6.3-6.3 3.1 3.1-6.3z',
  library: 'M3 4v16M7 4v16M11 7v13M15 5l3-1 4 15-3 1z',
  watch: 'M4 17q2-3 2-8a6 6 0 0 1 12 0q0 5 2 8zM10 20q2 3 4 0M12 2V1',
  analysis: 'M3 6q5-2 9 2 4-4 9-2v13q-5-2-9 2-4-4-9-2zM12 9v11M12 2v3M5 1l2 2M19 1l-2 2',
  network: 'M6 4a2 2 0 1 0 0 .1M22 8a2 2 0 1 0 0 .1M15 19a3 3 0 1 0 0 .1M6 5l12 3M5 6l6 10m7-6-4 6',
}
export function Symbol({ name }: { name: keyof typeof paths }) {
  return (
    <svg
      width="19"
      height="19"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinejoin="round"
      strokeLinecap="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  )
}
