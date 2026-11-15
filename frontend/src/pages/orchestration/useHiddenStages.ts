import { useEffect, useState } from 'react'
import { apiRequest } from '../../api'
import type { Stage } from './types'

/**
 * Stages that have nothing to configure yet. Component orchestration only matters once the workspace has defined
 * components (Channels → Components), so until then the stage stays out of the menu instead of confusing people.
 */
export function useHiddenStages(tenantId: string): Stage[] {
  const [hasComponents, setHasComponents] = useState(false)
  useEffect(() => {
    let active = true
    apiRequest<{ items: unknown[] }>('/api/v1/components', {}, tenantId, true)
      .then((result) => { if (active) setHasComponents(result.items.length > 0) })
      .catch(() => { if (active) setHasComponents(false) })
    return () => { active = false }
  }, [tenantId])
  return hasComponents ? [] : ['components']
}
