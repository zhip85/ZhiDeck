import { useCallback, useEffect, useRef, useState } from 'react'
import type { KeyboardEvent, ReactNode } from 'react'
import { AlertTriangle, ArrowUp, ChevronRight, Mic, Paperclip, Sparkles, RotateCcw, ThumbsDown, ThumbsUp } from 'lucide-react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { ApiRequestError } from '../api'
import { usePortal } from './portalContext'
import PortalAppPicker from './PortalAppPicker'
import type { PortalAppEntry, PortalAttachmentEntry, PortalConversation, PortalMessage } from './portalTypes'

type WriteStep = { id?: string; call?: string; args?: unknown }
type Confirmation = { runId: string; afterSeq: number; confirmationSeq?: number; description?: string; tool?: string; arguments?: Record<string, unknown>; writeSteps: WriteStep[]; state: 'pending' | 'sending' }
type Shown = { key: string; id?: string; role: 'user' | 'assistant'; content: string; citations?: PortalMessage['citations']; attachments?: PortalAttachmentEntry[]; feedback?: 'up' | 'down' | null; confirmation?: Confirmation }
type SendTurn = { body: Record<string, unknown>; draft: string; attachments: PortalAttachmentEntry[] }
type ChatFailure = { message: string; retry?: SendTurn; restore?: string; startNew?: boolean }
const MAX_ATTACHMENTS = 5
const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
const ACCEPTED_ATTACHMENT_EXTENSIONS = /\.(pdf|docx|txt|md)$/i

/** One conversation: the history, a streaming answer and the composer. With no `conversationId` it is the “new chat”
 * screen (greeting + centred input). Answers come from the real runtime over SSE — nothing here invents a reply. */
