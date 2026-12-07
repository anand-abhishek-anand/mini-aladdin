/** Indian number formatting: 12,34,567.89 grouping, lakh (L) / crore (Cr) units, IST dates. */

const inr = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
const plain = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 })
const shortDate = new Intl.DateTimeFormat('en-IN', {
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  timeZone: 'UTC',
})
const dateTime = new Intl.DateTimeFormat('en-IN', {
  day: '2-digit',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
  timeZone: 'Asia/Kolkata',
})

export const formatINR = (value: number) => inr.format(value)
export const formatNumber = (value: number) => plain.format(value)

/** 1,93,45,000 -> "1.93 Cr"; 4,50,000 -> "4.50 L". */
export function formatIndianCompact(value: number): string {
  const abs = Math.abs(value)
  if (abs >= 1e7) return `${(value / 1e7).toFixed(2)} Cr`
  if (abs >= 1e5) return `${(value / 1e5).toFixed(2)} L`
  return plain.format(value)
}

export function formatPercent(value: number, digits = 2): string {
  const sign = value > 0 ? '+' : ''
  return `${sign}${(value * 100).toFixed(digits)}%`
}

/** API dates are plain calendar dates ("2026-12-08"); format them without a timezone shift. */
export function formatDate(isoDate: string): string {
  return shortDate.format(new Date(`${isoDate}T00:00:00Z`))
}

export function formatDateTimeIST(isoDateTime: string): string {
  return `${dateTime.format(new Date(isoDateTime))} IST`
}

/** ISO date string `days` before `fromIso`. */
export function isoDaysBefore(fromIso: string, days: number): string {
  const date = new Date(`${fromIso}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() - days)
  return date.toISOString().slice(0, 10)
}
