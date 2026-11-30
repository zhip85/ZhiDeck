import { useEffect, useRef } from 'react'

const dialogs: HTMLElement[] = []
const focusable = 'a[href], button:not(:disabled), input:not(:disabled):not([type="hidden"]), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'

export function useDialogFocus<T extends HTMLElement>(onClose: () => void) {
  const ref = useRef<T>(null)
  const closeRef = useRef(onClose)
  useEffect(() => { closeRef.current = onClose }, [onClose])

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
    dialogs.push(dialog)
    const controls = () => [...dialog.querySelectorAll<HTMLElement>(focusable)]
      .filter((element) => element.getClientRects().length > 0 && !element.closest('[inert]'))
    const focusFirst = () => (controls()[0] ?? dialog).focus()
    focusFirst()

    const keydown = (event: KeyboardEvent) => {
      if (dialogs[dialogs.length - 1] !== dialog) return
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        closeRef.current()
      } else if (event.key === 'Tab') {
        const items = controls()
        const first = items[0]
        const last = items[items.length - 1]
        if (!first || !last) {
          event.preventDefault()
          dialog.focus()
        } else if (event.shiftKey && (document.activeElement === first || !dialog.contains(document.activeElement))) {
          event.preventDefault()
          last.focus()
        } else if (!event.shiftKey && (document.activeElement === last || !dialog.contains(document.activeElement))) {
          event.preventDefault()
          first.focus()
        }
      }
    }
    const focusin = (event: FocusEvent) => {
      if (dialogs[dialogs.length - 1] === dialog && event.target instanceof Node && !dialog.contains(event.target)) focusFirst()
    }
    document.addEventListener('keydown', keydown)
    document.addEventListener('focusin', focusin)
    return () => {
      document.removeEventListener('keydown', keydown)
      document.removeEventListener('focusin', focusin)
      const index = dialogs.lastIndexOf(dialog)
      if (index >= 0) dialogs.splice(index, 1)
      if (previous?.isConnected) previous.focus()
    }
  }, [])
  return ref
}
