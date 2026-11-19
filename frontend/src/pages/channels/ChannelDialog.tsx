import { useEffect, useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { Check, X } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import type { TenantEnvironmentName } from '../../types'
import { ChannelPreview } from './ChannelPreview'

export type ChannelStatus = 'draft' | 'active' | 'error' | 'disabled'
export type ConnectionParam = { key: string; label: string; kind: 'text' | 'secret' | 'origins' | 'generated'; required: boolean; placeholder?: string }
export type ChannelType = {
  code: string
  name: string
  version: string
  enabled: boolean
  available: boolean
  unavailable_reason: 'disabled' | 'plan' | null
  connection_params: ConnectionParam[]
  capabilities: string[]
  default_experience: Record<string, unknown>
}

export type Channel = {
  id: string
  type: string
  type_name: string
  type_enabled: boolean
  name: string
  assistant_id: string
  assistant_name: string | null
  environment: TenantEnvironmentName
  allowed_origins: string[]
  config: Record<string, string>
  component_ids: string[]
  published_components: { id: string; name_zh: string; trigger_tag: string; version: string; mode: string }[]
  secret_masks: Record<string, string>
  experience: Record<string, string | number | boolean>
  effective_experience: Record<string, string | number | boolean>
  experience_sources: Record<string, string>
  status: ChannelStatus
  health_error: string | null
  site_key: string
  published_version: string
  has_unpublished_changes: boolean
  pending_approval_id: string | null
  row_version: number
  embed_code: string | null
  integration: { kind: string; code: string; embed?: string } | null
}

type PickItem = { id: string; name_zh: string; trigger_tag: string; version: string; type: string; compatibility: Record<string, string> }

export type AssistantOption = { id: string; name: string }

const THEMES = ['light', 'dark', 'auto'] as const
const RADII = [0, 8, 12, 16] as const
const ENTRIES: Record<string, readonly string[]> = {
  website: ['bottom-right', 'bottom-left'], h5: ['fullscreen', 'drawer'], whatsapp: ['conversation'], wechat: ['official-account'], 'open-api': ['endpoint'],
}
const SWITCHES = ['quick_replies', 'cards', 'tables', 'forms', 'streaming', 'show_sources'] as const
const OWN_KEYS = ['primary_color', 'assistant_name', 'welcome']  // edited in the main fields; everything else is under “more”

/** The channel wizard (T-041, CHN-010/011): step 1 basics and connection, step 2 components and quick experience, with a live preview. */
export function ChannelDialog({
  channel,
  assistants,
  presetAssistantId,
  startStep = 1,
  environments,
  tenantId,
  onClose,
  onSaved,
}: {
  channel: Channel | null
  assistants: AssistantOption[]
  presetAssistantId?: string
  startStep?: 1 | 2  // 2 opens straight on the components and experience step (a deep link from the agent's orchestration page)
  environments: TenantEnvironmentName[]
  tenantId: string
  onClose: () => void
  onSaved: () => void
}) {
  const { t } = useTranslation('channels')
  const [types, setTypes] = useState<ChannelType[]>([])
  const [step, setStep] = useState<1 | 2>(startStep)
  const [type, setType] = useState(channel?.type ?? 'website')
  const [name, setName] = useState(channel?.name ?? '')
  const [assistantId, setAssistantId] = useState(channel?.assistant_id ?? presetAssistantId ?? assistants[0]?.id ?? '')
  const [environment, setEnvironment] = useState<TenantEnvironmentName>(channel?.environment ?? 'production')
  const [config, setConfig] = useState<Record<string, string>>(channel?.config ?? {})
  const [secrets, setSecrets] = useState<Record<string, string>>({})
  const [origins, setOrigins] = useState((channel?.allowed_origins ?? []).join('\n'))
  const [color, setColor] = useState(String(channel?.experience.primary_color ?? ''))
  const [assistantName, setAssistantName] = useState(String(channel?.experience.assistant_name ?? ''))
  const [welcome, setWelcome] = useState(String(channel?.experience.welcome ?? ''))
  // The rest of the channel's own experience overrides (theme, radius, entry, switches). Kept as they are unless changed here, so editing never drops them.
  const [extra, setExtra] = useState<Record<string, string | number | boolean>>(() => Object.fromEntries(Object.entries(channel?.experience ?? {}).filter(([key]) => !OWN_KEYS.includes(key))))
  const [picks, setPicks] = useState<PickItem[]>([])
  const [picked, setPicked] = useState<string[] | null>(channel ? channel.component_ids : null)
  const [componentsOff, setComponentsOff] = useState(false)
  const [sourceInheritance, setSourceInheritance] = useState<{ key: string; value: boolean } | null>(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const locked = channel !== null && channel.status !== 'draft' ? true : (channel?.published_version ?? '—') !== '—'

  useEffect(() => {
    let active = true
    apiRequest<{ items: ChannelType[] }>('/api/v1/channel-types', {}, tenantId)
      .then((result) => active && setTypes(result.items))
      .catch(() => active && setTypes([]))
    return () => { active = false }
  }, [tenantId])

  useEffect(() => {
    let active = true
    apiRequest<{ items: PickItem[] }>(`/api/v1/components?selectable=true&channel_type=${encodeURIComponent(type)}`, {}, tenantId)
      .then((result) => {
        if (!active) return
        setPicks(result.items)
        setPicked((chosen) => (chosen === null ? result.items.map((item) => item.id) : chosen.filter((id) => result.items.some((item) => item.id === id))))  // a new channel starts with everything selected (CHN-011)
      })
      .catch(() => active && setPicks([]))
    return () => { active = false }
  }, [tenantId, type])

  // Components only reach the model when the agent's component orchestration is on: say so instead of letting the choice do nothing.
  useEffect(() => {
    if (!assistantId || (picked ?? []).length === 0) return
    let active = true
    apiRequest<{ oc: { components?: { enabled?: boolean } } }>(`/api/v1/assistants/${assistantId}/oc`, {}, tenantId, true)
      .then((result) => { if (active) setComponentsOff(!(result.oc.components?.enabled ?? false)) })
      .catch(() => { if (active) setComponentsOff(false) })
    return () => { active = false }
  }, [assistantId, picked, tenantId])

  useEffect(() => {
    let active = true
    const platformDefault = types.find((item) => item.code === type)?.default_experience.show_sources === true
    if (!assistantId) return () => { active = false }
    const inheritanceKey = `${type}:${assistantId}:${channel?.id ?? ''}`
    const params = new URLSearchParams()
    if (channel && channel.type === type && channel.assistant_id === assistantId) params.set('channel_id', channel.id)
    else params.set('assistant_id', assistantId)
    apiRequest<{ layers: Record<'platform' | 'tenant' | 'assistant' | 'instance', Record<string, unknown>> }>(`/api/v1/experience/${type}?${params}`, {}, tenantId)
      .then((view) => {
        if (!active) return
        let inherited = false
        for (const level of ['platform', 'tenant', 'assistant'] as const) {
          if (typeof view.layers[level].show_sources === 'boolean') inherited = view.layers[level].show_sources as boolean
        }
        setSourceInheritance({ key: inheritanceKey, value: inherited })
      })
      .catch(() => { if (active) setSourceInheritance({ key: inheritanceKey, value: platformDefault }) })
    return () => { active = false }
  }, [assistantId, channel, tenantId, type, types])

  const current = types.find((item) => item.code === type)
  const params = current?.connection_params ?? []
  const defaults = current?.default_experience ?? {}
  const shownColor = color || (typeof defaults.primary_color === 'string' ? defaults.primary_color : '#6558d9')
  const shownWelcome = welcome || (typeof defaults.welcome === 'string' ? defaults.welcome : t('preview.defaultWelcome'))
  const inheritanceKey = `${type}:${assistantId}:${channel?.id ?? ''}`
  const inheritedSources = sourceInheritance?.key === inheritanceKey ? sourceInheritance.value : defaults.show_sources === true
  const shownSources = typeof extra.show_sources === 'boolean' ? extra.show_sources : inheritedSources
  const stored = useMemo(() => channel?.secret_masks ?? {}, [channel])

  function switchType(next: string) {
    if (next === type) return
    setType(next)
    setConfig({})
    setSecrets({})
    setOrigins('')
    setColor('')
    setPicked(null)
    setWelcome('')  // CHN-010: switching type resets the type's own settings
    setExtra({})
  }

  function setExtraValue(key: string, value: string | number | boolean) {
    setExtra((current) => {
      const next = { ...current }
      if (value === '') delete next[key]
      else next[key] = value
      return next
    })
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (step === 1) { setStep(2); return }
    setSaving(true)
    setError('')
    try {
      await apiRequest(channel ? `/api/v1/channels/${channel.id}` : '/api/v1/channels', {
        method: channel ? 'PUT' : 'POST',
        body: JSON.stringify({
          type, name, assistant_id: assistantId, environment, config, secrets, component_ids: picked ?? [],
          allowed_origins: params.some((p) => p.kind === 'origins') ? origins.split('\n').map((line) => line.trim()).filter(Boolean) : [],
          experience: { ...extra, primary_color: color, assistant_name: assistantName, welcome },
          row_version: channel?.row_version,
        }),
      }, tenantId)
      onSaved()
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : t('saveFailed'))
      setSaving(false)
    }
  }

  return (
    <div className="modal-backdrop confirm-backdrop" role="presentation" onClick={onClose}>
      <form aria-labelledby="channel-title" aria-modal="true" className="create-modal channel-dialog channel-wizard" onClick={(event) => event.stopPropagation()} onSubmit={(event) => void submit(event)} role="dialog">
        <button aria-label={t('close')} className="modal-close" onClick={onClose} type="button"><X size={18} /></button>
        <h2 id="channel-title">{channel ? t('dialog.edit') : t('dialog.create')}</h2>
        <ol className="channel-steps" aria-label={t('wizard.steps')}>
          {([1, 2] as const).map((value) => (
            <li className={step === value ? 'current' : ''} key={value}>
              <button disabled={value === 2 && !name.trim()} onClick={() => setStep(value)} type="button">
                {step > value ? <Check size={12} /> : value} {t(`wizard.step${value}`)}
              </button>
            </li>
          ))}
        </ol>
        <div className="channel-wizard-body">
          <div className="channel-wizard-form">
            {step === 1 && (
              <>
                <label>{t('fields.name')}<input autoFocus maxLength={50} onChange={(event) => setName(event.target.value)} placeholder={t('fields.namePlaceholder')} required value={name} /></label>
                <label>{t('fields.type')}
                  <select disabled={locked} onChange={(event) => switchType(event.target.value)} value={type}>
                    {(types.length ? types : [{ code: type, name: type, available: true } as ChannelType]).map((item) => (
                      <option disabled={!item.available && item.code !== channel?.type} key={item.code} value={item.code}>
                        {item.name}{!item.available && item.unavailable_reason ? `（${t(`unavailable.${item.unavailable_reason}`)}）` : ''}
                      </option>
                    ))}
                  </select>
                  <small>{locked ? t('fields.typeLocked') : current ? current.capabilities.join(' · ') : ''}</small>
                </label>
                <label>{t('fields.assistant')}
                  <select onChange={(event) => setAssistantId(event.target.value)} required value={assistantId}>
                    {assistants.map((assistant) => <option key={assistant.id} value={assistant.id}>{assistant.name}</option>)}
                  </select>
                  <small>{t('fields.assistantHint')}</small>
                </label>
                <label>{t('fields.environment')}
                  <select onChange={(event) => setEnvironment(event.target.value as TenantEnvironmentName)} value={environment}>
                    {environments.map((item) => <option key={item} value={item}>{t(`environments.${item}`)}</option>)}
                  </select>
                  <small>{t('fields.environmentHint')}</small>
                </label>
                <fieldset className="channel-connection">
                  <legend>{t('fields.connection')}</legend>
                  {params.map((param) => {
                    if (param.kind === 'origins') {
                      return (
                        <label key={param.key}>{t('fields.origins')}
                          <textarea onChange={(event) => setOrigins(event.target.value)} placeholder="https://www.example.com" rows={3} value={origins} />
                          <small>{t('fields.originsHint')}</small>
                        </label>
                      )
                    }
                    if (param.kind === 'generated') {
                      return <p className="wizard-muted" key={param.key}><strong>{param.label}</strong> {t('fields.generated')}</p>
                    }
                    if (param.kind === 'secret') {
                      return (
                        <label key={param.key}>{param.label}{param.required && ' *'}
                          <input autoComplete="off" onChange={(event) => setSecrets({ ...secrets, [param.key]: event.target.value })} placeholder={stored[param.key] ?? ''} type="password" value={secrets[param.key] ?? ''} />
                          <small>{stored[param.key] ? t('fields.secretKeep') : t('fields.secretHint')}</small>
                        </label>
                      )
                    }
                    return (
                      <label key={param.key}>{param.label}{param.required && ' *'}
                        <input maxLength={200} onChange={(event) => setConfig({ ...config, [param.key]: event.target.value })} placeholder={param.placeholder ?? ''} value={config[param.key] ?? ''} />
                      </label>
                    )
                  })}
                </fieldset>
              </>
            )}
            {step === 2 && (
              <>
                <section className="channel-components">
                  <h3>{t('wizard.componentsTitle', { selected: (picked ?? []).length, total: picks.length })}</h3>
                  <p className="wizard-muted">{t('wizard.componentsHint')}</p>
                  {picks.length === 0 && <p className="wizard-muted">{t('wizard.componentsNone')}</p>}
                  {componentsOff && (picked ?? []).length > 0 && <p className="notice-warn" role="note">{t('wizard.componentsOff')} <Link to={`/assistants/${assistantId}/oc/components`}>{t('wizard.componentsOffLink')}</Link></p>}
                  <div className="component-pick">
                    {picks.map((item) => (
                      <label key={item.id}>
                        <input checked={(picked ?? []).includes(item.id)} onChange={(event) => setPicked((chosen) => (event.target.checked ? [...(chosen ?? []), item.id] : (chosen ?? []).filter((id) => id !== item.id)))} type="checkbox" />
                        <span>{item.name_zh}</span>
                        <small>{item.type} · {item.compatibility[type] ?? 'off'} · v{item.version}</small>
                      </label>
                    ))}
                  </div>
                </section>
                <div className="channel-experience">
                  <label>{t('fields.color')}
                    <span className="color-row"><input onChange={(event) => setColor(event.target.value)} type="color" value={shownColor} /><input maxLength={7} onChange={(event) => setColor(event.target.value)} placeholder={shownColor} value={color} /></span>
                  </label>
                  <label>{t('fields.assistantName')}<input maxLength={50} onChange={(event) => setAssistantName(event.target.value)} placeholder={t('fields.inherit')} value={assistantName} /></label>
                </div>
                <label>{t('fields.welcome')}<textarea maxLength={500} onChange={(event) => setWelcome(event.target.value)} placeholder={t('fields.inherit')} rows={2} value={welcome} /></label>
                <details className="channel-more">
                  <summary>{t('wizard.more.title')}</summary>
                  <p className="wizard-muted">{t('wizard.more.hint')}</p>
                  <div className="channel-more-grid">
                    {type !== 'open-api' && (
                      <>
                        <label>{t('experience.fields.theme')}
                          <select onChange={(event) => setExtraValue('theme', event.target.value)} value={String(extra.theme ?? '')}>
                            <option value="">{t('wizard.more.inherit')}</option>
                            {THEMES.map((value) => <option key={value} value={value}>{t(`wizard.more.themes.${value}`)}</option>)}
                          </select>
                        </label>
                        <label>{t('experience.fields.radius')}
                          <select onChange={(event) => setExtraValue('radius', event.target.value === '' ? '' : Number(event.target.value))} value={String(extra.radius ?? '')}>
                            <option value="">{t('wizard.more.inherit')}</option>
                            {RADII.map((value) => <option key={value} value={value}>{value}px</option>)}
                          </select>
                        </label>
                        {(ENTRIES[type] ?? []).length > 1 && (
                          <label>{t('experience.fields.entry')}
                            <select onChange={(event) => setExtraValue('entry', event.target.value)} value={String(extra.entry ?? '')}>
                              <option value="">{t('wizard.more.inherit')}</option>
                              {(ENTRIES[type] ?? []).map((value) => <option key={value} value={value}>{t(`wizard.more.entries.${value}`, { defaultValue: value })}</option>)}
                            </select>
                          </label>
                        )}
                      </>
                    )}
                    {SWITCHES.map((key) => (
                      <label key={key}>{t(`experience.fields.${key}`)}
                        <select onChange={(event) => setExtraValue(key, event.target.value === '' ? '' : event.target.value === 'on')} value={extra[key] === undefined ? '' : extra[key] ? 'on' : 'off'}>
                          <option value="">{t('wizard.more.inherit')}</option>
                          <option value="on">{t('wizard.more.on')}</option>
                          <option value="off">{t('wizard.more.off')}</option>
                        </select>
                      </label>
                    ))}
                  </div>
                </details>
              </>
            )}
          </div>
          <aside aria-label={t('preview.title', { type: current?.name ?? type })} className="channel-preview">
            <strong>{t('preview.title', { type: current?.name ?? type })}</strong>
            {type === 'open-api' ? (
              <pre>{JSON.stringify({ message: '…', citations: shownSources ? [] : undefined, widgets: [], quick_replies: [], stream: true }, null, 2)}</pre>
            ) : (
              <>
                <ChannelPreview
                  color={shownColor}
                  dark={extra.theme === 'dark'}
                  entry={typeof extra.entry === 'string' ? extra.entry : undefined}
                  radius={typeof extra.radius === 'number' ? extra.radius : undefined}
                  replyText={t('preview.plain')}
                  title={name || t('preview.unnamed')}
                  type={type}
                  userText={t('preview.user')}
                  welcome={shownWelcome}
                />
                {shownSources && <small>{t('experience.sourcePreview')}</small>}
              </>
            )}
          </aside>
        </div>
        {error && <p className="form-error" role="alert">{error}</p>}
        <div className="confirm-actions">
          <button className="secondary-button" onClick={onClose} type="button">{t('cancel')}</button>
          {step === 2 && <button className="secondary-button" onClick={() => setStep(1)} type="button">{t('wizard.back')}</button>}
          {step === 1
            ? <button className="primary-button" disabled={!name.trim() || !assistantId} type="submit">{t('wizard.next')}</button>
            : <button className="primary-button" disabled={saving || !name.trim() || !assistantId} type="submit">{saving ? t('saving') : t('save')}</button>}
        </div>
      </form>
    </div>
  )
}
