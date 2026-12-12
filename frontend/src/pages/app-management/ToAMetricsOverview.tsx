import { useEffect, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { apiRequest, ApiRequestError } from '../../api'
import { currentLocale } from '../../i18n'
import { formatPercent } from '../../i18n/format'
import { TOA_MOUNT_API } from './toaBinding'

type Ratio = { numerator: number | null; denominator: number | null; value: number | null; is_na: boolean }
type MetricMonth = {
  window: { start: string; end: string }
  data_status: 'available' | 'source_unavailable'
  missing_sources: string[]
}
type Usage = MetricMonth & { usage_rate: Ratio }
type Renewal = MetricMonth & {
  difference_percentage_points: number | null
  is_na: boolean
  used: Ratio
  unused: Ratio
  unknown_rate: Ratio
  missing_expiry_rate: Ratio
  unmatched_rate: Ratio
  flags: ('数据不完整' | '不可信')[]
}
type Conversion = MetricMonth & { conversion_rate: Ratio; unmatched_rate: Ratio }

const scopeTimeZone = 'Asia/Shanghai'
const metricNames = ['usage', 'renewal-difference', 'upsell-conversion'] as const

function currentMonth() {
  const parts = new Intl.DateTimeFormat('en', { timeZone: scopeTimeZone, year: 'numeric', month: '2-digit' })
    .formatToParts(new Date())
  const date = Object.fromEntries(parts.map(({ type, value }) => [type, value]))
  return `${date.year}-${date.month}`
}

async function queryMonth<T extends MetricMonth>(metric: typeof metricNames[number], tenantId: string, month: string, signal: AbortSignal) {
  const params = new URLSearchParams({ month })
  const response = await apiRequest<{ months: T[] }>(`${TOA_MOUNT_API}/metrics/${metric}?${params}`, { signal }, tenantId)
  const result = response.months.find(({ window }) => window.start === `${month}-01`)
  if (!result) throw new Error('ToA metrics response did not contain the requested month')
  return result
}

type Results = [
  PromiseSettledResult<Usage>, PromiseSettledResult<Renewal>, PromiseSettledResult<Conversion>,
]

function MetricResults({ results }: { results: Results | undefined }) {
  const { t } = useTranslation('settings', { keyPrefix: 'toa.metrics' })
  if (!results) return <p role="status">{t('loading')}</p>

  const formatNumber = new Intl.NumberFormat(currentLocale(), { maximumFractionDigits: 1 })
  function ratioValue(ratio: Ratio) {
    return ratio.is_na || ratio.value === null ? t('na') : formatPercent(ratio.value)
  }
  function ratioDetails(ratio: Ratio) {
    if (ratio.numerator === null || ratio.denominator === null) return null
    return <p>{t(ratio.denominator === 0 ? 'zeroDenominator' : 'counts', {
      numerator: formatNumber.format(ratio.numerator), denominator: formatNumber.format(ratio.denominator),
    })}</p>
  }

  return <div className="toa-metrics-grid">
    {results.map((result, index) => {
      const metric = metricNames[index]
      return <section className="panel toa-panel toa-metric-card" key={metric} aria-labelledby={`toa-metric-${metric}`}>
        <h3 id={`toa-metric-${metric}`}>{t(metric)}</h3>
        {result.status === 'rejected' ? <p role="alert" className="form-error">{t(
          result.reason instanceof ApiRequestError && [403, 404].includes(result.reason.status)
            ? 'denied' : 'failed',
        )}</p> : result.value.data_status === 'source_unavailable' ? <>
          <p className="toa-metric-value">{t('na')}</p>
          <p>{t('sourceUnavailable')}</p>
          {result.value.missing_sources.length > 0 && <ul>
            {result.value.missing_sources.map((source) => <li key={source}>{t(`sources.${source}`, { defaultValue: source })}</li>)}
          </ul>}
        </> : 'usage_rate' in result.value ? <>
          <p className="toa-metric-value">{ratioValue(result.value.usage_rate)}</p>
          {ratioDetails(result.value.usage_rate)}
        </> : 'conversion_rate' in result.value ? <>
          <p className="toa-metric-value">{ratioValue(result.value.conversion_rate)}</p>
          {ratioDetails(result.value.conversion_rate)}
          <p>{t('unmatchedRate', { value: ratioValue(result.value.unmatched_rate) })}</p>
        </> : <>
          <p className="toa-metric-value">{result.value.is_na || result.value.difference_percentage_points === null
            ? t('na') : t('percentagePoints', { value: formatNumber.format(result.value.difference_percentage_points) })}</p>
          <p>{t('observational')}</p>
          <p>{t('renewalRates', { used: ratioValue(result.value.used), unused: ratioValue(result.value.unused) })}</p>
          {result.value.is_na && (result.value.used.denominator === 0 || result.value.unused.denominator === 0)
            && <p>{t('emptyRenewalGroup')}</p>}
          <ul>
            <li>{t('unknownRate', { value: ratioValue(result.value.unknown_rate) })}</li>
            <li>{t('missingExpiryRate', { value: ratioValue(result.value.missing_expiry_rate) })}</li>
            <li>{t('unmatchedRate', { value: ratioValue(result.value.unmatched_rate) })}</li>
          </ul>
          {result.value.flags.map((flag) => <p key={flag}>{t(flag === '不可信' ? 'unreliable' : 'incomplete')}</p>)}
        </>}
      </section>
    })}
  </div>
}

export function ToAMetricsOverview({ tenantId, bound }: { tenantId: string; bound: boolean }) {
  const { t } = useTranslation('settings', { keyPrefix: 'toa.metrics' })
  const [month, setMonth] = useState(currentMonth)
  const [query, setQuery] = useState({ month })

  const [report, setReport] = useState<{ query: typeof query; results: Results }>()
  const results = report?.query === query ? report.results : undefined
  const sameQueryPending = !results && month === query.month

  useEffect(() => {
    if (!bound) return
    const controller = new AbortController()
    const { signal } = controller
    void Promise.allSettled([
      queryMonth<Usage>('usage', tenantId, query.month, signal),
      queryMonth<Renewal>('renewal-difference', tenantId, query.month, signal),
      queryMonth<Conversion>('upsell-conversion', tenantId, query.month, signal),
    ]).then((responses) => {
      if (!signal.aborted) setReport({ query, results: responses })
    })
    return () => controller.abort()
  }, [bound, tenantId, query])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!sameQueryPending) setQuery({ month })
  }

  return <section className="toa-metrics-overview" aria-labelledby="toa-metrics-heading">
    <h2 id="toa-metrics-heading">{t('title')}</h2>
    {bound ? <>
      <form className="toa-metrics-filter" onSubmit={submit}>
        <label htmlFor="toa-metrics-month">{t('month')}</label>
        <input id="toa-metrics-month" type="month" required min="0001-01" max="9999-11" value={month}
          onChange={(event) => setMonth(event.target.value)} />
        <button type="submit" className="secondary-button" disabled={sameQueryPending}>{t('query')}</button>
      </form>
      <p className="toa-metrics-period">{t('period', { month: query.month, timezone: scopeTimeZone })}</p>
      <MetricResults results={results} />
    </> : <p>{t('unbound')}</p>}
  </section>
}
