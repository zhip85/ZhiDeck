import { useCallback, useEffect, useRef, useState } from 'react'
import type { KeyboardEvent } from 'react'
import { ArrowUp, Bot, Briefcase, Sparkles, RotateCcw, ThumbsDown, ThumbsUp } from 'lucide-react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { ApiRequestError } from '../api'
import { usePortal } from './portalContext'
import type { PortalConversation, PortalMessage } from './portalTypes'

type Shown = { key: string; id?: string; role: 'user' | 'assistant'; content: string; citations?: PortalMessage['citations']; feedback?: 'up' | 'down' | null }

/** One conversation: the history, a streaming answer and the composer. With no `conversationId` it is the “new chat”
 * screen (greeting + centred input). Answers come from the real runtime over SSE — nothing here invents a reply. */
export default function PortalChat({ conversationId, projectId }: { conversationId?: string; projectId?: string }) {
  const { t } = useTranslation('portalApp')
  const portal = usePortal()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [shown, setShown] = useState<Shown[]>([])
  const [conversation, setConversation] = useState<PortalConversation | null>(null)
  const [text, setText] = useState('')
  const [appId, setAppId] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<{ message: string; retry: string } | null>(null)
  const [loadError, setLoadError] = useState('')
  const endRef = useRef<HTMLDivElement>(null)
  const request = portal.request

  const load = useCallback(() => {
    if (!conversationId) return
    request<{ conversation: PortalConversation; messages: PortalMessage[] }>(`/api/v1/portal/me/conversations/${conversationId}/messages`)
      .then((result) => {
        setConversation(result.conversation)
        setShown(result.messages.map((m) => ({ key: m.id, id: m.id, role: m.role, content: m.content, citations: m.citations, feedback: m.feedback })))
        setLoadError('')
      })
      .catch((failure: Error) => setLoadError(failure.message))
  }, [conversationId, request])
  useEffect(() => { setShown([]); setConversation(null); setError(null); load() }, [load])
  useEffect(() => { endRef.current?.scrollIntoView({ block: 'end' }) }, [shown])
  // `?app=` comes from the library; only an app the employee can actually use is accepted.
  const requestedApp = searchParams.get('app')
  useEffect(() => {
    if (appId || portal.apps.length === 0) return
    const preferred = [requestedApp, portal.config.has_default_agent ? null : portal.defaultAppId].map((id) => portal.apps.find((app) => app.id === id)?.id).find(Boolean)
    if (preferred) setAppId(preferred)
    else if (!portal.config.has_default_agent) setAppId(portal.apps[0].id)  // with a default agent, "just ask" stays the starting point
  }, [appId, portal.apps, portal.config.has_default_agent, portal.defaultAppId, requestedApp])

  const activeAppId = conversation?.app_id ?? appId
  const canAsk = portal.config.has_default_agent || portal.apps.length > 0  // an app is optional once the administrator set a default agent
  const readonly = Boolean(conversation?.readonly)
  // What an empty conversation offers: the chosen app's questions, or the default agent's when just asking.
  const suggestions = ((activeAppId ? portal.apps.find((app) => app.id === activeAppId)?.suggested_questions : portal.config.default_agent_questions) ?? []).slice(0, 6)

  async function send(message: string) {
    const content = message.trim()
    if (!content || sending || !canAsk) return
    setSending(true)
    setError(null)
    setText('')
    const pending = `pending-${Date.now()}`
    setShown((current) => [...current, { key: `${pending}-u`, role: 'user', content }, { key: `${pending}-a`, role: 'assistant', content: '' }])
    let newConversation = conversationId ?? ''
    let failed = false
    try {
      await portal.streamChat(
        { app_id: activeAppId || undefined, message: content, conversation_id: conversationId, project_id: conversationId ? undefined : projectId },
        (name, data) => {
          if (name === 'start') newConversation = String(data.conversation_id)
          else if (name === 'delta') setShown((current) => current.map((m) => (m.key === `${pending}-a` ? { ...m, content: m.content + String(data.text ?? '') } : m)))
          else if (name === 'done') {
            const message = data.message as { content?: string } | undefined
            const citations = (data.citations as PortalMessage['citations'] | undefined) ?? []
            setShown((current) => current.map((m) => (m.key === `${pending}-a` ? { ...m, content: message?.content ?? m.content, citations } : m)))
          } else if (name === 'error') {
            failed = true
            setError({ message: String(data.message ?? t('chat.failed')), retry: content })
          }
        },
      )
    } catch (failure) {
      failed = true
      const unavailable = failure instanceof ApiRequestError && failure.code === 'portal.app_unavailable'
      setError({ message: unavailable ? t('chat.unavailable') : failure instanceof Error && failure.message ? failure.message : t('chat.failed'), retry: unavailable ? '' : content })
      setShown((current) => current.filter((m) => !m.key.startsWith(pending)))
    } finally {
      setSending(false)
      portal.reload()
    }
    if (failed) {
      setShown((current) => current.filter((m) => !(m.key === `${pending}-a` && m.content === '')))
      return
    }
    if (!conversationId && newConversation) navigate(`/portal/c/${newConversation}`, { replace: true })
    else if (conversationId) load() // fetch the stored messages so the new answer can be rated
  }

  async function rate(message: Shown, value: 'up' | 'down') {
    const next = message.feedback === value ? null : value  // pressing the same thumb again clears the rating
    try {
      await request(`/api/v1/portal/me/conversations/${conversationId}/messages/${message.id}/feedback`, { method: 'PUT', body: JSON.stringify({ value: next }) })
      setShown((current) => current.map((m) => (m.key === message.key ? { ...m, feedback: next } : m)))
    } catch { /* the rating is optional; leave it unchanged */ }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      void send(text)
    }
  }

  const AgentIcon = portal.config.default_agent_icon === 'bot' ? Bot : portal.config.default_agent_icon === 'briefcase' ? Briefcase : Sparkles
  const empty = !conversationId && shown.length === 0
  const hour = new Date().getHours()
  const part = hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening'
  const composer = (
    <form className="portal-composer" onSubmit={(event) => { event.preventDefault(); void send(text) }}>
      {!activeAppId && portal.config.default_agent_ready === false && <p role="alert">{t('portal:builtin.notReady')}</p>}
      {!activeAppId && empty && portal.config.default_agent_welcome && <p>{portal.config.default_agent_welcome}</p>}
      <textarea
        aria-label={t('inputLabel')}
        disabled={readonly || !canAsk}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={onKeyDown}
        placeholder={portal.config.input_placeholder || t('askPrompt')}
        rows={empty ? 3 : 2}
        value={text}
      />
      <div className="portal-composer-bar">
        {!conversationId && (portal.apps.length > 0 || !portal.config.has_default_agent) && (
          <label className="portal-select">
            <span>{portal.config.has_default_agent ? t('appPickerOptional') : t('appPicker')}</span>
            <select disabled={sending || portal.apps.length === 0} onChange={(event) => setAppId(event.target.value)} value={appId}>
              {portal.config.has_default_agent && <option value="">{portal.config.default_agent_name || t('defaultAgent')}</option>}
              {portal.apps.length === 0 && !portal.config.has_default_agent && <option value="">{t('noApps')}</option>}
              {portal.apps.map((app) => <option key={app.id} value={app.id}>{app.name}</option>)}
            </select>
          </label>
        )}
        {conversationId && conversation?.app_name && <small className="portal-hint">{conversation.app_name}</small>}
        <button aria-label={t('send')} className="portal-send" disabled={sending || readonly || !text.trim() || !canAsk} type="submit"><ArrowUp size={16} /></button>
      </div>
    </form>
  )

  if (empty) {
    return (
      <section className="portal-home">
        <h1>{t(`greeting.${part}`, { name: portal.userName })}</h1>
        {!activeAppId && portal.config.has_default_agent && <p><AgentIcon size={20} aria-hidden="true" /> {portal.config.default_agent_name || t('defaultAgent')}</p>}
        <p className="portal-home-sub">{t('askPrompt')}</p>
        {composer}
        {suggestions.length > 0 && !readonly && (
          <div aria-label={t('suggested')} className="portal-suggestions">
            {suggestions.map((question) => <button disabled={sending} key={question} onClick={() => void send(question)} type="button">{question}</button>)}
          </div>
        )}
        {!canAsk && <p className="portal-hint" role="status">{t('noAppsHint')}</p>}
        {error && <ChatError error={error} onRetry={(message) => void send(message)} />}
      </section>
    )
  }
  return (
    <section className="portal-chat">
      {loadError && <p className="portal-error" role="alert">{loadError}</p>}
      <div className="portal-messages" aria-live="polite">
        {shown.map((message) => (
          <div className={`portal-msg ${message.role}`} key={message.key}>
            <p>{message.content || (sending ? t('chat.thinking') : '')}</p>
            {message.role === 'assistant' && message.id && (
              <div className="portal-rate">
                <button aria-label={t('chat.up')} aria-pressed={message.feedback === 'up'} className={message.feedback === 'up' ? 'selected' : ''} onClick={() => void rate(message, 'up')} type="button"><ThumbsUp size={13} /></button>
                <button aria-label={t('chat.down')} aria-pressed={message.feedback === 'down'} className={message.feedback === 'down' ? 'selected' : ''} onClick={() => void rate(message, 'down')} type="button"><ThumbsDown size={13} /></button>
              </div>
            )}
            {message.citations && message.citations.length > 0 && (
              <ul className="portal-citations">{message.citations.map((c, index) => <li key={index}>{c.document}{c.snippet ? ` — ${c.snippet}` : ''}</li>)}</ul>
            )}
          </div>
        ))}
        {error && <ChatError error={error} onRetry={(message) => void send(message)} />}
        <div ref={endRef} />
      </div>
      {readonly && <p className="portal-banner" role="status">{t('chat.readonly')}</p>}
      <div className="portal-chat-composer">{composer}</div>
    </section>
  )
}

function ChatError({ error, onRetry }: { error: { message: string; retry: string }; onRetry: (message: string) => void }) {
  const { t } = useTranslation('portalApp')
  return (
    <div className="portal-error portal-chat-error" role="alert">
      <span>{error.message}</span>
      {error.retry && <button onClick={() => onRetry(error.retry)} type="button"><RotateCcw size={13} /> {t('chat.retry')}</button>}
    </div>
  )
}
