import mockJson from './fixtures/report-mock.json'
import type { Finding, Report } from '../src/types'

export const mock = mockJson as unknown as Report
export const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T

/** 只体检、没深查过的结果。 */
export function scanOnly(): Report {
  const r = clone(mock)
  r.findings = []; r.gaps = []
  r.files.forEach(f => { f.deep = null })
  r.scores = { ...r.scores, impl: null, guard: null, alert: null, total: null, capped: [], coverage: 0 }
  return r
}

/** 第一个热点文件没查完。 */
export function partial(): Report {
  const r = clone(mock)
  r.files[0].deep = { status: 'partial', backend: 'codex:default', commit: null, checked_at: '2026-12-19T08:00:00Z', covered: [[1, 1200]], uncovered: [[1201, 4820]], impl: 100, guard: 100, alert: 100 }
  return r
}

export function withFinding(r: Report, patch: Partial<Finding>): Report {
  const out = clone(r)
  out.findings[0] = { ...out.findings[0], ...patch }
  return out
}

export const customerFinding: Finding = mock.findings[0]
export const fp1 = mock.findings[0].fingerprint
