export type LanguagePreferenceSnapshot = Readonly<{ saving: boolean; error: string }>

let snapshot: LanguagePreferenceSnapshot = { saving: false, error: '' }
let requestGeneration = 0
const listeners = new Set<() => void>()

export function subscribeToLanguagePreferenceState(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

export function getLanguagePreferenceSnapshot() {
  return snapshot
}

function update(next: LanguagePreferenceSnapshot) {
  snapshot = next
  listeners.forEach((listener) => listener())
}

export function beginLanguagePreferenceRequest() {
  if (snapshot.saving) return null
  const generation = requestGeneration
  update({ saving: true, error: '' })
  return generation
}

export function failLanguagePreferenceRequest(generation: number, error: string) {
  if (generation === requestGeneration) update({ ...snapshot, error })
}

export function finishLanguagePreferenceRequest(generation: number) {
  if (generation === requestGeneration) update({ ...snapshot, saving: false })
}

export function resetLanguagePreferenceState() {
  requestGeneration += 1
  update({ saving: false, error: '' })
}
