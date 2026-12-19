// 发现怎么落到代码上：变成编辑器的诊断（波浪线），以及「这一行有哪条发现」。纯函数，不碰 VS Code。
import type { Finding, Severity } from './types'

export interface DiagSpec { line: number; message: string; severity: 'error' | 'warning' | 'info'; code: string; fingerprint: string }

const LEVEL: Record<Severity, DiagSpec['severity']> = { high: 'error', medium: 'warning', low: 'info' }
const RANK: Record<Severity, number> = { high: 0, medium: 1, low: 2 }
const PREFIX: Record<Finding['status'], string> = { active: '', stale: '（已过期）', recheck: '（待重查）' }

/** 键是相对项目根的路径；同一个文件里按行号排。 */
export function toDiagnostics(findings: Finding[]): Map<string, DiagSpec[]> {
  const out = new Map<string, DiagSpec[]>()
  for (const f of findings) {
    const list = out.get(f.file) ?? []
    list.push({ line: f.line, severity: LEVEL[f.severity] ?? 'info', code: f.item, message: `${PREFIX[f.status] ?? ''}${f.title}`, fingerprint: f.fingerprint })
    out.set(f.file, list)
  }
  for (const list of out.values()) list.sort((a, b) => a.line - b.line)
  return out
}

/** 这一行上的所有发现，严重的在前。 */
export function findingsAt(findings: Finding[], file: string, line: number): Finding[] {
  return findings.filter(f => f.file === file && f.line === line).sort((a, b) => (RANK[a.severity] ?? 3) - (RANK[b.severity] ?? 3))
}

export function findingAt(findings: Finding[], file: string, line: number): Finding | undefined {
  return findingsAt(findings, file, line)[0]
}
