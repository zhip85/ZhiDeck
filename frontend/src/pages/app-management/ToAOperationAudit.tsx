import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest, ApiRequestError } from '../../api'
import { enumLabel } from '../../i18n'
import { formatDateTime } from '../../i18n/format'
import { TOA_MOUNT_API } from './toaBinding'

type Evidence = { occurred_at: string; status: string; call_id?: string | null }
type ToAEvent = Evidence & { event_id: string; event_type: string; reason_code?: string | null }
type RuntimeAudit = Evidence & { event_id: string; trace_id?: string | null }
type RuntimeTrace = Evidence & { trace_id: string; observation_id: string }
type Lookup = {
  operation_id: string
  events: ToAEvent[]
  runtime_audit: RuntimeAudit[]
  runtime_traces: RuntimeTrace[]
}
type LookupState =
  | { status: 'idle' | 'loading' | 'missing' | 'forbidden' | 'error' }
  | { status: 'ready'; data: Lookup }

const operationPattern = /^[0-9a-f]{32}$/

export function ToAOperationAudit({ tenantId }: { tenantId: string }) {
  const { t } = useTranslation(['settings'])
  const [mode, setMode] = useState<'operation' | 'ai'>('operation')
  const [input, setInput] = useState('')
  const [state, setState] = useState<LookupState>({ status: 'idle' })
  const [invalid, setInvalid] = useState(false)
  const busy = state.status === 'loading'

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy) return
    const id = input.trim().toLowerCase()
    if (!operationPattern.test(id)) {
      setInvalid(true)
      setState({ status: 'idle' })
      return
    }
    setState({ status: 'loading' })
    try {
      const data = await apiRequest<Lookup>(`${TOA_MOUNT_API}/operations/${id}`, { cache: 'no-store' }, tenantId)
      setState({ status: 'ready', data })
    } catch (error) {
      const status = error instanceof ApiRequestError ? error.status : undefined
      setState({ status: status === 404 ? 'missing' : status === 403 ? 'forbidden' : 'error' })
    }
  }

  const data = state.status === 'ready' ? state.data : undefined
  const rows = data && [
    ...(mode === 'operation' ? data.events : []).map((item) => ({
      key: `toa:${item.event_id}`, label: enumLabel('toaOperationEvent', item.event_type),
      reason: item.reason_code, trace: null, ...item,
    })),
    ...data.runtime_audit.map((item) => ({
      key: `audit:${item.event_id}`, label: t('toa.audit.runtimeAudit'),
      reason: null, trace: item.trace_id, ...item,
    })),
    ...data.runtime_traces.map((item) => ({
      key: `trace:${item.trace_id}:${item.observation_id}`, label: t('toa.audit.runtimeTrace'),
      reason: null, trace: item.trace_id, ...item,
    })),
  ].sort((a, b) => Date.parse(a.occurred_at) - Date.parse(b.occurred_at))

  return <section className="panel toa-panel" aria-labelledby="toa-audit-heading">
    <h2 id="toa-audit-heading">{t('toa.audit.title')}</h2>
    <div className="toa-audit-modes" role="group" aria-label={t('toa.audit.title')}>
      <button type="button" className={mode === 'operation' ? 'primary-button' : 'secondary-button'}
        aria-pressed={mode === 'operation'} onClick={() => setMode('operation')}>{t('toa.audit.operation')}</button>
      <button type="button" className={mode === 'ai' ? 'primary-button' : 'secondary-button'}
        aria-pressed={mode === 'ai'} onClick={() => setMode('ai')}>{t('toa.audit.ai')}</button>
    </div>
    <form className="toa-form" onSubmit={(event) => void submit(event)}>
      <label htmlFor="toa-operation-id">{t('toa.audit.id')}</label>
      <input id="toa-operation-id" value={input} autoComplete="off" spellCheck={false}
        aria-invalid={invalid} aria-describedby={invalid ? 'toa-operation-error' : undefined}
        disabled={busy} onChange={(event) => { setInput(event.target.value); setInvalid(false) }} />
      {invalid && <p className="form-error" role="alert" id="toa-operation-error">{t('toa.audit.invalid')}</p>}
      <button type="submit" className="primary-button" disabled={busy || !input.trim()}>{t('toa.audit.search')}</button>
    </form>
    {busy && <p role="status">{t('toa.audit.loading')}</p>}
    {state.status === 'missing' && <p role="status">{t('toa.audit.missing')}</p>}
    {state.status === 'forbidden' && <p className="form-error" role="alert">{t('toa.audit.forbidden')}</p>}
    {state.status === 'error' && <p className="form-error" role="alert">{t('toa.audit.error')}</p>}
    {data && <div className="toa-audit-result">
      <p role="status">{t('toa.audit.id')} <code>{data.operation_id}</code></p>
      {rows?.length === 0 && <p>{t('toa.audit.noRuntime')}</p>}
      {rows && rows.length > 0 && <ol className="toa-audit-events">
        {rows.map((row) => <li key={row.key}>
          <div><strong>{row.label}</strong> · {enumLabel('toaOperationStatus', row.status)}</div>
          <small>{formatDateTime(row.occurred_at)}</small>
          {row.reason && <div><small>{enumLabel('toaOperationReason', row.reason)} <code>{row.reason}</code></small></div>}
          {row.call_id && <div><small>{t('toa.audit.callId')} <code>{row.call_id}</code></small></div>}
          {row.trace && <div><small>{t('toa.audit.traceId')} <code>{row.trace}</code></small></div>}
        </li>)}
      </ol>}
    </div>}
  </section>
}