export default function PortalChat({ conversationId, projectId, mainConversation, children, onCloseSplit, initialError }: { conversationId?: string; projectId?: string; mainConversation?: boolean; children?: ReactNode; onCloseSplit?: () => void; initialError?: string }) {
  const { t } = useTranslation('portalApp')
  const portal = usePortal()
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [shown, setShown] = useState<Shown[]>([])
  const [conversation, setConversation] = useState<PortalConversation | null>(null)
  const { failedChatDraft, clearFailedChatDraft, setFailedChatDraft, confirmationDrafts } = portal
  const initialDraft = mainConversation && initialError && failedChatDraft?.conversationId === conversationId ? failedChatDraft : null
  const [text, setText] = useState(initialDraft?.text ?? '')
  const [attachments, setAttachments] = useState<PortalAttachmentEntry[]>([])
  const [attachmentError, setAttachmentError] = useState('')
  const [uploading, setUploading] = useState(false)
  const [appId, setAppId] = useState<string | null>(null)
  const [directApp, setDirectApp] = useState<{ id: string; app?: PortalAppEntry; error?: string }>()
  const [appAttempt, setAppAttempt] = useState(0)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<ChatFailure | null>(initialError ? { message: initialError, restore: initialDraft?.restore } : null)
  const [loadError, setLoadError] = useState('')
  const [noticeSending, setNoticeSending] = useState(false)
  const [noticeSent, setNoticeSent] = useState(false)
  const [noticeError, setNoticeError] = useState('')
  const messagesRef = useRef<HTMLDivElement>(null)
  const sideMessagesRef = useRef<HTMLDivElement>(null)
  const sideHeading = useRef<HTMLHeadingElement>(null)
  const historyRequest = useRef<AbortController | null>(null)
  const uploadRequest = useRef<AbortController | null>(null)
  const sideOpen = Boolean(onCloseSplit)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const fileInputRef = useRef<HTMLInputElement>(null)
  const sideInputRef = useRef<HTMLTextAreaElement>(null)
  const sideFileInputRef = useRef<HTMLInputElement>(null)
  const streamEpoch = useRef(0)
  const inFlight = useRef<AbortController | null>(null)
  useEffect(() => () => {
    inFlight.current?.abort()
    historyRequest.current?.abort()
    uploadRequest.current?.abort()
    streamEpoch.current += 1
  }, [])
  useEffect(() => { if (sideOpen) sideHeading.current?.focus() }, [sideOpen])
  const request = portal.request
  const streamRun = portal.streamRun
  useEffect(() => {
    if (initialDraft) clearFailedChatDraft(initialDraft)
  }, [clearFailedChatDraft, initialDraft])

  const recoverFailedDraft = useCallback((message: string, draft?: string, nextConversationId?: string) => {
    if (!mainConversation || !draft) {
      setError({ message })
      return
    }
    const currentDraft = inputRef.current?.value ?? ''
    const recovered = { text: currentDraft || draft, restore: currentDraft ? draft : undefined }
    if (nextConversationId) {
      // Hand off the draft once across the route change without writing the input to browser history.
      setFailedChatDraft({ conversationId: nextConversationId, ...recovered })
    } else {
      setText(recovered.text)
      setError({ message, restore: recovered.restore })
    }
  }, [mainConversation, setFailedChatDraft])

  const handleConfirmationEvent = useCallback((messageKey: string, runId: string, name: string, data: Record<string, unknown>) => {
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
      confirmationDrafts.current.delete(runId)
      const answer = data.message as { content?: string } | undefined
      const citations = (data.citations as PortalMessage['citations'] | undefined) ?? []
      setShown((current) => current.map((m) => (
        m.key === messageKey ? { ...m, content: answer?.content ?? m.content, citations, confirmation: undefined } : m
      )))
    } else if (name === 'error') {
      const draft = data.code === 'cancelled' ? undefined : confirmationDrafts.current.get(runId)
      confirmationDrafts.current.delete(runId)
      recoverFailedDraft(String(data.message ?? t('chat.failed')), draft)
      setShown((current) => current.map((m) => (m.key === messageKey ? { ...m, confirmation: undefined } : m)))
    } else if (name === 'cancelled') {
      confirmationDrafts.current.delete(runId)
      setShown((current) => current.map((m) => (
        m.key === messageKey ? { ...m, content: m.content || t('chat.confirmationRejected'), confirmation: undefined } : m
      )))
    }
  }, [confirmationDrafts, recoverFailedDraft, t])

  const load = useCallback(() => {
    if (!conversationId) return
    historyRequest.current?.abort()
    const controller = new AbortController()
    historyRequest.current = controller
    request<{
      conversation: PortalConversation
      messages: PortalMessage[]
      pending_confirmation?: {
        run_id: string; seq: number; confirmation_seq: number; tool?: string; description?: string
        user_message_id?: string | null
        arguments?: Record<string, unknown>;         write_steps?: WriteStep[]; status: 'pending' | 'confirmed'
      } | null
    }>(`/api/v1/portal/me/conversations/${conversationId}/messages`, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return
        setConversation(result.conversation)
        const messages: Shown[] = result.messages.map((m) => ({ key: m.id, id: m.id, role: m.role, content: m.content, citations: m.citations, attachments: m.attachments, feedback: m.feedback }))
        if (result.pending_confirmation) {
          const pending = result.pending_confirmation
          if (mainConversation && !confirmationDrafts.current.has(pending.run_id)) {
            const userMessage = result.messages.find((m) => m.role === 'user' && m.id === pending.user_message_id)
            if (userMessage) confirmationDrafts.current.set(pending.run_id, userMessage.content)
          }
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
            if (streamEpoch.current === streamId) handleConfirmationEvent(`confirmation-${pending.run_id}`, pending.run_id, name, data)
          }, controller.signal).catch((failure: Error) => {
            if (!controller.signal.aborted && streamEpoch.current === streamId) setError({ message: failure.message || t('chat.failed') })
          }).finally(() => {
            if (streamEpoch.current === streamId) setSending(false)
          })
        }
        setLoadError('')
      })
      .catch((failure: Error) => { if (!controller.signal.aborted) setLoadError(failure.message) })
  }, [confirmationDrafts, conversationId, handleConfirmationEvent, mainConversation, request, streamRun, t])
  useEffect(() => {
    load()
    return () => historyRequest.current?.abort()
  }, [load])
  useEffect(() => {
    for (const messages of [messagesRef.current, sideMessagesRef.current]) {
      if (messages) messages.scrollTop = messages.scrollHeight
    }
  }, [shown, sideOpen])
  const requestedApp = conversationId ? null : searchParams.get('app')
  useEffect(() => {
    if (requestedApp === null) return
    const controller = new AbortController()
    request<PortalAppEntry>(`/api/v1/portal/me/apps/${encodeURIComponent(requestedApp)}`, { signal: controller.signal })
      .then((app) => { if (!controller.signal.aborted) setDirectApp({ id: requestedApp, app }) })
      .catch((failure: Error) => { if (!controller.signal.aborted) setDirectApp({ id: requestedApp, error: failure.message }) })
    return () => controller.abort()
  }, [appAttempt, request, requestedApp])

  const direct = requestedApp !== null && directApp?.id === requestedApp ? directApp : undefined
  const preferredApp = portal.apps.find((app) => app.id === portal.defaultAppId)?.id
  const legacyUnavailable = portal.config.default_agent_mode === 'legacy_assistant' && !portal.config.has_default_agent
  const startingApp = portal.config.has_default_agent || legacyUnavailable ? '' : preferredApp ?? portal.apps[0]?.id ?? ''
  const selectedAppId = appId ?? direct?.app?.id ?? startingApp
  const activeAppId = conversationId ? conversation?.app_id : selectedAppId
  const canAsk = conversationId ? Boolean(conversation) : requestedApp !== null ? Boolean(direct?.app) : portal.config.has_default_agent || (legacyUnavailable ? Boolean(selectedAppId) : portal.apps.length > 0)
  const readonly = Boolean(conversation?.readonly)
  const awaitingConfirmation = shown.some((message) => message.confirmation?.state === 'pending')
  const suggestions = ((activeAppId ? (direct?.app?.id === activeAppId ? direct.app : portal.apps.find((app) => app.id === activeAppId))?.suggested_questions : portal.config.default_agent_questions) ?? []).slice(0, 6)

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
    if (!files || uploadRequest.current || inFlight.current || sending) return
    const selected = Array.from(files)
    if (selected.length === 0) return
    setAttachmentError('')
    const remaining = MAX_ATTACHMENTS - attachments.length
    if (remaining <= 0) {
      setAttachmentError(t('attachment.limit'))
      return
    }
    const controller = new AbortController()
    uploadRequest.current = controller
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
            { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file, signal: controller.signal },
          )
          if (controller.signal.aborted) return
          setAttachments((current) => [...current, uploaded])
        } catch (failure) {
          if (controller.signal.aborted) return
          setAttachmentError(attachmentFailure(failure))
          break
        }
      }
      if (selected.length > remaining) setAttachmentError(t('attachment.limit'))
    } finally {
      if (uploadRequest.current === controller) uploadRequest.current = null
      if (!controller.signal.aborted) setUploading(false)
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

  function openConversation(id: string, error?: string) {
    navigate(`/portal/c/${id}`, { replace: true, state: error ? { portalSendError: error } : undefined })
  }

  async function send(message: string, replay?: SendTurn) {
    const content = message.trim()
    if (!content || (error?.retry && !replay) || inFlight.current || uploadRequest.current || sending || awaitingConfirmation || readonly || !canAsk) return
    const controller = new AbortController()
    inFlight.current = controller
    historyRequest.current?.abort()
    setSending(true)
    setError(null)
    setAttachmentError('')
    setText('')
    const streamId = ++streamEpoch.current
    const pending = `pending-${streamId}`
    const turn = replay ?? { draft: message, attachments, body: {
      app_id: conversationId ? undefined : activeAppId || undefined,
      message: content,
      client_message_id: crypto.randomUUID(),
      conversation_id: conversationId,
      project_id: conversationId ? undefined : projectId,
      attachment_ids: attachments.map((attachment) => attachment.id),
    } }
    setShown((current) => [...current, { key: `${pending}-u`, role: 'user', content, attachments: turn.attachments }, { key: `${pending}-a`, role: 'assistant', content: '' }])
    let newConversation = conversationId ?? ''
    let accepted = false
    let completed = false
    let streamFailure: string | undefined
    try {
      await portal.streamChat(
        turn.body,
        (name, data) => {
          if (name === 'start') {
            accepted = true
            newConversation = String(data.conversation_id)
          }
          else if (name === 'delta') setShown((current) => current.map((m) => (m.key === `${pending}-a` ? { ...m, content: m.content + String(data.text ?? '') } : m)))
          else if (name === 'done') {
            completed = true
            const message = data.message as { content?: string } | undefined
            const citations = (data.citations as PortalMessage['citations'] | undefined) ?? []
            setShown((current) => current.map((m) => (m.key === `${pending}-a` ? { ...m, content: message?.content ?? m.content, citations, confirmation: undefined } : m)))
          } else if (name === 'confirmation_required') {
            completed = true
            const runId = String(data.run_id ?? '')
            if (mainConversation && runId) confirmationDrafts.current.set(runId, turn.draft)
            setShown((current) => current.map((m) => (m.key === `${pending}-a` ? {
              ...m,
              confirmation: {
                runId,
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
            setShown((current) => current.map((m) => (m.confirmation ? { ...m, confirmation: { ...m.confirmation, state: 'sending' } } : m)))
          } else if (name === 'cancelled') {
            completed = true
            setShown((current) => current.map((m) => (m.key === `${pending}-a` ? { ...m, content: m.content || t('chat.confirmationRejected'), confirmation: undefined } : m)))
          } else if (name === 'error') {
            completed = true
            streamFailure = String(data.message ?? t('chat.failed'))
            setError({ message: streamFailure })
          }
        },
        controller.signal,
      )
      if (!completed) throw new Error(t('chat.interrupted'))
    } catch (failure) {
      if (controller.signal.aborted) return
      const code = failure instanceof ApiRequestError ? failure.code : ''
      const unavailable = ['portal.app_unavailable', 'assistant_not_found', 'assistant_disabled', 'assistant_not_published', 'portal.legacy_origin_unknown', 'portal.legacy_version_unknown'].includes(code)
      const retry = !unavailable && (!(failure instanceof ApiRequestError) || failure.status >= 500 || code === 'cross_end.send_in_progress')
      setError({
        message: code === 'portal.app_unavailable' ? t('chat.unavailable') : failure instanceof Error && failure.message ? failure.message : t('chat.failed'),
        retry: retry ? turn : undefined,
        startNew: unavailable,
      })
      if (!accepted && !retry) setText(content)
      setShown((current) => current.filter((m) => !m.key.startsWith(pending)))
      return
    } finally {
      inFlight.current = null
      if (!controller.signal.aborted && streamEpoch.current === streamId) setSending(false)
      portal.reload()
    }
    if (!accepted || controller.signal.aborted) return
    setAttachments([])
    setShown((current) => current.filter((m) => !(m.key === `${pending}-a` && m.content === '' && !m.confirmation)))
    if (streamFailure && (conversationId || newConversation)) {
      recoverFailedDraft(streamFailure, turn.draft, conversationId ? undefined : newConversation)
    }
    if (conversationId) load()
    else if (newConversation) openConversation(newConversation, streamFailure)
  }

  function restoreDraft(draft: string, side = false) {
    setText((current) => current ? `${draft}\n\n${current}` : draft)
    setError((current) => current && { ...current, restore: undefined })
    const target = side ? sideInputRef : inputRef
    target.current?.focus()
  }

  async function resolveConfirmation(message: Shown, approved: boolean) {
    const confirmation = message.confirmation
    if (inFlight.current || !confirmation || confirmation.state === 'sending' || !confirmation.runId || confirmation.confirmationSeq === undefined) return
    const controller = new AbortController()
    inFlight.current = controller
    const streamId = ++streamEpoch.current
    let decisionAccepted = false
    setShown((current) => current.map((m) => (
      m.key === message.key && m.confirmation
        ? { ...m, confirmation: { ...m.confirmation, state: 'sending' } }
        : m
    )))
    try {
      await request(`/api/v1/portal/me/chat/${confirmation.runId}/confirm`, { method: 'POST', body: JSON.stringify({ approved, confirmation_seq: confirmation.confirmationSeq }), signal: controller.signal })
      if (controller.signal.aborted) return
      decisionAccepted = true
      if (!approved) {
        confirmationDrafts.current.delete(confirmation.runId)
        setShown((current) => current.map((m) => (
          m.key === message.key ? { ...m, content: t('chat.confirmationRejected'), confirmation: undefined } : m
        )))
        return
      }
      setSending(true)
      await streamRun(confirmation.runId, confirmation.afterSeq, (name, data) => {
        if (streamEpoch.current === streamId) handleConfirmationEvent(message.key, confirmation.runId, name, data)
      }, controller.signal)
      portal.reload()
    } catch (failure) {
      if (controller.signal.aborted) return
      setError({ message: failure instanceof Error && failure.message ? failure.message : t('chat.failed') })
      if (!decisionAccepted) {
        setShown((current) => current.map((m) => (
          m.key === message.key && m.confirmation
            ? { ...m, confirmation: { ...m.confirmation, state: 'pending' } }
            : m
        )))
      }
    } finally {
      if (inFlight.current === controller) inFlight.current = null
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

  function selectResource(name: string, side: boolean) {
    setAppId('')  // KB / skill / chatflow resources belong to the enterprise agent, not to a portal app
    setText(t('home.resourcePrompt', { name }))
    const target = side ? sideInputRef : inputRef
    target.current?.focus()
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

  const defaultAgentNotReady = requestedApp === null && !activeAppId && portal.config.has_default_agent && portal.config.default_agent_ready === false
  const featured = portal.apps.filter((app) => app.featured)
  const commonApps = (featured.length > 0 ? featured : portal.apps).slice(0, 3)
  // A single usable target needs no chooser: the built-in enterprise agent is an implementation detail, not a product label.
  const choices = portal.apps.length + (portal.config.has_default_agent ? 1 : 0)
  const showAppPicker = !conversationId && (choices > 1 || (legacyUnavailable && portal.apps.length > 0))
  const empty = !conversationId && shown.length === 0
  const hour = new Date().getHours()
  const part = hour < 12 ? 'morning' : hour < 18 ? 'afternoon' : 'evening'
  function renderComposer(side = false) {
    const textarea = side ? sideInputRef : inputRef
    const fileInput = side ? sideFileInputRef : fileInputRef
    return (
      <form className="portal-composer" onSubmit={(event) => { event.preventDefault(); void send(text) }}>
        <textarea
          aria-label={t('inputLabel')}
          ref={textarea}
          disabled={readonly || !canAsk || Boolean(error?.retry)}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder={defaultAgentNotReady ? t('home.agentPlaceholder') : portal.config.input_placeholder || t('askPrompt')}
          rows={empty ? 3 : 2}
          value={text}
        />
        <div className="portal-composer-bar">
          {showAppPicker && (
            <PortalAppPicker
              apps={direct?.app && !portal.apps.some((app) => app.id === direct.app?.id) ? [direct.app, ...portal.apps] : portal.apps}
              disabled={sending || Boolean(error?.retry)}
              hasDefaultAgent={portal.config.has_default_agent}
              onChange={setAppId}
              onResourceSelect={(name) => selectResource(name, side)}
              resources={portal.resources}
              value={selectedAppId}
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
                  ref={fileInput}
                  type="file"
                />
                <button
                  aria-label={t('home.attachment')}
                  disabled={readonly || !canAsk || sending || uploading || Boolean(error?.retry) || attachments.length >= MAX_ATTACHMENTS}
                  onClick={() => fileInput.current?.click()}
                  title={attachments.length >= MAX_ATTACHMENTS ? t('attachment.limit') : t('attachment.add')}
                  type="button"
                ><Paperclip size={16} /></button>
              </>
            )}
            {portal.config.voice_input && <button aria-label={t('home.voiceInput')} disabled title={t('home.comingSoon')} type="button"><Mic size={16} /></button>}
            <button aria-label={t('send')} className="portal-send" disabled={sending || uploading || awaitingConfirmation || readonly || Boolean(error?.retry) || !text.trim() || !canAsk} type="submit"><ArrowUp size={16} /></button>
          </div>
        </div>
        {(attachments.length > 0 || uploading) && (
          <div aria-label={t('attachment.list')} className="portal-attachment-list" role="group">
            {attachments.map((attachment) => (
              <span className="portal-attachment-chip" key={attachment.id}>
                <Paperclip size={13} aria-hidden="true" />
                <span>{attachment.filename}</span>
                <button aria-label={t('attachment.remove', { name: attachment.filename })} disabled={sending || uploading || Boolean(error?.retry)} onClick={() => void removeAttachment(attachment)} type="button">×</button>
              </span>
            ))}
            {uploading && <span className="portal-hint" role="status">{t('attachment.uploading')}</span>}
          </div>
        )}
        {attachmentError && <p className="portal-error portal-attachment-error" role="alert">{attachmentError}</p>}
      </form>
    )
  }

  const sidePane = sideOpen && (
    <aside aria-labelledby="portal-side-heading" className="panel portal-side-chat" id="portal-side-chat">
      <header className="portal-work-heading">
        <h2 id="portal-side-heading" ref={sideHeading} tabIndex={-1}>{t('main.sideChat')}</h2>
        <button className="text-button" onClick={onCloseSplit} type="button">{t('main.closeSideChat')}</button>
      </header>
      {!empty && <p className="portal-side-title">{conversation?.title || t('main.title')}</p>}
      {!empty && renderMessages(true)}
      {renderComposer(true)}
    </aside>
  )

  if (empty) {
    return (
      <>
        <section className={mainConversation ? 'portal-home portal-work-home' : 'portal-home'}>
          {mainConversation
            ? <h1 className="visually-hidden">{t('main.title')}</h1>
            : <>
              <h1>{t(`greeting.${part}`, { name: portal.userName })}</h1>
              <p className="portal-home-sub">{!activeAppId && portal.config.default_agent_welcome ? portal.config.default_agent_welcome : t('home.subtitle')}</p>
            </>}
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
          {requestedApp === null && legacyUnavailable && <p className="portal-banner" role="status">{t('chat.legacyUnavailable')}</p>}
          {noticeError && <p className="portal-error" role="alert">{noticeError}</p>}
          {requestedApp !== null && (
            direct?.error ? <div className="portal-error" role="alert">
              <p>{t('chat.appLinkUnavailable')}</p>
              <Link to="/portal">{t('newChat')}</Link>{' '}
              <button className="text-button" onClick={() => { setDirectApp(undefined); setAppAttempt((value) => value + 1) }} type="button">{t('retry')}</button>
            </div> : direct?.app ? <p>{direct.app.name}</p> : <p role="status">{t('loading')}</p>
          )}
          {renderComposer()}
          {!mainConversation && suggestions.length > 0 && canAsk && !readonly && (
            <div aria-label={t('suggested')} className="portal-suggestions">
              {suggestions.map((question) => <button disabled={sending || Boolean(error?.retry)} key={question} onClick={() => void send(question)} type="button">{question}</button>)}
            </div>
          )}
          {requestedApp === null && !legacyUnavailable && !canAsk && !defaultAgentNotReady && <p className="portal-hint" role="status">{t('noAppsHint')}</p>}
          {children}
          {!mainConversation && portal.config.nav_app_library && commonApps.length > 0 && (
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
          {error && <ChatError error={error} onRetry={(turn) => void send(turn.draft, turn)} onRestore={restoreDraft} />}
        </section>
        {sidePane}
      </>
    )
  }
  return (
    <>
      <section className={mainConversation ? 'portal-chat portal-work-thread' : 'portal-chat'}>
        {mainConversation && <h1>{conversation?.title || t('main.title')}</h1>}
        {loadError && <div className="portal-error" role="alert">
          <p>{loadError}</p>
          <button className="text-button" onClick={load} type="button">{t('retry')}</button>{' '}
          <Link to="/portal">{t('newChat')}</Link>
        </div>}
        {renderMessages()}
        {readonly && <p className="portal-banner" role="status">{t(`chat.readonlyReason.${conversation?.readonly_reason}`, t('chat.readonly'))} <Link to="/portal">{t('newChat')}</Link></p>}
        <div className="portal-chat-composer">{renderComposer()}</div>
      </section>
      {sidePane}
    </>
  )

  function renderMessages(side = false) {
    return (
      <div className="portal-messages" aria-live={side ? undefined : 'polite'} ref={side ? sideMessagesRef : messagesRef}>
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
        {error && <ChatError error={error} onRetry={(turn) => void send(turn.draft, turn)} onRestore={(draft) => restoreDraft(draft, side)} />}
      </div>
    )
  }
}

function ChatError({ error, onRetry, onRestore }: { error: ChatFailure; onRetry: (turn: SendTurn) => void; onRestore: (draft: string) => void }) {
  const { t } = useTranslation('portalApp')
  const { retry, restore } = error
  return (
    <div className="portal-error portal-chat-error" role="alert">
      <span>{error.message}</span>
      {retry && <button onClick={() => onRetry(retry)} type="button"><RotateCcw size={13} /> {t('chat.retry')}</button>}
      {restore && <button onClick={() => onRestore(restore)} type="button">{t('chat.addOriginalInput')}</button>}
      {error.startNew && <Link to="/portal">{t('newChat')}</Link>}
    </div>
  )
}
