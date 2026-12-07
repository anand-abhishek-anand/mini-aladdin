import { describe, expect, it } from 'vitest'

import { formatDate, formatIndianCompact, formatINR, formatPercent, isoDaysBefore } from './format'

describe('format', () => {
  it('uses Indian digit grouping for rupees', () => {
    expect(formatINR(1234567.891)).toBe('₹12,34,567.89')
  })

  it('uses lakh and crore units', () => {
    expect(formatIndianCompact(19_345_000)).toBe('1.93 Cr')
    expect(formatIndianCompact(450_000)).toBe('4.50 L')
    expect(formatIndianCompact(9_999)).toBe('9,999')
  })

  it('signs percentages', () => {
    expect(formatPercent(0.0523)).toBe('+5.23%')
    expect(formatPercent(-0.1)).toBe('-10.00%')
  })

  it('formats calendar dates without timezone drift', () => {
    expect(formatDate('2026-12-08')).toBe('08 Dec 2026')
    expect(isoDaysBefore('2026-03-01', 1)).toBe('2026-02-28')
  })
})
