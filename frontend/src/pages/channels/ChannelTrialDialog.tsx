import { useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { SitePage } from './ChannelPreview'
import { RotateCcw, Send, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { apiRequest } from '../../api'
import { streamRunEvents } from '../assistants/runStream'
import type { RunEvent } from '../assistants/runStream'
import type { TenantMembership } from '../../types'

type TrialChannel = {
  id: string
  name: string
  type: string
  type_name: string
  assistant_id: string | null
  assistant_name: string | null
  environment: string
  effective_experience: Record<string, unknown>  // what the channel really uses: its own overrides over the agent, tenant and platform defaults
}
type Bubble = { id: number; role: 'user' | 'assistant'; text: string; state?: 'streaming' | 'error' }
type Version = { id: string; is_live: boolean; snapshot?: { config?: { suggested_questions?: boolean; suggested_items?: string[] } } }

let nextId = 1

/**
 * “体验”: use the channel the way its end users would. The agent answers in the channel's own look (brand colour, name, welcome text) and
 * with what the channel runs: the published version in production, the latest draft in development and staging. Nothing here is saved
 * as a test case or trace; that is what the agent's own “测试用例” page is for.
 */
export function ChannelTrialDialog({ channel, tenant, onClose }: { channel: TrialChannel; tenant: TenantMembership; onClose: () => void }) {
  const { t } = useTranslation('channels')
  const tenantId = tenant.id
  const color = typeof channel.effective_experience.primary_color === 'string' && channel.effective_experience.primary_color ? channel.effective_experience.primary_color : '#6558d9'
  const title = (typeof channel.effective_experience.assistant_name === 'string' && channel.effective_experience.assistant_name) || channel.assistant_name || channel.name
  const welcome = (typeof channel.effective_experience.welcome === 'string' && channel.effective_experience.welcome) || t('preview.defaultWelcome')
  const [versionId, setVersionId] = useState<string | undefined>(undefined)
  const [blocked, setBlocked] = useState('')
  const [questions, setQuestions] = useState<string[]>([])
  const [bubbles, setBubbles] = useState<Bubble[]>([])
  const [conversationId, setConversationId] = useState<string | null>(null)
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const abort = useRef<AbortController | null>(null)
  const scroller = useRef<HTMLDivElement>(null)

  // Production runs the published version; the other environments run the latest draft. The suggested questions come from the same one.
  useEffect(() => {
    let active = true
    const offer = (config?: { suggested_questions?: boolean; suggested_items?: string[] }) => {
      if (active && config && config.suggested_questions !== false && channel.effective_experience.quick_replies !== false) setQuestions((config.suggested_items ?? []).slice(0, 4))
    }
    if (channel.environment === 'production') {
      apiRequest<{ items: Version[] }>(`/api/v1/assistants/${channel.assistant_id}/versions`, {}, tenantId)
        .then((result) => {
          if (!active) return
          const live = result.items.find((item) => item.is_live)
          if (!live) { setBlocked(t('trial.notPublished')); return }
          setVersionId(live.id)
          // The list carries no snapshot: the published version's own record holds the questions it was published with.
          apiRequest<Version>(`/api/v1/assistants/${channel.assistant_id}/versions/${live.id}`, {}, tenantId).then((detail) => offer(detail.snapshot?.config)).catch(() => undefined)
        })
        .catch(() => { if (active) setBlocked(t('trial.loadFailed')) })
    } else {
      apiRequest<{ config: { suggested_questions?: boolean; suggested_items?: string[] } }>(`/api/v1/assistants/${channel.assistant_id}`, {}, tenantId)
        .then((result) => offer(result.config))
        .catch(() => undefined)
    }
    return () => { active = false }
  }, [channel.assistant_id, channel.effective_experience.quick_replies, channel.environment, tenantId, t])

  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight }) }, [bubbles])
  useEffect(() => () => abort.current?.abort(), [])

  const patchLast = (change: (bubble: Bubble) => Bubble) => setBubbles((current) => current.map((bubble, index) => (index === current.length - 1 ? change(bubble) : bubble)))

  function handle(event: RunEvent) {
    if (event.type === 'token') patchLast((b) => ({ ...b, text: b.text + event.data.text }))
    else if (event.type === 'done') patchLast((b) => ({ ...b, text: b.text || event.data.text, state: undefined }))
    else if (event.type === 'error') patchLast((b) => ({ ...b, state: 'error', text: event.data.message ?? t('trial.failed') }))
    else if (event.type === 'cancelled') patchLast((b) => ({ ...b, state: undefined }))
  }

  async function send(text: string) {
    const message = text.trim()
    if (!message || sending || blocked) return
    setInput('')
    setSending(true)
    setBubbles((current) => [...current, { id: nextId++, role: 'user', text: message }, { id: nextId++, role: 'assistant', text: '', state: 'streaming' }])
    try {
      const started = await apiRequest<{ run_id: string; conversation_id: string }>(`/api/v1/assistants/${channel.assistant_id}/runs`, {
        method: 'POST', body: JSON.stringify({ message, conversation_id: conversationId, version_id: versionId }),
      }, tenantId)
      setConversationId(started.conversation_id)
      abort.current = new AbortController()
      await streamRunEvents(started.run_id, tenantId, handle, abort.current.signal)
    } catch (requestError) {
      if ((requestError as Error).name !== 'AbortError') patchLast((b) => ({ ...b, state: 'error', text: requestError instanceof Error ? requestError.message : t('trial.failed') }))
    } finally {
      setSending(false)
      setBubbles((current) => current.map((b, index) => (index === current.length - 1 && b.state === 'streaming' ? { ...b, state: 'error', text: b.text || t('trial.failed') } : b)))
    }
  }

  function reset() {
    abort.current?.abort()
    setBubbles([])
    setConversationId(null)
    setSending(false)
  }

  const chat = (
    <div className={`trial-phone trial-${channel.type}`} style={{ '--trial-color': color, ...(typeof channel.effective_experience.radius === 'number' && channel.type === 'website' ? { borderRadius: channel.effective_experience.radius } : {}) } as CSSProperties}>
      <header style={{ background: color }}>
        <strong>{title}</strong>
        <button aria-label={t('trial.restart')} className="trial-restart" disabled={bubbles.length === 0} onClick={reset} title={t('trial.restart')} type="button"><RotateCcw size={14} /></button>
      </header>
      <div className="trial-messages" ref={scroller}>
        <p className="bubble bot">{welcome}</p>
        {bubbles.length === 0 && questions.length > 0 && (
          <div className="trial-suggest">
            {questions.map((question) => <button disabled={sending || Boolean(blocked)} key={question} onClick={() => void send(question)} type="button">{question}</button>)}
          </div>
        )}
        {bubbles.map((bubble) => (
          <p className={`bubble ${bubble.role === 'user' ? 'user' : 'bot'}${bubble.state === 'error' ? ' error' : ''}`} key={bubble.id}>
            {bubble.text || (bubble.state === 'streaming' ? t('trial.thinking') : '')}
          </p>
        ))}
      </div>
      {blocked && <p className="form-error trial-blocked" role="alert">{blocked}</p>}
      <form className="trial-input" onSubmit={(event) => { event.preventDefault(); void send(input) }}>
        <input aria-label={t('trial.inputLabel')} disabled={Boolean(blocked)} maxLength={2000} onChange={(event) => setInput(event.target.value)} placeholder={t('trial.placeholder')} value={input} />
        <button aria-label={t('trial.send')} disabled={sending || Boolean(blocked) || !input.trim()} style={{ background: color }} type="submit">{channel.type === 'website' ? <span>{t('trial.send')}</span> : <Send size={15} />}</button>
      </form>
    </div>
  )
  const site = channel.type === 'website'
  const [windowOpen, setWindowOpen] = useState(true)  // the launcher shows and hides the chat window, like the real widget
  const left = channel.effective_experience.entry === 'bottom-left'

  return (
    <div className="modal-backdrop confirm-backdrop" onClick={onClose} role="presentation">
      <div aria-labelledby="trial-title" aria-modal="true" className={`create-modal channel-trial${site ? ' site' : ''}`} onClick={(event) => event.stopPropagation()} role="dialog">
        <div className="trial-meta">
          <div><h2 id="trial-title">{t('trial.title', { name: channel.name })}</h2><small>{channel.type_name} · {t(`environments.${channel.environment}`)} · {channel.environment === 'production' ? t('trial.runsPublished') : t('trial.runsDraft')}</small></div>
          <button aria-label={t('cancel')} className="icon-button" onClick={onClose} type="button"><X size={16} /></button>
        </div>
        {site ? (
          <div className="trial-site">
            <div className="pv-site-bar" aria-hidden="true"><b /><b /><b /><span /></div>
            <SitePage accent={color} />
            <div className={`trial-float${left ? ' left' : ''}`} hidden={!windowOpen}>{chat}</div>
            <button aria-expanded={windowOpen} aria-label={windowOpen ? t('trial.hideChat') : t('trial.showChat')} className={`trial-fab${left ? ' left' : ''}`} onClick={() => setWindowOpen((value) => !value)} style={{ background: color }} title={windowOpen ? t('trial.hideChat') : t('trial.showChat')} type="button">💬</button>
          </div>
        ) : chat}
        <p className="wizard-muted">{t('trial.note')}</p>
      </div>
    </div>
  )
}
