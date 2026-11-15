import { useEffect, useRef } from 'react'

/**
 * The menu area of a sidebar scrolls when the window is short. This marks it (`data-more`) while there is more below, so a fade can say so,
 * and brings the current page's item into view when the page changes, so the active entry is never the half-cut one.
 */
export function useSidebarScroll(pathname: string) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const element = ref.current
    if (!element) return
    const update = () => { element.dataset.more = element.scrollTop + element.clientHeight < element.scrollHeight - 4 ? 'true' : 'false' }
    update()
    element.addEventListener('scroll', update, { passive: true })
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(update)
    observer?.observe(element)
    window.addEventListener('resize', update)
    return () => { element.removeEventListener('scroll', update); observer?.disconnect(); window.removeEventListener('resize', update) }
  }, [])
  useEffect(() => {
    const element = ref.current
    const active = element?.querySelector<HTMLElement>('.nav-link.active')
    if (!element || !active) return
    const item = active.getBoundingClientRect()
    const box = element.getBoundingClientRect()
    if (item.bottom > box.bottom - 8) element.scrollTop += item.bottom - box.bottom + 24
    else if (item.top < box.top + 8) element.scrollTop -= box.top - item.top + 24
  }, [pathname])
  return ref
}
