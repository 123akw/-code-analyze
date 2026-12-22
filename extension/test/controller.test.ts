import { beforeEach, describe, expect, it } from 'vitest'
import { Controller } from '../src/controller'
import { FakeEngine, FakeHost, withServerFindings, type BootOptions } from './fakes'
import { clone, fp1, mock, partial } from './helpers'

let fake: FakeEngine
let host: FakeHost

async function boot(o: BootOptions): Promise<Controller> {
  fake = new FakeEngine(o)
  const c = new Controller(fake, host)
  await c.init()
  return c
}
async function running(): Promise<Controller> {
  const c = await boot({ report: clone(mock) })
  await c.handle('askDeep', 'web/server.py')
  await c.handle('confirmDeep')
  return c
}

beforeEach(() => { host = new FakeHost() })

describe('controller', () => {
  it('first screen', async () => {
    expect((await boot({ python: 'missing' })).ui.view).toBe('nopython')
    expect((await boot({ doctor: 'missing' })).ui.view).toBe('noengine')
    expect((await boot({ report: null })).ui.view).toBe('empty')
    expect((await boot({ report: mock })).ui.view).toBe('result')
    expect((await boot({ report: 'corrupt' })).ui.view).toBe('unreadable')
  })
  it('an engine that cannot start shows its own words', async () => {
    const c = await boot({ doctor: 'missing' })
    expect(c.ui.detail).toContain('No module named code_analyze'); expect(host.htmls.at(-1)).toContain('分析引擎起不来')
  })
  it('askDeep with no usable AI never estimates', async () => {
    const c = await boot({ report: mock, selected: null }); await c.handle('askDeep', 'web/server.py')
    expect(c.ui.view).toBe('noai'); expect(fake.estimateCalls).toBe(0)
  })
  it('pick on a vanished location tells the user and pops no hover', async () => {
    host.openAtResult = false; const c = await boot({ report: mock }); await c.handle('pick', fp1)
    expect(host.infos).toEqual(['这个位置已经找不到了，重新体检后再看']); expect(host.calls.map(x => x[0])).not.toContain('showHover')
  })
  it('deep: confirm → running → done note', async () => {
    const c = await boot({ report: clone(mock) }); await c.handle('askDeep', 'web/server.py')
    expect(c.ui).toMatchObject({ view: 'confirm', estimate: { lines: 4820 }, aiLabel: 'Claude Code' })
    await c.handle('confirmDeep'); expect(c.ui.view).toBe('deep'); expect(fake.deepTargets).toEqual(['web/server.py'])
    await fake.finishDeep(0, withServerFindings())
    expect(c.ui).toMatchObject({ view: 'result', note: 'done' })
    expect(host.htmls.at(-1)).toContain('查完了：web/server.py 共查出 2 条问题。')
  })
  it('deep that finds nothing → clean note', async () => {
    const c = await running(); await fake.finishDeep(0)
    expect(c.ui).toMatchObject({ view: 'result', note: 'clean' })
  })
  it('progress events move the bar', async () => {
    const c = await running()
    fake.emit({ event: 'start', chunks: 5, cached: 0 }); fake.emit({ event: 'chunk', file: 'web/server.py', done: 2, total: 5, findings: 1, cached: false })
    expect(c.ui.progress).toEqual({ done: 2, total: 5, findings: 1 })
    fake.emit({ event: 'chunk', file: 'web/server.py', done: 3, total: 5, findings: 2, cached: false })
    expect(c.ui.progress).toEqual({ done: 3, total: 5, findings: 3 })
    expect(host.htmls.at(-1)).toContain('已读约 60%，目前查出 3 条')
  })
  it('stop → stopped note; unexpected exit 4 → broken', async () => {
    const a = await running(); await a.handle('stopDeep'); expect(fake.stopCalls).toBe(1)
    await fake.finishDeep(4); expect(a.ui.note).toBe('stopped'); expect(a.ui.view).toBe('result')
    const b = await running(); fake.emit({ event: 'error', kind: 'timeout', message: 'Claude Code 超过 600 秒没有回应' })
    await fake.finishDeep(4); expect(b.ui.view).toBe('broken'); expect(b.ui.detail).toBe('Claude Code 超过 600 秒没有回应')
  })
  it('stop counts as stopped even when the engine dies without a clean exit code', async () => {
    const c = await running(); await c.handle('stopDeep'); await fake.finishDeep(-1)      // Windows 上停止就是直接结束进程
    expect(c.ui).toMatchObject({ view: 'result', note: 'stopped' })
  })
  it('exit 3 → noai with the engine reason; engine vanished mid-run → broken', async () => {
    const a = await running(); await fake.finishDeep(3, undefined, 'Codex 的登录失效了，请在终端里重新登录 Codex 后再试。\n')
    expect(a.ui).toMatchObject({ view: 'noai', detail: 'Codex 的登录失效了，请在终端里重新登录 Codex 后再试。' })
    const b = await running(); await fake.finishDeep(-1)
    expect(b.ui.view).toBe('broken')
  })
  it('a second deep cannot start while one is running', async () => {
    const c = await running(); await c.handle('askDeep', 'billing/batch.py'); await c.handle('confirmDeep')
    expect(fake.deepTargets).toEqual(['web/server.py']); expect(c.ui.deepTarget).toBe('web/server.py')
    expect(host.infos).toEqual(['正在深查 web/server.py，等它查完或者先停止。'])
  })
  it('cancelDeep goes back to the result without calling the AI', async () => {
    const c = await boot({ report: mock }); await c.handle('askDeep', 'web/server.py'); await c.handle('cancelDeep')
    expect(c.ui.view).toBe('result'); expect(fake.deepTargets).toEqual([])
  })
  it('askDeep before any scan scans first', async () => {
    const c = await boot({ report: null }); await c.handle('askDeep', 'web/server.py')
    expect(fake.scanCalls).toBe(1); expect(c.ui.view).toBe('confirm')
  })
  it('pick opens the real file at the line, then pops the hover', async () => {
    const c = await boot({ report: mock }); await c.handle('pick', fp1)
    expect(host.calls).toEqual([['openAt', 'billing/batch.py', 212], ['showHover']])
    expect(c.ui.selected).toBe(fp1)
  })
  it('pick with a fingerprint that is not in the report does nothing', async () => {
    const c = await boot({ report: mock }); await c.handle('pick', 'nope')
    expect(host.calls).toEqual([]); expect(c.ui.selected).toBeUndefined()
  })
  it('every new report refreshes the squiggles', async () => {
    const c = await boot({ report: mock }); expect(host.findingsSet.at(-1)!.length).toBe(8)
    await c.handle('scan'); expect(host.findingsSet.length).toBe(2)
  })
  it('scan shows 正在体检 first, then the result', async () => {
    const c = await boot({ report: null }); const before = host.htmls.length
    await c.handle('scan')
    expect(host.htmls[before]).toContain('正在体检'); expect(c.ui.view).toBe('result'); expect(host.htmls.at(-1)).toContain('总分')
  })
  it('toggle, openSettings, chooseAI, recheck', async () => {
    const c = await boot({ report: partial() })
    await c.handle('toggle', 'gap'); expect(c.ui.collapsed).toEqual({ gap: true })
    await c.handle('toggle', 'gap'); expect(c.ui.collapsed).toEqual({ gap: false })
    await c.handle('openSettings'); expect(host.settingsCalls).toBe(1)
    await c.handle('askDeep', 'web/server.py'); host.ai = { label: 'Codex', sendsTo: undefined }
    await c.handle('chooseAI'); expect(host.chooseCalls).toBe(1); expect(c.ui).toMatchObject({ view: 'confirm', aiLabel: 'Codex' })
    await c.handle('recheck'); expect(c.ui.view).toBe('result')
  })
  it('unknown action is ignored', async () => {
    const c = await boot({ report: mock }); const before = host.htmls.length
    await c.handle('no-such-action', 'x'); await c.handle('constructor'); await c.handle('__proto__')
    expect(host.htmls.length).toBe(before); expect(c.ui.view).toBe('result')
  })
  it('an engine failure during scan is said, not thrown', async () => {
    const c = await boot({ report: mock })
    fake.scan = async () => { throw new Error('磁盘满了') }
    await c.handle('scan')
    expect(host.infos).toEqual(['体检没做成：磁盘满了']); expect(c.ui.view).toBe('result')
  })
})
