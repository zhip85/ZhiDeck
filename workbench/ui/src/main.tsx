import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { createRoot } from 'react-dom/client'
import './style.css'

type Policy = {
  policy_version: number
  mgmt_tiers: string[]
  policy: {
    allowed_directories: string[]
    allowed_actions: string[]
    max_confirm_level: string
    offline_allowed: boolean
  }
}
type Screen =
  | { screen: 'activation'; pending: boolean }
  | { screen: 'login' | 'connecting' | 'disabled' }
  | { screen: 'offline'; message: string }
  | { screen: 'upgrade'; min_version: string; upgrade_url: string | null }
  | { screen: 'ready'; policy: Policy | null }

type TauriWindow = Window & {
  __TAURI_INTERNALS__?: { invoke: <T>(command: string, args?: Record<string, unknown>) => Promise<T> }
}

function invoke<T>(command: string, args?: Record<string, unknown>) {
  const ipc = (window as TauriWindow).__TAURI_INTERNALS__
  return ipc ? ipc.invoke<T>(command, args) : Promise.reject(new Error('Open BeeWork Workbench in the desktop app.'))
}

const en = !navigator.language.toLowerCase().startsWith('zh')
document.documentElement.lang = en ? 'en' : 'zh-CN'
const tr = (zh: string, english: string) => en ? english : zh

function errorMessage(error: unknown) {
  if (error && typeof error === 'object' && 'message' in error) return String(error.message)
  return tr('无法完成操作，请重试。', 'The operation failed. Try again.')
}

function Activation({ pending }: { pending: boolean }) {
  const [name, setName] = useState('')
  const [csr, setCsr] = useState('')
  const [certificate, setCertificate] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(event: FormEvent, action: () => Promise<void>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try { await action() }
    catch (error) { setError(errorMessage(error)) }
    finally { setBusy(false) }
  }
  return <>
    <h1>{tr('激活设备', 'Activate this device')}</h1>
    <p>{tr('生成证书请求并交给企业管理员。签发后，在此导入完整的签发结果。', 'Send a certificate request to your organization administrator, then import the full issuance response here.')}</p>
    <form onSubmit={event => void submit(event, async () => {
      const request = await invoke<{ csr_pem: string }>('create_request', { name })
      setCsr(request.csr_pem)
    })}>
      <label htmlFor="name">{tr('设备名称', 'Device name')}</label>
      <input id="name" required maxLength={80} value={name} onChange={event => setName(event.target.value)} />
      <button disabled={busy}>{tr('生成证书请求', 'Generate certificate request')}</button>
    </form>
    {csr && <div className="field">
      <label htmlFor="csr">{tr('证书请求（PEM）', 'Certificate request (PEM)')}</label>
      <textarea id="csr" readOnly value={csr} rows={6} spellCheck={false} />
    </div>}
    {(pending || csr) && <form onSubmit={event => void submit(event, async () => {
      let data: unknown
      try { data = JSON.parse(certificate) }
      catch { throw new Error(tr('请粘贴管理员签发的完整 JSON。', 'Paste the full JSON issuance response.')) }
      await invoke('install_certificate', { certificate: data })
    })}>
      <label htmlFor="certificate">{tr('管理员签发结果（JSON）', 'Certificate issuance response (JSON)')}</label>
      <textarea id="certificate" value={certificate} onChange={event => setCertificate(event.target.value)} rows={5} required spellCheck={false} />
      <button disabled={busy}>{tr('导入证书', 'Import certificate')}</button>
    </form>}
    {busy && <p role="status">{tr('正在处理…', 'Working…')}</p>}
    {error && <p role="alert">{error}</p>}
  </>
}

