import { useState } from 'react'
import { apiRequest } from './api'
import type { CurrentUser } from './types'

export function useSidebarCollapsed(user: CurrentUser | null, onSaved: (id: string, value: boolean) => void) {
  const [savingUserId, setSavingUserId] = useState<string | null>(null)
  const [failure, setFailure] = useState<{ userId: string; message: string } | null>(null)
  const collapsed = user?.sidebar_collapsed ?? false
  const saving = !!user && savingUserId === user.id
  const error = failure && user && failure.userId === user.id ? failure.message : ''

  async function toggle() {
    if (!user || saving) return
    setSavingUserId(user.id)
    setFailure(null)
    try {
      const saved = await apiRequest<CurrentUser>('/api/v1/auth/me/preferences', {
        method: 'PATCH',
        body: JSON.stringify({ sidebar_collapsed: !collapsed }),
      })
      onSaved(user.id, saved.sidebar_collapsed)
    } catch (failure) {
      setFailure({ userId: user.id, message: failure instanceof Error ? failure.message : 'Failed to save preference' })
    } finally {
      setSavingUserId((current) => current === user.id ? null : current)
    }
  }

  return { collapsed, toggle, saving, error }
}
