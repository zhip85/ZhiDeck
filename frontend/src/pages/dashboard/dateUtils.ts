import type { RangePreset } from './types'

export function delta(current: number | null | undefined, previous: number | null | undefined) {
  if (current === null || current === undefined || previous === null || previous === undefined || previous === 0 || !Number.isFinite(current) || !Number.isFinite(previous)) return null
  return ((current - previous) / Math.abs(previous)) * 100
}

export function localDateInTimezone(timezone: string, value = new Date()): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(value)
  const part = (type: string) => parts.find((item) => item.type === type)?.value ?? ''
  return `${part('year')}-${part('month')}-${part('day')}`
}

export function shiftDate(value: string, amount: number): string {
  const date = new Date(`${value}T12:00:00Z`)
  date.setUTCDate(date.getUTCDate() + amount)
  return date.toISOString().slice(0, 10)
}

export function rangeForPreset(preset: RangePreset, timezone: string): [string, string] {
  const end = localDateInTimezone(timezone)
  const days = preset === 'today' ? 1 : preset === '7d' ? 7 : preset === '90d' ? 90 : 30
  return [shiftDate(end, -(days - 1)), end]
}

export function filterQuery(
  startDate: string,
  endDate: string,
  organizationId: string,
  assistantId: string,
): string {
  const params = new URLSearchParams({ start_date: startDate, end_date: endDate })
  if (organizationId) params.set('organization_id', organizationId)
  if (assistantId) params.set('assistant_id', assistantId)
  return params.toString()
}
