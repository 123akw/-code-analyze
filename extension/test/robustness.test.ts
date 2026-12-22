// 整仓复查时坐实的扩展问题，每条一个测试。
import { readFileSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import vm from 'node:vm'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { aiLabel, type AiSettings } from '../src/ai'
import { Controller } from '../src/controller'
import { Engine } from '../src/engine'
import { renderSidebar } from '../src/render'
import { EngineFailed, EngineMissing, type Doctor, type Launch } from '../src/types'
import { buildSidebar } from '../src/viewModel'
import { FakeEngine, FakeHost } from './fakes'
import { clone, mock } from './helpers'

describe('重查和换 AI', () => {
  let fake: FakeEngine
  let host: FakeHost
  let c: Controller
  beforeEach(async () => {
    fake = new FakeEngine({ report: clone(mock) }); host = new FakeHost(); c = new Controller(fake, host)
    await c.init()
  })
  it('接着查 after an interrupted recheck continues instead of starting over', async () => {
    await c.handle('askRecheck', 'billing/batch.py'); await c.handle('confirmDeep')
    fake.emit({ event: 'start', chunks: 4, cached: 0 })
    await fake.finishDeep(4)
    expect(c.ui.view).toBe('broken')
    await c.handle('confirmDeep')
    expect(fake.deepForce).toEqual([true, false])
  })
  it('a recheck that never got going is still a full recheck when tried again', async () => {
    await c.handle('askRecheck', 'billing/batch.py'); await c.handle('confirmDeep')
    await fake.finishDeep(-1)
    await c.handle('confirmDeep')
    expect(fake.deepForce).toEqual([true, true])
  })
  it('switching the AI in the confirm box keeps it a full recheck', async () => {
    await c.handle('askRecheck', 'billing/batch.py')
    await c.handle('chooseAI')
    expect(fake.estimateForce).toEqual([true, true])
    await c.handle('confirmDeep')
    expect(fake.deepForce).toEqual([true])
  })
  it('one click on 深查 looks for the AI once and reuses the answer', async () => {
    let calls = 0
    const real = fake.doctor.bind(fake); fake.doctor = () => { calls++; return real() }
    await c.handle('askDeep', 'billing/batch.py')
    expect(calls).toBe(1); expect(host.labelFor).toEqual(['claude-code:default'])
  })
  it('when a deep check breaks off, another AI can be chosen right there', async () => {
    await c.handle('askDeep', 'billing/batch.py'); await c.handle('confirmDeep')
    await fake.finishDeep(4, undefined, 'Claude Code 的额度用完了')
    expect(host.htmls.at(-1)).toContain('data-action="chooseAI"')
    await c.handle('chooseAI')
    expect(c.ui).toMatchObject({ view: 'confirm', deepTarget: 'billing/batch.py' })
  })
})

describe('引擎卡住', () => {
  let tmp: string
  const make = (body: string, limits?: ConstructorParameters<typeof Engine>[3]) => {
    const file = path.join(tmp, 'engine.mjs'); writeFileSync(file, body)
    const launch: Launch = { command: process.execPath, args: [file], env: {}, cwd: os.tmpdir() }
    return new Engine(launch, tmp, async () => ({}), limits)
  }
  beforeEach(() => { tmp = mkdtempSync(path.join(os.tmpdir(), 'ca-hang-')) })
  afterEach(() => rmSync(tmp, { recursive: true, force: true }))

  it('a command that never ends is given up, so the sidebar does not stay busy forever', async () => {
    const e = make('setInterval(() => {}, 1000)', { quickMs: 300, workMs: 300 })
    await expect(e.scan()).rejects.toBeInstanceOf(EngineFailed)
    await expect(e.scan()).rejects.toThrow('没有跑完')
    await expect(e.doctor()).rejects.toBeInstanceOf(EngineMissing)
  })
  it('stop works even when the engine ignores it', async () => {
    const e = make('process.on("SIGTERM", () => {}); console.log(JSON.stringify({ event: "start", chunks: 1 })); setInterval(() => {}, 1000)', { stopMs: 200 })
    let started = () => {}
    const ready = new Promise<void>(r => { started = r })
    const run = e.deep('a.py', () => started())
    await ready
    run.stop()
    expect(await run.done).toBe(-1)
  })
  it('Chinese on stderr survives being cut in the middle of a character', async () => {
    const e = make(`const b = Buffer.from('额度用完了'); process.stderr.write(b.subarray(0, 4)); setTimeout(() => { process.stderr.write(b.subarray(4)); }, 60)`)
    await e.deep('a.py', () => {}).done
    expect(e.lastError).toBe('额度用完了')
  })
})

describe('说实话', () => {
  it('names the repositories inside this one that were not looked at', () => {
    const r = clone(mock); r.has_git = true
    r.scope = { seen: 3, scanned: 3, other: 0, skipped: [], dirs: ['libs/inner'] }
    const page = renderSidebar(buildSidebar(r, { view: 'result', collapsed: { scope: false } }))
    expect(page).toContain('libs/inner'); expect(page).toContain('别的 git 仓库'); expect(page).not.toContain('这里不是 git 仓库')
  })
  it('says so when the endpoint would receive code and key unencrypted', () => {
    const s: AiSettings = { ai: 'api', baseUrl: 'http://api.example.com/v1', model: 'm', claudeModel: '', codexModel: '' }
    const d: Doctor = { engine: '', python: '', git: true, backends: [], selected: null }
    expect(aiLabel(d, s).sendsTo).toBe('api.example.com（http 没有加密，代码和密钥在路上能被看到）')
    for (const local of ['http://localhost:1234/v1', 'http://127.0.0.1:1234/v1', 'http://[::1]:1234/v1']) expect(aiLabel(d, { ...s, baseUrl: local }).sendsTo).not.toContain('加密')
    expect(aiLabel(d, { ...s, baseUrl: 'https://api.example.com/v1' }).sendsTo).toBe('api.example.com')
  })
})

describe('重画时不把人展开的东西收起来', () => {
  it('every foldable detail has its own name', () => {
    const r = clone(mock)
    r.scope = { seen: 9, scanned: 3, other: 0, dirs: [], skipped: [{ reason: 'unsupported', count: 1, kinds: [{ kind: '.sh', count: 1 }], paths: ['a.sh'] }, { reason: 'large', count: 1, kinds: [], paths: ['b.py'] }] }
    r.files.forEach(f => { f.deductions = [{ metric: 'lines', value: 900, threshold: 500, points: 5, where: '' }] })
    const page = renderSidebar(buildSidebar(r, { view: 'result', collapsed: { scope: false } }))
    const names = [...page.matchAll(/<details[^>]*>/g)].map(m => /data-keep="([^"]+)"/.exec(m[0])?.[1])
    expect(names.length).toBeGreaterThan(2)
    expect(names).not.toContain(undefined); expect(new Set(names).size).toBe(names.length)
  })
  it('a new result is stamped with a thump, a redraw or reopening is not', () => {
    let at = ''; let hits = 0
    const app = {
      set innerHTML(html: string) { at = html },
      querySelectorAll: (sel: string) => (sel === '[data-at]' ? (at ? [{ getAttribute: () => at }] : []) : sel === '.stamp' ? [{ classList: { add() { hits++ } } }] : []),
    }
    let send: (e: { data: unknown }) => void = () => {}
    vm.runInNewContext(readFileSync(path.join(__dirname, '..', 'media', 'sidebar.js'), 'utf8'), {
      acquireVsCodeApi: () => ({ postMessage() {} }), Element: class {},
      document: { getElementById: () => app, addEventListener() {}, activeElement: null },
      window: { addEventListener: (_: string, f: typeof send) => { send = f } },
    })
    const show = (html: string) => { send({ data: { type: 'html', html } }); return hits }
    expect([show('第一次'), show('第一次'), show(''), show('第二次'), show('第二次')]).toEqual([0, 0, 0, 1, 1])      // 空的是「正在体检」
  })
  it('the page script opens them again after new content arrives', () => {
    // 一个只够这段脚本用的假页面：换内容就换成一批新的、全收着的 details
    const box = (keep: string, open = false) => ({ open, getAttribute: (k: string) => (k === 'data-keep' ? keep : null) })
    let list = [box('hot:a.py', true), box('hot:b.py')]
    const app = {
      set innerHTML(_: string) { list = [box('hot:a.py'), box('hot:b.py')] },
      querySelectorAll: (sel: string) => (sel === 'details[data-keep]' ? list : []),
    }
    let onMessage: (e: { data: unknown }) => void = () => {}
    vm.runInNewContext(readFileSync(path.join(__dirname, '..', 'media', 'sidebar.js'), 'utf8'), {
      acquireVsCodeApi: () => ({ postMessage() {} }), Element: class {},
      document: { getElementById: () => app, addEventListener() {}, activeElement: null },
      window: { addEventListener: (_: string, f: typeof onMessage) => { onMessage = f } },
    })
    onMessage({ data: { type: 'html', html: '<p>新内容</p>' } })
    expect(list.map(d => d.open)).toEqual([true, false])
  })
})
