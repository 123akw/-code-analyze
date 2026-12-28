// 问题一多怎么看：按文件归到一起、小毛病收起来、一条接一条往下看；改过的文件只补查改过的部分。
import { describe, expect, it } from 'vitest'
import { Controller } from '../src/controller'
import { renderSidebar } from '../src/render'
import type { Report, Severity } from '../src/types'
import { buildSidebar, type UiState } from '../src/viewModel'
import { FakeEngine, FakeHost } from './fakes'
import { clone, mock } from './helpers'

const many = (n = 12, low = 4): Report => {
  const r = clone(mock); const base = r.findings[0]
  r.findings = Array.from({ length: n }, (_, i) => ({ ...base, fingerprint: `f${i}`, file: 'billing/batch.py', line: 10 + i, function: `step${i}`, title: `毛病${i}号`,
    severity: (i < n - low ? 'medium' : 'low') as Severity, first_seen_by: i % 2 ? 'customer' as const : 'internal' as const, status: 'active' as const }))
  return r
}
const model = (r: Report, patch: Partial<UiState> = {}) => buildSidebar(r, { view: 'result', collapsed: {}, ...patch })
const page = (r: Report, patch: Partial<UiState> = {}) => renderSidebar(model(r, patch))
const times = (s: string, part: string) => s.split(part).length - 1
const setDeep = (r: Report, status: 'stale' | 'checked' | 'partial') => { r.files.find(f => f.path === 'billing/batch.py')!.deep!.status = status; return r }

describe('问题很多时', () => {
  it('names the file once per section, and each row only says the line and function', () => {
    const out = page(many())
    expect(times(out, 'class="grp"')).toBe(2)
    expect(out).toContain('第 11 行，step1'); expect(out).not.toContain('billing/batch.py:11')
  })
  it('a lone finding keeps its full path', () => {
    const n = many(); n.findings[1].function = '(anonymous)'; expect(page(n)).toContain('第 11 行<')
    const r = many(2, 0); r.findings[1].file = 'orders/sync.py'
    const out = page(r)
    expect(out).not.toContain('class="grp"'); expect(out).toContain('billing/batch.py:10'); expect(out).toContain('orders/sync.py:11')
  })
  it('low ones are folded away in a long list, but not in a short one', () => {
    const shut = page(many())
    expect(shut).toContain('小毛病'); expect(shut).toContain('4 条'); expect(shut).not.toContain('毛病11号')
    expect(page(many(), { collapsed: { low: false } })).toContain('毛病11号')
    expect(page(many(8, 4))).toContain('毛病7号')
    expect(page(many(12, 12))).toContain('毛病11号')          // 全是小毛病就没必要收
  })
  it('a changed file is said once with a way to recheck, not on every row', () => {
    const r = setDeep(many(), 'stale'); r.findings.forEach(f => { f.status = 'stale' })
    const out = page(r)
    expect(times(out, '改过了，要重查')).toBe(2)               // 两个栏目各一次
    expect(out).not.toContain('已过期，代码改过了')
    expect(times(out, 'data-action="askDeep" data-arg="billing/batch.py"')).toBe(1)
  })
  it('steps to the next one, into the folded part, and stops at the last', async () => {
    const m = model(many()); const all = [...m.first, ...m.findings, ...m.low]
    expect(all).toHaveLength(12); expect(new Set(all.map(f => f.fp)).size).toBe(12)
    expect(all.map(f => f.next)).toEqual([...all.slice(1).map(f => f.fp), ''])
    const c = new Controller(new FakeEngine({ report: many() }), new FakeHost())
    await c.init()
    await c.handle('pick', m.low[0].fp)
    expect(c.ui.collapsed.low).toBe(false)
  })
})

describe('改过的文件只补查改过的部分', () => {
  it('a changed file is topped up, an unchanged one is checked all over again', () => {
    const act = (s: 'stale' | 'checked' | 'partial') => model(setDeep(clone(mock), s)).hot.find(h => h.path === 'billing/batch.py')!.action
    expect([act('stale'), act('partial'), act('checked')]).toEqual(['askDeep', 'askDeep', 'askRecheck'])
  })
  it('says how much is really read', () => {
    const lines = (e: object) => model(mock, { view: 'confirm', deepTarget: 'billing/batch.py', estimate: { lines: 8465, chunks: 9, cached_chunks: 8, minutes: 2, backend: 'x', ...e } }).panel!.lines
    expect(lines({ todo_lines: 940 })[0]).toBe('这个文件 8,465 行，只查改过的和没查过的约 940 行，预计 2 分钟（估计值）。其余用上次的结果，不花额度。')
    expect(lines({ todo_lines: 0, cached_chunks: 9, minutes: 0 })[0]).toBe('代码和上次查的一样，直接用上次的结果，不花额度。')
  })
})

it('a total drawn from very little code says so', () => {
  const r = clone(mock); r.scores.coverage = 0.024
  expect(page(r)).toContain('只深查过 2% 的代码，总分先当参考。')
  r.scores.coverage = 0.3; expect(page(r)).not.toContain('先当参考')
})
