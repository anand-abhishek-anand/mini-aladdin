import { describe, expect, it } from 'vitest'

import { returnTicks } from './RiskCharts'

describe('returnTicks', () => {
  it('picks round steps that cover the range', () => {
    const ticks = returnTicks(-0.087, 0.071)
    expect(ticks[0]).toBeCloseTo(-0.075, 12)
    expect(ticks.map((t) => Math.round(t * 1000))).toEqual([-75, -50, -25, 0, 25, 50])
  })

  it('uses finer steps for a narrow one-day distribution', () => {
    expect(returnTicks(-0.031, 0.024).map((t) => Math.round(t * 1000))).toEqual([
      -30, -20, -10, 0, 10, 20,
    ])
  })
})
