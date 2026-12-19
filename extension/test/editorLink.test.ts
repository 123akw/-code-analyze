import { describe, expect, it } from 'vitest'
import { findingAt, findingsAt, toDiagnostics } from '../src/editorLink'
import type { Finding } from '../src/types'
import { mock } from './helpers'

const finding = (patch: Partial<Finding>): Finding => ({ ...mock.findings[0], ...patch })

describe('editorLink', () => {
  it('maps severity, code and stale prefix', () => {
    const d = toDiagnostics([finding({ file: 'a.py', line: 5, severity: 'high', item: 'G3', title: '没熔断' }),
                             finding({ file: 'a.py', line: 9, severity: 'low', item: 'A5', title: '文案不对', status: 'stale' })])
    expect(d.get('a.py')).toEqual([
      expect.objectContaining({ line: 5, severity: 'error', code: 'G3', message: '没熔断' }),
      expect.objectContaining({ line: 9, severity: 'info', code: 'A5', message: '（已过期）文案不对' })])
  })
  it('medium is a warning, recheck has its own prefix, fingerprint travels along', () => {
    const d = toDiagnostics([finding({ file: 'b.ts', line: 1, severity: 'medium', status: 'recheck', title: 't', fingerprint: 'fp9' })])
    expect(d.get('b.ts')).toEqual([{ line: 1, severity: 'warning', code: mock.findings[0].item, message: '（待重查）t', fingerprint: 'fp9' }])
  })
  it('groups by file and keeps lines in order', () => {
    const d = toDiagnostics(mock.findings)
    expect([...d.keys()].sort()).toEqual(['billing/batch.py', 'notify/alerts.ts', 'orders/sync.py'])
    expect(d.get('billing/batch.py')!.map(x => x.line)).toEqual([131, 212, 240])
  })
  it('no findings → empty map', () => {
    expect(toDiagnostics([]).size).toBe(0)
  })
  it('findingAt matches file and line exactly', () => {
    expect(findingAt(mock.findings, 'billing/batch.py', 212)?.item).toBe('G3')
    expect(findingAt(mock.findings, 'billing/batch.py', 213)).toBeUndefined()
    expect(findingAt(mock.findings, 'other.py', 212)).toBeUndefined()
  })
  it('two findings on one line: the more severe one first', () => {
    const both = [finding({ file: 'a.py', line: 3, severity: 'low', fingerprint: 'low1' }), finding({ file: 'a.py', line: 3, severity: 'high', fingerprint: 'high1' })]
    expect(findingsAt(both, 'a.py', 3).map(f => f.fingerprint)).toEqual(['high1', 'low1'])
    expect(findingAt(both, 'a.py', 3)?.fingerprint).toBe('high1')
  })
})