function PolicyDetails({ snapshot }: { snapshot: Policy }) {
  const { policy } = snapshot
  const list = (values: string[]) => values.length
    ? <ul>{values.map((value, index) => <li key={`${index}-${value}`}>{value}</li>)}</ul>
    : tr('无', 'None')
  return <dl>
    <dt>{tr('策略版本', 'Policy version')}</dt><dd>{snapshot.policy_version}</dd>
    <dt>{tr('管理层级', 'Management tiers')}</dt><dd>{list(snapshot.mgmt_tiers)}</dd>
    <dt>{tr('允许的目录', 'Allowed directories')}</dt><dd>{list(policy.allowed_directories)}</dd>
    <dt>{tr('允许的动作', 'Allowed actions')}</dt><dd>{list(policy.allowed_actions)}</dd>
    <dt>{tr('最高确认级别', 'Maximum confirmation level')}</dt><dd>{policy.max_confirm_level}</dd>
    <dt>{tr('策略允许离线执行', 'Policy allows offline execution')}</dt>
    <dd>{policy.offline_allowed ? tr('是', 'Yes') : tr('否', 'No')}</dd>
  </dl>
}

function App() {
  const [state, setState] = useState<Screen>()
  const [error, setError] = useState('')
  const [receiptError, setReceiptError] = useState('')
  useEffect(() => {
    let mounted = true
    let timer: ReturnType<typeof setTimeout>
    async function refresh() {
      try {
        const next = await invoke<Screen>('snapshot')
        if (mounted) { setState(next); setError('') }
      } catch (error) { if (mounted) setError(errorMessage(error)) }
      if (mounted) timer = setTimeout(() => void refresh(), 250)
    }
    void refresh()
    return () => { mounted = false; clearTimeout(timer) }
  }, [])
  const disabled = state?.screen === 'disabled'
  function reportDisabled() {
    void invoke('disabled_page_shown').then(() => setReceiptError('')).catch(error => setReceiptError(errorMessage(error)))
  }
  useEffect(() => {
    if (!disabled) return
    let secondFrame = 0
    const frame = requestAnimationFrame(() => { secondFrame = requestAnimationFrame(reportDisabled) })
    return () => { cancelAnimationFrame(frame); cancelAnimationFrame(secondFrame) }
  }, [disabled])
  return <main>
    <header>BeeWork Workbench</header>
    <section aria-labelledby={state?.screen === 'activation' ? undefined : 'screen-title'}>
      {error ? <p role="alert">{error}</p>
        : !state ? <p role="status">{tr('正在读取设备状态…', 'Checking device status…')}</p>
        : state.screen === 'activation' ? <Activation pending={state.pending} />
        : state.screen === 'disabled' ? <>
          <h1 id="screen-title">{tr('设备已停用', 'Device disabled')}</h1>
          <p>{tr('当前设备的授权已失效。请联系企业管理员。', 'This device no longer has access. Contact your organization administrator.')}</p>
          {receiptError && <><p role="alert">{receiptError}</p><button onClick={reportDisabled}>{tr('重试停用上报', 'Retry reporting')}</button></>}
        </>
        : state.screen === 'upgrade' ? <>
          <h1 id="screen-title">{tr('更新 Workbench', 'Update Workbench')}</h1>
          <p>{tr('最低版本', 'Minimum version')} {state.min_version}</p>
          {state.upgrade_url?.startsWith('https://') && <button onClick={() => {
            void invoke('open_download', { url: state.upgrade_url }).catch(error => setError(errorMessage(error)))
          }}>{tr('下载新版本', 'Download update')}</button>}
        </>
        : state.screen === 'offline' ? <>
          <h1 id="screen-title">{tr('设备连接中断', 'Device disconnected')}</h1>
          <p role="status">{state.message}</p>
        </>
        : state.screen === 'ready' ? <>
          <h1 id="screen-title">{tr('设备授权范围', 'Device access')}</h1>
          {state.policy ? <PolicyDetails snapshot={state.policy} /> : <p>{tr('设备服务尚未提供有效策略。', 'The device service has not supplied an effective policy.')}</p>}
        </> : <>
          <h1 id="screen-title">{state.screen === 'connecting' ? tr('正在验证设备', 'Verifying device') : tr('登录企业账号', 'Sign in with your organization')}</h1>
          <p role="status">{state.screen === 'connecting'
            ? tr('正在验证设备证书和账号授权。', 'Checking the certificate and account access.')
            : tr('设备证书已安装。登录方式待企业配置。', 'The certificate is installed. Your organization must configure sign-in.')}</p>
        </>}
    </section>
  </main>
}

createRoot(document.getElementById('root')!).render(<App />)
