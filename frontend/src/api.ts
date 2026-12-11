import i18n from './i18n'

let currentEnvironment: string | null = null

/** The environment selected in the top bar; sent as ``X-Environment`` with every request (T-006). */
export function setCurrentEnvironment(environment: string | null) {
  currentEnvironment = environment
}

/** An API failure; ``code`` is the server's machine-readable error code (e.g. ``approval.pending_exists``). */
export class ApiRequestError extends Error {
  code: string
  status: number

  constructor(message: string, code: string, status: number) {
    super(message)
    this.code = code
    this.status = status
  }
}

export function readCsrfToken(): string | undefined {
  const cookies = document.cookie.split(';').map((cookie) => cookie.trim())
  const current = cookies.find((cookie) => cookie.startsWith('zhideck_csrf='))
  const legacy = cookies.find((cookie) => cookie.startsWith('beework_csrf='))
  const token = (current ?? legacy)?.split('=').slice(1).join('=')
  return token ? decodeURIComponent(token) : undefined
}

export async function apiRequestWithStatus<T>(
  path: string,
  options: RequestInit = {},
  tenantId?: string,
  // Polling that must not count as user activity for the session idle timeout (T-004).
  background = false,
): Promise<{ status: number; data: T }> {
  const headers = new Headers(options.headers)
  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (tenantId) headers.set('X-Tenant-ID', tenantId)
  if (background) headers.set('X-Background-Request', '1')
  if (currentEnvironment && !headers.has('X-Environment')) headers.set('X-Environment', currentEnvironment)
  if (options.method && !['GET', 'HEAD', 'OPTIONS'].includes(options.method.toUpperCase())) {
    const csrfToken = readCsrfToken()
    if (csrfToken) headers.set('X-CSRF-Token', csrfToken)
  }

  const response = await fetch(path, {
    ...options,
    headers,
    credentials: 'same-origin',
  })
  if (response.status === 204) return { status: 204, data: undefined as T }
  const payload = await response.json().catch(() => ({}))
  if (response.status === 401 && !path.startsWith('/api/v1/auth/login')) {
    // The session ended (idle timeout or expiry): let the shell return to the sign-in page.
    window.dispatchEvent(new Event('beework:unauthorized'))
  }
  if (!response.ok) {
    const message = typeof payload.detail === 'string' ? payload.detail : i18n.t('requestFailed')
    throw new ApiRequestError(message, typeof payload.code === 'string' ? payload.code : 'error', response.status)
  }
  return { status: response.status, data: payload as T }
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {},
  tenantId?: string,
  background = false,
): Promise<T> {
  return (await apiRequestWithStatus<T>(path, options, tenantId, background)).data
}

let hostTenantPromise: Promise<string | null> | null = null

/** The tenant that owns the white-label host the app was opened on (T-124), or null on the platform's own host. */
export function hostTenantId(): Promise<string | null> {
  if (!hostTenantPromise) {
    hostTenantPromise = fetch('/api/v1/public/custom-domain/context', { credentials: 'same-origin' })
      .then((response) => (response.ok ? response.json() : null))
      .then((data: { tenant_id?: unknown } | null) => (typeof data?.tenant_id === 'string' ? data.tenant_id : null))
      .catch(() => null)
  }
  return hostTenantPromise
}
