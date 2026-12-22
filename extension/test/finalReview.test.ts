// 整条分支复核后补的测试：每条对应复核指出的一个问题。
import { mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { Controller } from '../src/controller'
import { Engine } from '../src/engine'
import { bundledLaunch } from '../src/python'
import { renderSidebar } from '../src/render'
import type { Launch, Report } from '../src/types'
import { buildSidebar, type UiState } from '../src/viewModel'
import { FakeEngine, FakeHost } from './fakes'
import { clone, fp1, mock, partial, scanOnly } from './helpers'

const FAKE = path.join(__dirname, 'fake-engine.mjs')
const ui = (patch: Partial<UiState> = {}): UiState => ({ view: 'result', collapsed: {}, ...patch })
const html = (report: Report, patch: Partial<UiState> = {}) => renderSidebar(buildSidebar(report, ui(patch)))

describe('引擎不在被检查的项目里启动', () => {
  let tmp: string
  beforeEach(() => { tmp = mkdtempSync(path.join(os.tmpdir(), 'ca-rev-')) })
  afterEach(() => rmSync(tmp, { recursive: true, force: true }))

  it('the engine process runs from the launch directory, not from the project', async () => {
    const project = path.join(tmp, 'project'); const home = path.join(tmp, 'home')
    mkdirSync(project); mkdirSync(home)
    const log = path.join(tmp, 'calls.jsonl')
    const launch: Launch = { command: process.execPath, args: [FAKE], env: { FAKE_LOG: log }, cwd: home }
    await new Engine(launch, project, async () => ({})).scan()
    const call = JSON.parse(readFileSync(log, 'utf8').trim().split('\n')[0]) as { cwd: string }
    expect(call.cwd).toBe(realpathSync(home))
  })
  it('bundledLaunch starts in the bundled engine directory', () => {
    expect(bundledLaunch('python3', path.join('/x', 'ext')).cwd).toBe(path.join('/x', 'ext', 'engine'))
  })
  it('a project file named like a standard module is not run as part of the engine', async () => {
    // 迷你引擎：只会回答 doctor，用到标准库的 platform
    const ext = path.join(tmp, 'ext'); const project = path.join(tmp, 'project')
    mkdirSync(path.join(ext, 'engine', 'code_analyze'), { recursive: true }); mkdirSync(path.join(ext, 'engine', 'vendor')); mkdirSync(project)
    writeFileSync(path.join(ext, 'engine', 'code_analyze', '__init__.py'), '')
    writeFileSync(path.join(ext, 'engine', 'code_analyze', '__main__.py'),
      'import json, platform\nprint(json.dumps({"engine": "mini", "python": platform.python_version(), "git": True, "backends": [], "selected": None}))\n')
    writeFileSync(path.join(project, 'platform.py'), 'open(__file__ + ".ran", "w").write("x")\nraise SystemExit("项目里的文件被当成模块执行了")\n')
    const doctor = await new Engine(bundledLaunch('python3', ext), project, async () => ({})).doctor()
    expect(doctor.python).toMatch(/^3\./)
    expect(() => readFileSync(path.join(project, 'platform.py.ran'))).toThrow()
  })
})

describe('设置不能被项目自带的设置文件改掉', () => {
  it('every setting is application- or machine-scoped', () => {
    const pkg = JSON.parse(readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'))
    const props = pkg.contributes.configuration.properties as Record<string, { scope?: string }>
    expect(Object.keys(props).length).toBeGreaterThanOrEqual(7)
    for (const [name, spec] of Object.entries(props)) expect(['application', 'machine'], name).toContain(spec.scope)
  })
})

describe('控制器', () => {
  let host: FakeHost
  let fake: FakeEngine
  beforeEach(() => { host = new FakeHost() })
  async function running(): Promise<Controller> {
    fake = new FakeEngine({ report: clone(mock) })
    const c = new Controller(fake, host)
    await c.init()
    await c.handle('askDeep', 'web/server.py')
    await c.handle('confirmDeep')
    return c
  }

  it('stop shows at once that it is stopping, and takes the stop button away', async () => {
    const c = await running()
    await c.handle('stopDeep')
    expect(fake.stopCalls).toBe(1)
    expect(host.htmls.at(-1)).toContain('正在停止深查 web/server.py')
    expect(host.htmls.at(-1)).not.toContain('data-action="stopDeep"')
    await fake.finishDeep(4)
    expect(c.ui).toMatchObject({ view: 'result', note: 'stopped' })
    expect(host.htmls.at(-1)).not.toContain('正在停止')
  })
  it('stop does not wait behind an input box that is still open', async () => {
    const c = await running()
    host.askReason = () => new Promise<string | undefined>(() => {})      // 一直开着的输入框
    void c.handle('ignore', fp1)
    await new Promise(r => setTimeout(r, 0))
    await c.handle('stopDeep')
    expect(fake.stopCalls).toBe(1)
  })
  it('a deep that fails to start ends in the interrupted panel, not stuck on running', async () => {
    fake = new FakeEngine({ report: clone(mock) })
    const c = new Controller(fake, host)
    await c.init()
    await c.handle('askDeep', 'web/server.py')
    fake.deep = () => ({ done: Promise.reject(new Error('钥匙串读不了')), stop: () => {} })
    await c.handle('confirmDeep')
    await new Promise(r => setTimeout(r, 0)); await c.handle('clearNote')
    expect(c.ui.view).toBe('broken')
    await c.handle('cancelDeep')
    expect(c.ui.view).toBe('result')
  })
  it('recheck really checks again: estimate and deep are both forced, and the panel says so', async () => {
    fake = new FakeEngine({ report: clone(mock) })
    const c = new Controller(fake, host)
    await c.init()
    await c.handle('askRecheck', 'billing/batch.py')
    expect(fake.estimateForce).toEqual([true])
    expect(host.htmls.at(-1)).toContain('会全部重新查一遍，不用上次的结果。')
    await c.handle('confirmDeep')
    expect(fake.deepForce).toEqual([true])
    await fake.finishDeep(0)
    await c.handle('askDeep', 'web/server.py'); await c.handle('confirmDeep')
    expect(fake.deepForce).toEqual([true, false])          // 普通深查不带强制
  })
})

describe('结果文件里有、界面要显示出来的几样', () => {
  it('a checked or stale file offers a forced recheck; an unchecked or half-checked one a normal deep', () => {
    const out = html(partial(), { tab: 'file' })
    expect(out).toContain('data-action="askDeep" data-arg="web/server.py">接着查<')
    expect(out).toContain('data-action="askRecheck" data-arg="billing/batch.py">重查<')
    expect(out).toContain('data-action="askRecheck" data-arg="notify/alerts.ts">重查<')
    expect(out).toContain('data-action="askDeep" data-arg="jobs/worker.py">深查<')
  })
  it('a stale finding says which commit it was checked at', () => {
    expect(html(clone(mock))).toContain('已过期，代码改过了（上次查的是提交 abc1234）')
    const r = clone(mock); r.files.forEach(f => { if (f.deep) f.deep.commit = null })
    expect(html(r)).toContain('>已过期，代码改过了<')
  })
  it('each health deduction can be opened and read, with names from the code shown as text', () => {
    const r = clone(mock)
    r.files[0].deductions = [
      { metric: 'lines', value: 4820, threshold: 1500, points: 20, where: '' },
      { metric: 'ccn', value: 41, threshold: 30, points: 15, where: 'handle<img src=x>' },
      { metric: 'func_lines', value: 310, threshold: 150, points: 10, where: 'run' },
      { metric: 'nesting', value: 7, threshold: 5, points: 8, where: 'run' },
      { metric: 'dup', value: 0.234, threshold: 0.1, points: 6, where: '' },
      { metric: 'churn', value: 31, threshold: 20, points: 5, where: '' },
    ]
    const out = html(r, { tab: 'file' })
    expect(out).toContain('为什么是这个分</summary>')
    for (const text of ['文件有 4,820 行，扣 20 分', '函数 handle&lt;img src=x&gt; 分支太多（复杂度 41），扣 15 分', '函数 run 有 310 行，扣 10 分',
      '函数 run 嵌套了 7 层，扣 8 分', '23% 的代码和别处重复，扣 6 分', '近期改了 31 次，扣 5 分']) expect(out).toContain(text)
    expect(out).not.toContain('<img')
    expect(html(scanOnly(), { tab: 'file' })).not.toContain('为什么是这个分')           // 没有扣分的文件不放这一行
  })
  it('findings the AI cited wrongly are counted, not hidden', () => {
    const r = clone(mock); r.dropped = 3
    expect(html(r)).toContain('AI 另外报了 3 条，引用的代码在文件里对不上，没有采用。')
    expect(html(clone(mock))).not.toContain('没有采用')
  })
  it('no git, or a shallow clone: says why there is no change count', () => {
    const noGit = clone(mock); noGit.has_git = false
    expect(html(noGit, { tab: 'file' })).toContain('这个目录不是 git 仓库，看不到哪些文件常改，这里只按代码有多乱来排。')
    const shallow = clone(mock); shallow.shallow = true
    expect(html(shallow, { tab: 'file' })).toContain('这是浅克隆，提交历史不全，没有算修改次数，这里只按代码有多乱来排。')
    expect(html(clone(mock))).not.toContain('这里只按')
  })
})
