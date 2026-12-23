import { useEffect, useRef, type ReactNode } from 'react'
import { ArrowLeft, X } from 'lucide-react'

export function Modal({
  title,
  children,
  close,
  back,
}: {
  title: string
  children: ReactNode
  close: () => void
  back?: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  return (
    <dialog
      ref={ref}
      className="sModal"
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close()
      }}
    >
      <div>
        <header>
          {back && (
            <button aria-label="Zur vorherigen Publikation" onClick={back}>
              <ArrowLeft size={20} />
            </button>
          )}
          <h2>{title}</h2>
          <button aria-label="Schließen" onClick={close}>
            <X size={20} />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  )
}
