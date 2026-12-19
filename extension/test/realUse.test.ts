// 装进真的 VS Code 试用后补的测试：每条对应一个试出来的、或者之前记下没修的问题。
import { mkdtempSync, readFileSync, rmSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { backendEnv, keySlot, runChooseAI, type AiSettings, type AiStore, type AiUi } from '../src/ai'
import { Controller } from '../src/controller'
import { Engine } from '../src/engine'
import { renderSidebar } from '../src/render'
import type { Doctor, Launch, Report } from '../src/types'
import { buildSidebar, type UiState } from '../src/viewModel'
import { FakeEngine, FakeHost } from './fakes'
import { clone, fp1, mock, scanOnly } from './helpers'

const FAKE = path.join(__dirname, 'fake-engine.mjs')
const ui = (patch: Partial<UiState> = {}): UiState => ({ view: 'result', collapsed: {}, ...patch })
const html = (report: Report, patch: Partial<UiState> = {}) => renderSidebar(buildSidebar(report, ui(patch)))

function withIgnored(): Report {
  const r = clone(mock)
  r.ignored_count = 2
  r.ignored = [
    { fingerprint: 'ig1', file: 'billing/batch.py', line: 40, item: 'G2', title: '重试会重复扣款', reason: '上一层有幂等键 <见 #12>', at: '2026-12-01' },
    { fingerprint: 'ig2', file: 'jobs/worker.py', line: 7, item: 'A1', title: '失败只写日志', reason: '这是一次性脚本', at: '2026-12-02' },
  ]
  return r
}

describe('点发现跳到代码：行号用现在的', () => {
  it('opens at the line the code has moved to, not the one in the report', async () => {
    const host = new FakeHost(); host.live[fp1] = 99
    const c = new Controller(new FakeEngine({ report: clone(mock) }), host); await c.init()
    await c.handle('pick', fp1)
    expect(host.calls[0]).toEqual(['openAt', mock.findings[0].file, 99])
  })
})

describe('没保存的文件不拿去深查', () => {
  it('says to save first and does not ask the engine anything', async () => {
    const host = new FakeHost(); host.unsavedFiles.add('web/server.py')
    const fake = new FakeEngine({ report: clone(mock) })
    const c = new Controller(fake, host); await c.init()
    await c.handle('askDeep', 'web/server.py')
    expect(fake.estimateCalls).toBe(0)
    expect(c.ui.view).toBe('result')
    expect(host.infos).toEqual(['web/server.py 有没保存的改动。深查读的是存盘后的内容，先保存再查。'])
  })
})

describe('已忽略的能看到、能恢复', () => {
  it('the section is closed until asked for and shows how many', () => {
    const page = html(withIgnored())
    expect(page).toContain('data-arg="ign" aria-expanded="false"')
    expect(page).toContain('已忽略')
    expect(page).toContain('2 条')
    expect(page).not.toContain('重试会重复扣款')
  })
  it('opened, each entry shows what, where, why, and a restore button', () => {
    const page = html(withIgnored(), { collapsed: { ign: false } })
    expect(page).toContain('重试会重复扣款')
    expect(page).toContain('billing/batch.py:40')
    expect(page).toContain('原因：上一层有幂等键 &lt;见 #12&gt;')
    expect(page).toContain('data-action="unignore" data-arg="ig1"')
    expect(page).toContain('>恢复<')
  })
  it('nothing ignored, no section', () => {
    expect(html(clone(mock))).not.toContain('data-arg="ign"')
  })
  it('the section opens on the first click', async () => {
    const host = new FakeHost()
    const c = new Controller(new FakeEngine({ report: withIgnored() }), host); await c.init()
    await c.handle('toggle', 'ign')
    expect(host.htmls.at(-1)).toContain('data-arg="ign" aria-expanded="true"')
    await c.handle('toggle', 'ign')
    expect(host.htmls.at(-1)).toContain('data-arg="ign" aria-expanded="false"')
  })
  it('restore asks the engine for that one and redraws', async () => {
    const host = new FakeHost(); const fake = new FakeEngine({ report: withIgnored() })
    const c = new Controller(fake, host); await c.init()
    await c.handle('unignore', 'ig2')
    expect(fake.unignoreCalls).toEqual(['ig2'])
    expect(host.findingsSet.length).toBe(2)
  })
})

describe('一块都没查成时，不说「标成没查完」', () => {
  it('stopped before anything was read', () => {
    const page = html(scanOnly(), { note: 'stopped', deepTarget: 'web/server.py' })
    expect(page).toContain('已停止。web/server.py 这次还没查出结果，没有留下记录。')
    expect(page).not.toContain('没查完')
  })
  it('stopped after part of it was read keeps the old wording', () => {
    const r = clone(mock)
    r.files[0].deep = { status: 'partial', backend: 'claude-code:default', commit: null, checked_at: '', covered: [[1, 1200]], uncovered: [[1201, 4820]], impl: 100, guard: 100, alert: 100 }
    expect(html(r, { note: 'stopped', deepTarget: r.files[0].path })).toContain('只查了一部分，标成「没查完」')
  })
  it('broken after part of it was read keeps the old wording', () => {
    const r = clone(mock)
    r.files[0].deep = { status: 'partial', backend: 'claude-code:default', commit: null, checked_at: '', covered: [[1, 1200]], uncovered: [[1201, 4820]], impl: 100, guard: 100, alert: 100 }
    expect(html(r, { view: 'broken', deepTarget: r.files[0].path, detail: '超时了' })).toContain(`${r.files[0].path} 标成「没查完」`)
  })
  it('broken before anything was read', () => {
    const page = html(scanOnly(), { view: 'broken', deepTarget: 'web/server.py', detail: 'Claude Code 的登录失效了。' })
    expect(page).toContain('Claude Code 的登录失效了。web/server.py 这次没有查出结果。')
    expect(page).not.toContain('没查完')
  })
})

describe('引擎调用', () => {
  let tmp: string
  let log: string
  beforeEach(() => { tmp = mkdtempSync(path.join(os.tmpdir(), 'ca-use-')); log = path.join(tmp, 'calls.jsonl') })
  afterEach(() => rmSync(tmp, { recursive: true, force: true }))
  const launch = (): Launch => ({ command: process.execPath, args: [FAKE], env: { FAKE_LOG: log }, cwd: tmp })
  const calls = () => readFileSync(log, 'utf8').trim().split('\n').map(l => JSON.parse(l) as { argv: string[] })

  it('a reason that starts with a dash is still one value, not an option', async () => {
    await new Engine(launch(), tmp, async () => ({})).ignore('abc', '-- 见 #12')
    expect(calls()[0].argv).toEqual(['ignore', 'abc', '--reason=-- 见 #12', '--root', tmp])
  })
  it('what the last deep run said on stderr does not leak into the next one', async () => {
    let n = 0
    const engine = new Engine(launch(), tmp, async (): Promise<Record<string, string>> => (n++ === 0 ? { FAKE_STDERR: '第一次的报错' } : {}))
    await engine.deep('a.py', () => {}).done
    expect(engine.lastError).toContain('第一次的报错')
    await engine.deep('a.py', () => {}).done
    expect(engine.lastError).toBe('')
  })
})

describe('密钥跟着接口地址走', () => {
  const NONE: AiSettings = { ai: 'auto', baseUrl: '', model: '', claudeModel: '', codexModel: '' }
  const doctor: Doctor = { engine: '0.1.0', python: '3.12.1', git: true, backends: [], selected: null }
  function store() {
    let s = { ...NONE }
    const keys = new Map<string, string>()
    const st: AiStore = { get: () => ({ ...s }), set: async p => { s = { ...s, ...p } }, getKey: async slot => keys.get(slot), setKey: async (slot, v) => { keys.set(slot, v) } }
    return { st, keys }
  }
  const answers = (list: (number | string)[]): AiUi => ({ pick: async () => list.shift() as number, input: async () => list.shift() as string })

  it('one slot per scheme, host and port', () => {
    expect(keySlot('https://Api.Example.com/v1/')).toBe('https://api.example.com')
    expect(keySlot('https://api.example.com:8443/v1')).toBe('https://api.example.com:8443')
    expect(keySlot('http://api.example.com/v1')).not.toBe(keySlot('https://api.example.com/v1'))
    expect(keySlot('不是地址')).toBe('')
  })
  it('pointing the address somewhere else does not send the old key there', async () => {
    const { st } = store()
    await runChooseAI(st, doctor, answers([2, 'https://a.example.com/v1', 'm', 'sk-for-a']))
    expect((await backendEnv(st)).CODE_ANALYZE_API_KEY).toBe('sk-for-a')
    await st.set({ baseUrl: 'https://b.example.net/v1' })
    expect((await backendEnv(st)).CODE_ANALYZE_API_KEY).toBeUndefined()
    await st.set({ baseUrl: 'https://a.example.com/v2' })
    expect((await backendEnv(st)).CODE_ANALYZE_API_KEY).toBe('sk-for-a')
  })
})

describe('扩展清单', () => {
  const pkg = JSON.parse(readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'))
  it('wakes up on its own in a project that was examined before, so squiggles are there after a restart', () => {
    expect(pkg.activationEvents).toContain('workspaceContains:.code-analyze/report.json')
  })
  it('the open file can be sent to deep check from the editor itself', () => {
    expect(pkg.contributes.menus['editor/context'].map((m: { command: string }) => m.command)).toContain('codeAnalyze.deep')
  })
})
