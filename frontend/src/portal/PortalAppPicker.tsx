import { useEffect, useMemo, useRef, useState } from 'react'
import { BookOpen, BriefcaseBusiness, ChevronDown, Layers3, LayoutGrid, Search, Wrench, Workflow } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import type { PortalAppEntry, PortalResourceEntry } from './portalTypes'

type PickerItem = {
  key: string
  id: string
  name: string
  description: string
  group: string
  appId: string | null
  resourceName?: string
}

const GROUP_ORDER = ['agent', 'kb', 'skill', 'flow', 'tool', 'other']

function groupOf(kind: string) {
  if (kind === 'kb') return 'kb'
  if (kind === 'agent') return 'agent'
  if (kind === 'skill') return 'skill'
  if (kind === 'dify_chatflow' || kind === 'dify_workflow') return 'flow'
  if (kind === 'mcp_tool' || kind === 'api_tool') return 'tool'
  return 'other'
}

/** The composer's app chooser: apps plus the KB / skill / chatflow resources of the enterprise agent. */
export default function PortalAppPicker({ apps, resources, value, hasDefaultAgent, disabled, onChange, onResourceSelect }: {
  apps: PortalAppEntry[]
  resources: PortalResourceEntry[]
  value: string
  hasDefaultAgent: boolean
  disabled?: boolean
  onChange: (appId: string) => void
  onResourceSelect: (name: string) => void
}) {
  const { t } = useTranslation('portalApp')
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const ref = useRef<HTMLDivElement>(null)
  const selected = apps.find((app) => app.id === value)

  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => { if (!ref.current?.contains(event.target as Node)) setOpen(false) }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', close)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  const items = useMemo(() => {
    const result: PickerItem[] = []
    const seen = new Set<string>()
    for (const app of apps) {
      result.push({ key: `app:${app.id}`, id: app.id, name: app.name, description: app.description, group: 'agent', appId: app.id })
      seen.add(app.id)
    }
    // Sub-agent resources point at a portal app; do not list the same thing twice.
    for (const resource of resources) {
      const key = resource.kind === 'agent' ? resource.app_id || resource.id : resource.id
      if (seen.has(key)) continue
      seen.add(key)
      result.push({
        key: `resource:${resource.id}`, id: key, name: resource.name,
        description: resource.description, group: resource.kind === 'agent' ? 'agent' : groupOf(resource.kind),
        appId: resource.app_id, resourceName: resource.kind === 'agent' ? undefined : resource.name,
      })
    }
    return result
  }, [apps, resources])

  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const matched = items.filter((item) => !needle || `${item.name}\n${item.description}\n${t(`home.groups.${item.group}`)}`.toLowerCase().includes(needle))
    return GROUP_ORDER
      .map((group) => ({ group, items: matched.filter((item) => item.group === group) }))
      .filter((entry) => entry.items.length > 0)
  }, [items, query, t])

  function choose(item: PickerItem) {
    setQuery('')
    setOpen(false)
    if (item.resourceName) onResourceSelect(item.resourceName)
    else if (item.appId) onChange(item.appId)
  }

  function iconFor(group: string) {
    if (group === 'kb') return BookOpen
    if (group === 'skill') return Layers3
    if (group === 'flow') return Workflow
    if (group === 'tool') return Wrench
    if (group === 'agent') return BriefcaseBusiness
    return LayoutGrid
  }

  return (
    <div className="portal-app-picker-wrap" ref={ref}>
      {open && (
        <div className="portal-app-popover">
          <label className="portal-app-search">
            <Search size={15} aria-hidden="true" />
            <input
              aria-label={t('home.searchApps')}
              autoFocus
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Enter') event.preventDefault() }}
              placeholder={t('home.searchApps')}
              value={query}
            />
          </label>
          <div className="portal-app-popover-list">
            {groups.length === 0 && <p className="portal-hint">{t('library.noMatch')}</p>}
            {groups.map((entry) => {
              const Icon = iconFor(entry.group)
              return (
                <section key={entry.group}>
                  <h3>{t(`home.groups.${entry.group}`)}</h3>
                  {entry.items.map((item) => (
                    <button
                      className={`portal-app-option${!item.resourceName && item.id === value ? ' selected' : ''}`}
                      key={item.key}
                      onClick={() => choose(item)}
                      type="button"
                    >
                      <span className="portal-app-option-icon"><Icon size={15} aria-hidden="true" /></span>
                      <span className="portal-app-option-copy"><strong>{item.name}</strong><small>{item.description}</small></span>
                    </button>
                  ))}
                </section>
              )
            })}
          </div>
          {hasDefaultAgent && value && <div className="portal-app-popover-foot"><button onClick={() => { onChange(''); setOpen(false) }} type="button">{t('home.useDefault')}</button></div>}
        </div>
      )}
      <button
        aria-expanded={open}
        aria-haspopup="dialog"
        className="portal-app-picker"
        disabled={disabled}
        onClick={() => setOpen((current) => !current)}
        title={t('home.chooseApp')}
        type="button"
      >
        <LayoutGrid size={14} aria-hidden="true" />
        <span>{selected?.name ?? t('home.chooseApp')}</span>
        <ChevronDown size={13} aria-hidden="true" />
      </button>
    </div>
  )
}
