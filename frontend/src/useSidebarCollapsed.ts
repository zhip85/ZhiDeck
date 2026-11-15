import { useCallback, useState } from 'react'

const KEY = 'beework.sidebar.collapsed'

function read(): boolean {
  try {
    return window.localStorage.getItem(KEY) === '1'
  } catch {
    return false
  }
}

/** Whether the left menu is collapsed to icons. Remembered per browser; works without storage. */
export function useSidebarCollapsed(): [boolean, () => void] {
  const [collapsed, setCollapsed] = useState(read)
  const toggle = useCallback(() => {
    setCollapsed((current) => {
      const next = !current
      try {
        window.localStorage.setItem(KEY, next ? '1' : '0')
      } catch {
        /* storage unavailable: the choice just lasts for this page view */
      }
      return next
    })
  }, [])
  return [collapsed, toggle]
}
