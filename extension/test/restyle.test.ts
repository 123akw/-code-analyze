// 化验单样式和三个标签：布局、下一步该干什么、确认框和进度放在哪。
import { beforeEach, describe, expect, it } from 'vitest'
import { Controller } from '../src/controller'
import { renderSidebar } from '../src/render'
import type { Report } from '../src/types'
import { buildSidebar, type UiState } from '../src/viewModel'
import { FakeEngine, FakeHost } from './fakes'
import { clone, fp1, mock, scanOnly } from './helpers'

const model = (r: Report | null = mock, patch: Partial<UiState> = {}) => buildSidebar(r, { view: 'result', collapsed: {}, ...patch })
const page = (r: Report | null = mock, patch: Partial<UiState> = {}) => renderSidebar(model(r, patch))
const times = (s: string, part: string) => s.split(part).length - 1

describe('化验单', () => {
  it('four results with an arrow on the ones below 60, and the total on the stamp', () => {
    const m = model()
    expect(m.slip!.rows.map(r => [r.label, r.value, r.low])).toEqual([['健康', '41', true], ['实现', '94', false], ['防护', '59', true], ['告警', '59', true]])
    expect(m.slip!.stamp).toEqual({ top: '总分', value: '59', word: '不及格', tone: 'err' })
    expect(m.slip!.project).toBe('shop')
  })
  it('the stamp word follows the total', () => {
    const at = (total: number, capped: string[] = []) => { const r = clone(mock); r.scores.total = total; r.scores.capped = capped; return model(r).slip!.stamp! }
    expect([at(60).word, at(79).word, at(80).word]).toEqual(['及格', '及格', '良好'])
    expect(at(80).tone).toBe('ok')
    expect(at(82, ['guard'])).toMatchObject({ word: '有隐患', tone: 'warn' })          // 还有高危没处理，分再高也不盖绿章
  })
  it('without a total the stamp carries the health score, and says what is missing', () => {
    const m = model(scanOnly())
    expect(m.slip!.stamp).toMatchObject({ top: '健康', value: '41', word: '发臭' })
    expect(m.slip!.rows[1]).toMatchObject({ value: '待查', low: false })
    expect(page(scanOnly())).toContain('还没有总分')
  })
  it('before the first scan: a blank slip without a stamp', () => {
    const out = page(null, { view: 'empty' })
    expect(times(out, '待查')).toBe(4); expect(out).not.toContain('class="stamp'); expect(out).toContain('开始体检')
  })
})

describe('医嘱：现在最该干什么', () => {
  const next = (change: (r: Report) => void) => { const r = clone(mock); change(r); return model(r).next }
  it('a serious problem customers would see first comes first', () => {
    expect(next(() => {})).toEqual({ text: '先治「批量扣款没有熔断」。这毛病一发作，客户比你先知道。', button: { label: '带我去看', action: 'pick', arg: fp1, primary: true } })
  })
  it('a serious problem in code that changed since: check again rather than trust the old answer', () => {
    const n = next(r => { r.findings = r.findings.filter(f => f.file === 'notify/alerts.ts') })
    expect(n!.text).toContain('alerts.ts 查完以后改过'); expect(n!.button).toMatchObject({ action: 'askRecheck', arg: 'notify/alerts.ts' })
  })
  it('nothing serious left: the worst file nobody has checked', () => {
    const n = next(r => { r.findings = r.findings.filter(f => f.severity === 'low' && f.status !== 'stale') })
    expect(n!.button).toMatchObject({ label: '深查它', action: 'askDeep', arg: 'web/server.py' })
  })
  it('all well: says so and offers no made-up chore', () => {
    const n = next(r => { r.findings = []; r.hotspots = [] })
    expect(n!.text).toContain('没什么大毛病'); expect(n!.button).toBeUndefined()
  })
  it('while a deep check runs it does not offer another one', () => {
    expect(model(scanOnly(), { view: 'deep', deepTarget: 'a.py' }).next!.button).toBeUndefined()
  })
})

