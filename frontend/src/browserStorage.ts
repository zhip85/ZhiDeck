type PreferenceKey = 'activeTenant' | 'environments' | 'locale'

export function readPreference(key: PreferenceKey): string | null {
  const currentKey = `zhideck.${key}`
  const legacyKey = `beework.${key}`
  try {
    const current = localStorage.getItem(currentKey)
    const legacy = localStorage.getItem(legacyKey)
    if (legacy !== null) {
      try {
        if (current === null) localStorage.setItem(currentKey, legacy)
        localStorage.removeItem(legacyKey)
      } catch { /* keep the existing value if storage is full or read-only */ }
    }
    return current ?? legacy
  } catch {
    return null
  }
}

export function writePreference(key: PreferenceKey, value: string): void {
  try {
    localStorage.setItem(`zhideck.${key}`, value)
    localStorage.removeItem(`beework.${key}`)
  } catch { /* private mode */ }
}
