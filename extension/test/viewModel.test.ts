import { describe, expect, it } from 'vitest'
import { buildSidebar, type UiState } from '../src/viewModel'
import { clone, fp1, mock, partial, scanOnly } from './helpers'

const ui: UiState = { view: 'result', collapsed: {} }

describe('buildSidebar', () => {
  it('mock numbers', () => {
    const m = buildSidebar(mock, { view: 'result', collapsed: {} })
    expect(m.total).toBe('59'); expect(m.cover).toBe('18%')
    expect(m.scores.map(s => [s.label, s.value, s.tag])).toEqual([['健康', '41', '发臭'], ['实现', '94', ''], ['防护', '59', '有高危'], ['告警', '59', '有高危']])
    expect(m.first.length).toBe(3); expect(m.findSummary).toBe('高 3　中 3　低 2')
    expect(m.findings.map(f => f.sev)).toEqual(['高', '高', '高', '中', '中', '中', '低', '低'])
  })
  it('scan only: no total, three 未查', () => {
    const m = buildSidebar(scanOnly(), { view: 'result', collapsed: {} })
    expect(m.total).toBeNull(); expect(m.scores.slice(1).map(s => s.value)).toEqual(['未查', '未查', '未查'])
    expect(m.findEmpty).toBe('unchecked')
    expect(m.first).toEqual([]); expect(m.gaps).toEqual([])
  })
  it('checked but nothing found → clean', () => {
    const r = clone(mock); r.findings = []
    expect(buildSidebar(r, ui).findEmpty).toBe('clean')
  })
  it('hotspot status and button', () => {
    const m = buildSidebar(mock, { view: 'result', collapsed: {} })
    expect(m.hot.map(h => [h.status, h.button])).toContainEqual(['', '深查'])
    expect(m.hot.map(h => [h.status, h.button])).toContainEqual(['已过期', '重查'])
    expect(m.hot.map(h => [h.status, h.button])).toContainEqual(['已查', '重查'])
    expect(buildSidebar(partial(), ui).hot[0]).toMatchObject({ status: '没查完', button: '接着查', by: 'Codex' })
  })
  it('hotspots follow the engine order and show big numbers readably', () => {
    const m = buildSidebar(mock, ui)
    expect(m.hot.map(h => h.path)).toEqual(mock.hotspots)
    expect(m.hot[0]).toMatchObject({ lines: '4,820', churn: '47', health: '22', grade: '屎山' })
  })
  it('no git → no churn shown', () => {
    const r = clone(mock); r.files.forEach(f => { f.churn = null })
    expect(buildSidebar(r, ui).hot[0].churn).toBeNull()
  })
  it('deep status names which AI checked the file', () => {
    expect(buildSidebar(mock, { view: 'result', collapsed: {} }).hot.find(h => h.status === '已查')!.by).toBe('Claude Code')
  })
  it('gaps are grouped by layer in 实现 → 防护 → 告警 order', () => {
    const m = buildSidebar(mock, ui)
    expect(m.gaps.map(g => [g.layer, g.count])).toEqual([['实现', 1], ['防护', 4], ['告警', 3]])
    expect(m.gaps[1].names).toBe('外部等待没有上限、写外部不防重复、批量没有熔断、异常被吞掉')
  })
  it('a gap that shows up more than once says how many times', () => {
    const r = clone(mock); r.gaps = [{ layer: 'guard', item: 'G3', name: '批量没有熔断', count: 3 }]
    expect(buildSidebar(r, ui).gaps).toEqual([{ layer: '防护', count: 3, names: '批量没有熔断 ×3' }])
  })
  it('findings say when they are out of date', () => {
    const m = buildSidebar(mock, ui)
    expect(m.findings.find(f => f.where === 'notify/alerts.ts:57')!.stale).toBe('已过期，代码改过了（上次查的是提交 abc1234）')
    const r = clone(mock); r.findings[0].status = 'recheck'
    expect(buildSidebar(r, ui).findings[0].stale).toBe('原来那行代码找不到了，重查后才准')
    expect(buildSidebar(partial(), ui).findings.every(f => f.stale !== '这个文件没查完')).toBe(true)
  })
  it('selected finding is marked in both lists', () => {
    const m = buildSidebar(mock, { ...ui, selected: fp1 })
    expect(m.findings.filter(f => f.on).map(f => f.fp)).toEqual([fp1])
    expect(m.first.filter(f => f.on).map(f => f.fp)).toEqual([fp1])
  })
  it('sections remember what was collapsed', () => {
    const m = buildSidebar(mock, { view: 'result', collapsed: { hot: true } })
    expect(m.open).toEqual({ first: true, hot: false, git: true, find: true, gap: true, ign: false, scope: false })
  })
  it('done note counts the findings of the file that was just checked', () => {
    const m = buildSidebar(mock, { view: 'result', note: 'done', deepTarget: 'billing/batch.py', collapsed: {} })
    expect(m.note).toEqual({ text: '查完了：billing/batch.py 共查出 3 条发现。', button: '知道了', action: 'clearNote' })
    expect(buildSidebar(mock, { view: 'result', note: 'ignored', collapsed: {} }).note).toMatchObject({ button: '撤销', action: 'undoIgnore' })
  })
  it('progress is said in plain words', () => {
    const base = { view: 'deep' as const, deepTarget: 'web/server.py', collapsed: {} }
    expect(buildSidebar(mock, base).panel!.lines[0]).toBe('刚开始读。可以接着干别的，查完会在这里提示。')
    expect(buildSidebar(mock, { ...base, progress: { done: 2, total: 5, findings: 1 } }).panel!.lines[0]).toBe('已读约 40%，目前发现 1 条。可以接着干别的，查完会在这里提示。')
  })
  it('report without total but with a view that needs results still works', () => {
    const m = buildSidebar(scanOnly(), { view: 'confirm', deepTarget: 'a.py', estimate: { lines: 12345, chunks: 11, cached_chunks: 2, minutes: 21, backend: 'x' }, aiLabel: 'Codex', collapsed: {} })
    expect(m.panel!.title).toBe('深查 a.py？')
    expect(m.panel!.lines).toEqual(['要读约 12,345 行，预计 21 分钟（估计值）。', '其中一部分上次查过、代码没变，会直接用上次的结果。', '用 Codex 来查。'])
  })
})
