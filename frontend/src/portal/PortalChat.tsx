import { useCallback, useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { AlertTriangle, ArrowUp, ChevronRight, Mic, Paperclip, Sparkles, RotateCcw, ThumbsDown, ThumbsUp } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { ApiRequestError } from '../api'
import { usePortal } from './portalContext'
import PortalAppPicker from './PortalAppPicker'
import type { PortalAttachmentEntry, PortalConversation, PortalMessage } from './portalTypes'

type WriteStep = { id?: string; call?: string; args?: unknown }
type Confirmation = { runId: string; afterSeq: number; confirmationSeq?: number; description?: string; tool?: string; arguments?: Record<string, unknown>; writeSteps: WriteStep[]; state: 'pending' | 'sending' }
type Shown = { key: string; id?: string; role: 'user' | 'assistant'; content: string; citations?: PortalMessage['citations']; attachments?: PortalAttachmentEntry[]; feedback?: 'up' | 'down' | null; confirmation?: Confirmation }
const MAX_ATTACHMENTS = 5
const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
const ACCEPTED_ATTACHMENT_EXTENSIONS = /\.(pdf|docx|txt|md)$/i

/** One conversation: the history, a streaming answer and the composer. With no `conversationId` it is the “new chat”
 * screen (greeting + centred input). Answers come from the real runtime over SSE — nothing here invents a reply. */
export default function PortalChat({ conversationId, projectId, mainConversation, children, onConversationStarted }: { conversationId?: string; projectId?: string; mainConversation?: boolean; children?: ReactNode; onConversationStarted?: (id: string) => void }) {
  const { t } = useTranslation('portalApp')
  const portal = usePortal()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [shown, setShown] = useState<Shown[]>([])
  const [conversation, setConversation] = useState<PortalConversation | null>(null)
  const [text, setText] = useState('')
  const [attachments, setAttachments] = useState<PortalAttachmentEntry[]>([])
  const [attachmentError, setAttachmentError] = useState('')
  const [uploading, setUploading] = useState(false)
  const [appId, setAppId] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<{ message: string; retry: string } | null>(null)
  const [loadError, setLoadError] = useState('')
  const [noticeSending, setNoticeSending] = useState(false)
  const [noticeSent, setNoticeSent] = useState(false)
  const [noticeError, setNoticeError] = useState('')
  const endRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const streamEpoch = useRef(0)
  const request = portal.request
  const streamRun = portal.streamRun

  const handleConfirmationEvent = useCallback((messageKey: string, name: string, data: Record<string, unknown>) => {
    if (name === 'delta') {
      setShown((current) => current.map((m) => (m.key === messageKey ? { ...m, content: m.content + String(data.text ?? '') } : m)))
    } else if (name === 'confirmation_required') {
      setShown((current) => current.map((m) => (m.key === messageKey ? {
        ...m,
        confirmation: {
          runId: String(data.run_id ?? ''),
          afterSeq: typeof data.seq === 'number' ? data.seq : 0,
          confirmationSeq: typeof data.confirmation_seq === 'number' ? data.confirmation_seq : undefined,
          description: typeof data.description === 'string' ? data.description : undefined,
          tool: typeof data.tool === 'string' ? data.tool : undefined,
          arguments: data.arguments as Record<string, unknown> | undefined,
          writeSteps: Array.isArray(data.write_steps) ? data.write_steps as WriteStep[] : [],
          state: 'pending',
        },
      } : m)))
    } else if (name === 'confirmation_accepted') {
      setShown((current) => current.map((m) => (
        m.key === messageKey && m.confirmation ? { ...m, confirmation: { ...m.confirmation, state: 'sending' } } : m
      )))
    } else if (name === 'done') {
      const answer = data.message as { content?: string } | undefined
      const citations = (data.citations as PortalMessage['citations'] | undefined) ?? []
      setShown((current) => current.map((m) => (
        m.key === messageKey ? { ...m, content: answer?.content ?? m.content, citations, confirmation: undefined } : m
      )))
    } else if (name === 'error') {
      setError({ message: String(data.message ?? t('chat.failed')), retry: '' })
      setShown((current) => current.map((m) => (m.key === messageKey ? { ...m, confirmation: undefined } : m)))
    } else if (name === 'cancelled') {
      setShown((current) => current.map((m) => (
        m.key === messageKey ? { ...m, content: m.content || t('chat.confirmationRejected'), confirmation: undefined } : m
      )))
    }
  }, [t])

  const load = useCallback(() => {
    if (!conversationId) return
    request<{
      conversation: PortalConversation
      messages: PortalMessage[]
      pending_confirmation?: {
        run_id: string; seq: number; confirmation_seq: number; tool?: string; description?: string
        arguments?: Record<string, unknown>;         write_steps?: WriteStep[]; status: 'pending' | 'confirmed'
      } | null
    }>(`/api/v1/portal/me/conversations/${conversationId}/messages`)
      .then((result) => {
        setConversation(result.conversation)
        const messages: Shown[] = result.messages.map((m) => ({ key: m.id, id: m.id, role: m.role, content: m.content, citations: m.citations, attachments: m.attachments, feedback: m.feedback }))
        if (result.pending_confirmation) {
          const pending = result.pending_confirmation
          messages.push({
            key: `confirmation-${pending.run_id}`, role: 'assistant', content: '',
            confirmation: {
              runId: pending.run_id, afterSeq: pending.seq, confirmationSeq: pending.confirmation_seq, tool: pending.tool, description: pending.description,
              arguments: pending.arguments, writeSteps: pending.write_steps ?? [],
              state: pending.status === 'confirmed' ? 'sending' : 'pending',
            },
          })
        }
        setShown(messages)
        if (result.pending_confirmation?.status === 'confirmed') {
          const pending = result.pending_confirmation
          const streamId = ++streamEpoch.current
          setSending(true)
          streamRun(pending.run_id, pending.seq, (name, data) => {
            handleConfirmationEvent(`confirmation-${pending.run_id}`, name, data)
          }).catch((failure: Error) => {
            setError({ message: failure.message || t('chat.failed'), retry: '' })
          }).finally(() => {
            if (streamEpoch.current === streamId) setSending(false)
          })
        }
        setLoadError('')
      })
      .catch((failure: Error) => setLoadError(failure.message))
  }, [conversationId, handleConfirmationEvent, request, streamRun, t])
  useEffect(() => { setShown([]); setConversation(null); setError(null); load() }, [load])
  useEffect(() => { endRef.current?.scrollIntoView({ block: 'end' }) }, [shown])
  // `?app=` comes from the library; only an app the employee can actually use is accepted.
  const requestedApp = onConversationStarted ? null : searchParams.get('app')
  useEffect(() => {
    if (appId || portal.apps.length === 0) return
    const preferred = [requestedApp, portal.config.has_default_agent ? null : portal.defaultAppId].map((id) => portal.apps.find((app) => app.id === id)?.id).find(Boolean)
    if (preferred) setAppId(preferred)
    else if (!portal.config.has_default_agent) setAppId(portal.apps[0].id)  // with a default agent, "just ask" stays the starting point
  }, [appId, portal.apps, portal.config.has_default_agent, portal.defaultAppId, requestedApp])

  const activeAppId = conversation?.app_id ?? appId
  const canAsk = portal.config.has_default_agent || portal.apps.length > 0  // an app is optional once the administrator set a default agent
  const readonly = Boolean(conversation?.readonly)
  const awaitingConfirmation = shown.some((message) => message.confirmation?.state === 'pending')
  // What an empty conversation offers: the chosen app's questions, or the default agent's when just asking.
  const suggestions = ((activeAppId ? portal.apps.find((app) => app.id === activeAppId)?.suggested_questions : portal.config.default_agent_questions) ?? []).slice(0, 6)

  function attachmentFailure(failure: unknown) {
    if (failure instanceof ApiRequestError) {
      const key = {
        'portal.attachment_too_large': 'tooLarge',
        'portal.attachment_type_unsupported': 'unsupported',
        'portal.attachment_content_invalid': 'invalid',
        'portal.attachment_scan_rejected': 'scanRejected',
        'portal.attachment_count_invalid': 'limit',
      }[failure.code]
      if (key) return t(`attachment.${key}`)
    }
    return t('attachment.failed')
  }

  async function uploadFiles(files: FileList | null) {
    if (!files || uploading || sending) return
    const selected = Array.from(files)
    if (selected.length === 0) return
    setAttachmentError('')
    const remaining = MAX_ATTACHMENTS - attachments.length
    if (remaining <= 0) {
      setAttachmentError(t('attachment.limit'))
      return
    }
    setUploading(true)
    try {
      for (const file of selected.slice(0, remaining)) {
        if (!ACCEPTED_ATTACHMENT_EXTENSIONS.test(file.name)) {
          setAttachmentError(t('attachment.unsupported'))
          continue
        }
        if (file.size > MAX_ATTACHMENT_BYTES) {
          setAttachmentError(t('attachment.tooLarge'))
          continue
        }
        try {
          const uploaded = await request<PortalAttachmentEntry>(
            `/api/v1/portal/me/attachments?filename=${encodeURIComponent(file.name)}`,
            { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file },
          )
          setAttachments((current) => [...current, uploaded])
        } catch (failure) {
          setAttachmentError(attachmentFailure(failure))
          break
        }
      }
      if (selected.length > remaining) setAttachmentError(t('attachment.limit'))
    } finally {
      setUploading(false)
    }
  }

  async function removeAttachment(attachment: PortalAttachmentEntry) {
    try {
      await request(`/api/v1/portal/me/attachments/${attachment.id}`, { method: 'DELETE' })
      setAttachments((current) => current.filter((item) => item.id !== attachment.id))
      setAttachmentError('')
    } catch (failure) {
      setAttachmentError(attachmentFailure(failure))
    }
  }

  function openConversation(id: string) {
    if (onConversationStarted) onConversationStarted(id)
    else navigate(`/portal/c/${id}`, { replace: true })
  }

  async function send(message: string) {
    const content = message.trim()
    if (!content || sending || uploading || awaitingConfirmation || !canAsk) return
    setSending(true)
    setError(null)
    setAttachmentError('')
    setText('')
    const streamId = ++streamEpoch.current
    const pending = `pending-${Date.now()}`
    const attachmentsToSend = attachments
    setShown((current) => [...current, { key: `${pending}-u`, role: 'user', content, attachments: attachmentsToSend }, { key: `${pending}-a`, role: 'assistant', content: '' }])
    let newConversation = conversationId ?? ''
    let accepted = false
    let failed = false
    try {
      await portal.streamChat(
        {
          app_id: activeAppId || undefined,
          message: content,
          conversation_id: conversationId,
          project_id: conversationId ? undefined : projectId,
          attachment_ids: attachmentsToSend.map((attachment) => attachment.id),
        },
        (name, data) => {
          if (name === 'start') {
            accepted = true
            newConversation = String(data.conversation_id)
          }
          else if (name === 'delta') setShown((current) => current.map((m) => (m.key === `${pending}-a` ? { ...m, content: m.content + String(data.text ?? '') } : m)))
          else if (name === 'done') {
            const message = data.message as { content?: string } | undefined
            const citations = (data.citations as PortalMessage['citations'] | undefined) ?? []
            setShown((current) => current.map((m) => (m.key === `${pending}-a` ? { ...m, content: message?.content ?? m.content, citations, confirmation: undefined } : m)))
          } else if (name === 'confirmation_required') {
            setShown((current) => current.map((m) => (m.key === `${pending}-a` ? {
              ...m,
              confirmation: {
                runId: String(data.run_id ?? ''),
                afterSeq: typeof data.seq === 'number' ? data.seq : 0,
                confirmationSeq: typeof data.confirmation_seq === 'number' ? data.confirmation_seq : undefined,
                description: typeof data.description === 'string' ? data.description : undefined,
                tool: typeof data.tool === 'string' ? data.tool : undefined,
                arguments: data.arguments as Record<string, unknown> | undefined,
                writeSteps: Array.isArray(data.write_steps) ? data.write_steps as WriteStep[] : [],
                state: 'pending',
              },
            } : m)))
            if (!conversationId && newConversation) openConversation(newConversation)
          } else if (name === 'confirmation_accepted') {
            setShown((current) => current.map((m) => (m.confirmation ? { ...m, confirmation: { ...m.confirmation, state: 'sending' } } : m)))
          } else if (name === 'cancelled') {
            setShown((current) => current.map((m) => (m.key === `${pending}-a` ? { ...m, content: m.content || t('chat.confirmationRejected'), confirmation: undefined } : m)))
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
      if (!accepted) setShown((current) => current.filter((m) => !m.key.startsWith(pending)))
    } finally {
      if (streamEpoch.current === streamId) setSending(false)
      portal.reload()
    }
    if (accepted) {
      setAttachments([])
      if (failed) setShown((current) => current.filter((m) => !(m.key === `${pending}-a` && m.content === '')))
      if (!conversationId && newConversation) openConversation(newConversation)
      else if (conversationId) load()
      return
    }
    if (failed) {
      setShown((current) => current.filter((m) => !(m.key === `${pending}-a` && m.content === '')))
      return
    }
    if (!conversationId && newConversation) openConversation(newConversation)
    else if (conversationId) load() // fetch the stored messages so the new answer can be rated
  }

  async function resolveConfirmation(message: Shown, approved: boolean) {
    const confirmation = message.confirmation
    if (!confirmation || confirmation.state === 'sending' || !confirmation.runId || confirmation.confirmationSeq === undefined) return
    const streamId = ++streamEpoch.current
    let decisionAccepted = false
    setShown((current) => current.map((m) => (
      m.key === message.key && m.confirmation
        ? { ...m, confirmation: { ...m.confirmation, state: 'sending' } }
        : m
    )))
    try {
      await request(`/api/v1/portal/me/chat/${confirmation.runId}/confirm`, { method: 'POST', body: JSON.stringify({ approved, confirmation_seq: confirmation.confirmationSeq }) })
      decisionAccepted = true
      if (!approved) {
        setShown((current) => current.map((m) => (
          m.key === message.key ? { ...m, content: t('chat.confirmationRejected'), confirmation: undefined } : m
        )))
        return
      }
      setSending(true)
      await streamRun(confirmation.runId, confirmation.afterSeq, (name, data) => {
        handleConfirmationEvent(message.key, name, data)
      })
      portal.reload()
    } catch (failure) {
      setError({ message: failure instanceof Error && failure.message ? failure.message : t('chat.failed'), retry: '' })
      if (!decisionAccepted) {
        setShown((current) => current.map((m) => (
          m.key === message.key && m.confirmation
            ? { ...m, confirmation: { ...m.confirmation, state: 'pending' } }
            : m
        )))
      }
    } finally {
      if (streamEpoch.current === streamId) setSending(false)
    }
  }

  async function rate(message: Shown, value: 'up' | 'down') {
    const next = message.feedback === value ? null : value  // pressing the same thumb again clears the rating
    try {
      await request(`/api/v1/portal/me/conversations/${conversationId}/messages/${message.id}/feedback`, { method: 'PUT', body: JSON.stringify({ value: next }) })
      setShown((current) => current.map((m) => (m.key === message.key ? { ...m, feedback: next } : m)))
    } catch { /* the rating is optional; leave it unchanged */ }
  }

  function selectResource(name: string) {
    setAppId('')  // KB / skill / chatflow resources belong to the enterprise agent, not to a portal app
    setText(t('home.resourcePrompt', { name }))
    inputRef.current?.focus()
  }

  async function notifyAdmin() {
    setNoticeSending(true)
    setNoticeError('')
    try {
      await request('/api/v1/portal/me/model-config/notice', { method: 'POST', body: '{}' })
      setNoticeSent(true)
    } catch (failure) {
      setNoticeError(failure instanceof Error && failure.message ? failure.message : t('chat.failed'))
    } finally {
      setNoticeSending(false)
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      void send(text)
    }
  }

  const defaultAgentNotReady = !activeAppId && portal.config.has_default_agent && portal.config.default_agent_ready === false
  const featured = portal.apps.filter((app) => app.featured)
  const commonApps = (featured.length > 0 ? featured : portal.apps).slice(0, 3)
  // A single usable target needs no chooser: the built-in enterprise agent is an implementation detail, not a product label.
  const choices = portal.apps.length + (portal.config.has_default_agent ? 1 : 0)
  const showAppPicker = !conversationId && choices > 1
  const empty = !conversationId && shown.length === 0
  const hour = new Date().getHours()
  const part = hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening'
  const composer = (
    <form className="portal-composer" onSubmit={(event) => { event.preventDefault(); void send(text) }}>
      <textarea
        aria-label={t('inputLabel')}
        ref={inputRef}
        disabled={readonly || !canAsk}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={onKeyDown}
        placeholder={defaultAgentNotReady ? t('home.agentPlaceholder') : portal.config.input_placeholder || t('askPrompt')}
        rows={empty ? 3 : 2}
        value={text}
      />
      <div className="portal-composer-bar">
        {showAppPicker && (
          <PortalAppPicker
            apps={portal.apps}
            disabled={sending}
            hasDefaultAgent={portal.config.has_default_agent}
            onChange={setAppId}
            onResourceSelect={selectResource}
            resources={portal.resources}
            value={appId}
          />
        )}
        {conversationId && conversation?.app_name && <small className="portal-hint">{conversation.app_name}</small>}
        <div className="portal-composer-actions">
          {portal.config.file_upload && (
            <>
              <input
                accept=".pdf,.docx,.txt,.md"
                hidden
                multiple
                onChange={(event) => {
                  void uploadFiles(event.currentTarget.files)
                  event.currentTarget.value = ''
                }}
                ref={fileInputRef}
                type="file"
              />
              <button
                aria-label={t('home.attachment')}
                disabled={readonly || sending || uploading || attachments.length >= MAX_ATTACHMENTS}
                onClick={() => fileInputRef.current?.click()}
                title={attachments.length >= MAX_ATTACHMENTS ? t('attachment.limit') : t('attachment.add')}
                type="button"
              ><Paperclip size={16} /></button>
            </>
          )}
          {portal.config.voice_input && <button aria-label={t('home.voiceInput')} disabled title={t('home.comingSoon')} type="button"><Mic size={16} /></button>}
          <button aria-label={t('send')} className="portal-send" disabled={sending || uploading || awaitingConfirmation || readonly || !text.trim() || !canAsk} type="submit"><ArrowUp size={16} /></button>
        </div>
      </div>
      {(attachments.length > 0 || uploading) && (
        <div aria-label={t('attachment.list')} className="portal-attachment-list" role="group">
          {attachments.map((attachment) => (
            <span className="portal-attachment-chip" key={attachment.id}>
              <Paperclip size={13} aria-hidden="true" />
              <span>{attachment.filename}</span>
              <button aria-label={t('attachment.remove', { name: attachment.filename })} disabled={sending || uploading} onClick={() => void removeAttachment(attachment)} type="button">×</button>
            </span>
          ))}
          {uploading && <span className="portal-hint" role="status">{t('attachment.uploading')}</span>}
        </div>
      )}
      {attachmentError && <p className="portal-error portal-attachment-error" role="alert">{attachmentError}</p>}
    </form>
  )

  if (empty) {
    return (
      <section className="portal-home">
        {!onConversationStarted && <h1>{mainConversation ? t('main.title') : t(`greeting.${part}`, { name: portal.userName })}</h1>}
        <p className="portal-home-sub">{!activeAppId && portal.config.default_agent_welcome ? portal.config.default_agent_welcome : t('home.subtitle')}</p>
        {defaultAgentNotReady && (
          <div className="portal-notice" role="status">
            <span className="portal-notice-icon"><AlertTriangle size={18} aria-hidden="true" /></span>
            <div className="portal-notice-copy">
              <strong>{t('home.agentUnavailable')}</strong>
              <span>{t('home.agentUnavailableHint')}</span>
            </div>
            <button disabled={noticeSending || noticeSent} onClick={() => void notifyAdmin()} type="button">{noticeSent ? t('home.notifyAdminSent') : t('home.notifyAdmin')}</button>
          </div>
        )}
        {noticeError && <p className="portal-error" role="alert">{noticeError}</p>}
        {composer}
        {suggestions.length > 0 && !readonly && (
          <div aria-label={t('suggested')} className="portal-suggestions">
            {suggestions.map((question) => <button disabled={sending} key={question} onClick={() => void send(question)} type="button">{question}</button>)}
          </div>
        )}
        {!canAsk && !defaultAgentNotReady && <p className="portal-hint" role="status">{t('noAppsHint')}</p>}
        {children}
        {!mainConversation && !onConversationStarted && portal.config.nav_app_library && commonApps.length > 0 && (
          <section className="portal-home-apps">
            <header>
              <h2>{t('home.commonApps')}</h2>
              <Link to="/portal/apps">{t('home.allApps')} <ChevronRight size={14} aria-hidden="true" /></Link>
            </header>
            <div className="portal-home-app-grid">
              {commonApps.map((app) => (
                <Link className="portal-home-app" key={app.id} to={`/portal?app=${app.id}`}>
                  <span className="portal-app-icon"><Sparkles size={16} /></span>
                  <span className="portal-home-app-copy"><strong>{app.name}</strong><small>{app.description || t('projects.noDescription')}</small></span>
                </Link>
              ))}
            </div>
          </section>
        )}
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
            {message.confirmation && (
              <div aria-label={t('chat.confirmation.title')} className="portal-confirmation" role="group">
                <strong>{t('chat.confirmation.title')}</strong>
                <p>{message.confirmation.description || t('chat.confirmation.hint')}</p>
                {message.confirmation.arguments && (
                  <pre>{t('chat.confirmation.inputs')}: {JSON.stringify(message.confirmation.arguments, null, 2)}</pre>
                )}
                {message.confirmation.writeSteps.length > 0 ? (
                  <ul>
                    {message.confirmation.writeSteps.map((step, index) => (
                      <li key={`${step.id ?? step.call ?? 'step'}-${index}`}>
                        {step.id && <code>{step.id}</code>} {step.call && <span>{step.call}</span>}
                        {step.args !== undefined && <pre>{JSON.stringify(step.args, null, 2)}</pre>}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="portal-hint">{message.confirmation.tool}</p>
                )}
                <div className="portal-confirmation-actions">
                  <button disabled={message.confirmation.state === 'sending' || message.confirmation.confirmationSeq === undefined} onClick={() => void resolveConfirmation(message, true)} type="button">{t('chat.confirmation.approve')}</button>
                  <button disabled={message.confirmation.state === 'sending' || message.confirmation.confirmationSeq === undefined} onClick={() => void resolveConfirmation(message, false)} type="button">{t('chat.confirmation.reject')}</button>
                </div>
              </div>
            )}
            {message.attachments && message.attachments.length > 0 && (
              <ul aria-label={t('attachment.list')} className="portal-message-attachments">
                {message.attachments.map((attachment) => (
                  <li key={attachment.id}><Paperclip size={13} aria-hidden="true" /> {attachment.filename}</li>
                ))}
              </ul>
            )}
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