describe('三个标签', () => {
  it('opens on problems when there are any, otherwise on files', () => {
    expect(model().tab).toBe('find'); expect(model(scanOnly()).tab).toBe('file')
    expect(model().tabs.map(t => t.label)).toEqual(['问题 8', '文件 5'])
    const r = clone(mock); r.git = { verdict: '挺乱', say: '', main: 'main', branches: 40, commits: 9, shallow: false, notes: [] }
    expect(model(r).tabs.map(t => t.label)).toEqual(['问题 8', '文件 5', '分支 挺乱'])
  })
  it('a remembered tab that no longer exists falls back', () => { expect(model(mock, { tab: 'git' }).tab).toBe('find') })
  it('each problem appears once, the ones customers see first on top', () => {
    const out = page()
    expect(times(out, 'data-action="pick" data-arg="' + fp1 + '"')).toBe(2)          // 列表里一次，医嘱的按钮一次
    expect(out.indexOf('客户会比你先发现')).toBeLessThan(out.indexOf('其他问题'))
  })
  it('the chosen problem opens in place: how it fails, the fix, and what you can do', () => {
    const out = page(mock, { selected: fp1 })
    const at = ['会怎么出事', '谁会先发现', '怎么改', '跳到代码', '不算问题，忽略'].map(t => out.indexOf(t))
    expect(at.every((x, i) => x > (at[i - 1] ?? 0))).toBe(true)
    expect(out).toContain(`data-action="fold" data-arg="${fp1}"`); expect(out).toContain(`data-action="ignore" data-arg="${fp1}"`)
  })
  it('file names open the file; model and project text stays text', () => {
    expect(page(mock, { tab: 'file' })).toContain('data-action="openFile" data-arg="web/server.py"')
    const r = clone(mock); r.root = '/x/<b>y'; r.findings[0].how = '<img src=x>'; r.findings[0].fix = '<img src=x>'
    expect(page(r, { selected: fp1 })).not.toMatch(/<img|<b>y/)
  })
  it('nothing is styled or scripted inline', () => {
    for (const tab of ['find', 'file'] as const) expect(page(mock, { tab, selected: fp1 })).not.toMatch(/style=|\son[a-z]+=/i)
  })
})

describe('确认框和进度', () => {
  const est = { lines: 100, chunks: 1, cached_chunks: 0, minutes: 1, backend: 'x' }
  it('the confirm box sits under the file it is about', () => {
    const out = page(mock, { view: 'confirm', tab: 'file', deepTarget: 'jobs/worker.py', estimate: est })
    const box = out.indexOf('深查 jobs/worker.py？')
    expect(box).toBeGreaterThan(out.indexOf('data-arg="jobs/worker.py"')); expect(box).toBeLessThan(out.indexOf('data-arg="notify/alerts.ts"'))
    expect(out).toContain('data-show="confirm:jobs/worker.py"')
  })
  it('a file that is not in the list gets the box at the top of the list', () => {
    const out = page(mock, { view: 'confirm', tab: 'file', deepTarget: 'docs/x.py', estimate: est })
    expect(out.indexOf('深查 docs/x.py？')).toBeLessThan(out.indexOf('data-action="openFile"'))
  })
  it('progress, interruptions and results stay in the dock whatever tab is open', () => {
    for (const tab of ['find', 'file'] as const) {
      expect(page(mock, { view: 'deep', tab, deepTarget: 'a.py' }).split('class="dock"')[1]).toContain('正在深查 a.py')
      expect(page(mock, { view: 'broken', tab, deepTarget: 'a.py' }).split('class="dock"')[1]).toContain('深查中断了')
      expect(page(mock, { note: 'clean', tab, deepTarget: 'a.py' }).split('class="dock"')[1]).toContain('查完了')
    }
    expect(page()).not.toContain('class="dock"')
  })
})

describe('点了以后', () => {
  let fake: FakeEngine, host: FakeHost, c: Controller
  beforeEach(async () => { fake = new FakeEngine({ report: clone(mock) }); host = new FakeHost(); c = new Controller(fake, host); await c.init() })
  it('深查 from anywhere shows the files tab; the result can be opened from the dock', async () => {
    await c.handle('askDeep', 'web/server.py'); expect(c.ui.tab).toBe('file')
    await c.handle('confirmDeep'); await fake.finishDeep(0, clone(mock)); await c.handle('askRecheck', 'billing/batch.py'); await c.handle('cancelDeep')
    expect(c.ui.tab).toBe('file')
    c.ui.note = 'done'; await c.handle('seeFound')
    expect(c.ui).toMatchObject({ tab: 'find', note: undefined })
  })
  it('picking a problem opens it here and in the editor; folding leaves the editor alone', async () => {
    await c.handle('tab', 'file'); await c.handle('pick', fp1)
    expect(c.ui).toMatchObject({ tab: 'find', selected: fp1 }); expect(host.calls.map(x => x[0])).toEqual(['openAt', 'showHover'])
    await c.handle('fold', fp1)
    expect(c.ui.selected).toBeUndefined(); expect(host.calls.length).toBe(2)
  })
  it('opens only files that are in the result, and says so when one is gone', async () => {
    await c.handle('openFile', '../../etc/passwd'); expect(host.opened).toEqual([])
    await c.handle('openFile', 'web/server.py'); expect(host.opened).toEqual(['web/server.py'])
    host.openAtResult = false; await c.handle('openFile', 'web/server.py')
    expect(host.infos.at(-1)).toBe('web/server.py 打不开，可能已经删掉或改名了。重新体检后再看')
  })
  it('an unknown tab is ignored; the chosen one survives a rescan', async () => {
    await c.handle('tab', 'nope'); expect(c.ui.tab).toBeUndefined()
    await c.handle('tab', 'file'); await c.handle('scan'); expect(c.ui.tab).toBe('file')
  })
})
