import { useEffect, useRef, type ReactNode } from 'react'
import Icon from '../Icon'

export function Modal({
  title,
  children,
  close,
  back,
  wide,
}: {
  title: string
  children: ReactNode
  close: () => void
  back?: () => void
  wide?: boolean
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
      className={'sheet' + (wide ? ' sheetWide' : '')}
      aria-label={title}
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close()
      }}
    >
      <div>
        <header>
          {back && (
            <button className="iconBtn" aria-label="Zur vorherigen Publikation" onClick={back}>
              <Icon name="back" />
            </button>
          )}
          <h2>{title}</h2>
          <button className="iconBtn" aria-label="Schließen" onClick={close}>
            <Icon name="close" />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  )
}
