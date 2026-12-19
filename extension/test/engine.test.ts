import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { Engine } from '../src/engine'
import { EngineFailed, EngineMissing, ReportUnreadable, type Launch } from '../src/types'

const FAKE = path.join(__dirname, 'fake-engine.mjs')
const noEnv = async () => ({})
let tmp: string
let log: string
let fakeLaunch: Launch
let engine: Engine

const calls = () => readFileSync(log, 'utf8').trim().split('\n').map(l => JSON.parse(l) as { argv: string[]; key: string | null })
const write = (rel: string, text: string) => {
  mkdirSync(path.dirname(path.join(tmp, rel)), { recursive: true })
  writeFileSync(path.join(tmp, rel), text)
}

beforeEach(() => {
  tmp = mkdtempSync(path.join(os.tmpdir(), 'ca-ext-'))
  log = path.join(tmp, 'calls.jsonl')
  fakeLaunch = { command: process.execPath, args: [FAKE], env: { FAKE_LOG: log }, cwd: os.tmpdir() }
  engine = new Engine(fakeLaunch, tmp, noEnv)
})
afterEach(() => rmSync(tmp, { recursive: true, force: true }))

describe('engine', () => {
  it('engine that cannot start → EngineMissing', async () => {
    await expect(new Engine({ command: 'no-such-engine', args: [], env: {}, cwd: os.tmpdir() }, tmp, noEnv).doctor()).rejects.toBeInstanceOf(EngineMissing)
  })
  it('doctor returns what the engine printed', async () => {
    expect(await engine.doctor()).toMatchObject({ engine: 'fake', selected: 'claude-code:default' })
    expect(calls()[0].argv.slice(0, 2)).toEqual(['doctor', '--json'])
  })
  it('backend env is fetched fresh for every deep and never passed as an argument', async () => {
    let key = 'sk-1'
    const e = new Engine(fakeLaunch, tmp, async () => ({ CODE_ANALYZE_API_KEY: key }))
    await e.deep('a.py', () => {}).done
    key = 'sk-2'
    await e.deep('a.py', () => {}).done
    expect(calls().map(c => c.key)).toEqual(['sk-1', 'sk-2'])
    expect(calls().map(c => c.argv.join(' ')).join(' ')).not.toContain('sk-')
  })
  it('readReport: null when absent, throws when corrupt or wrong schema', async () => {
    expect(await engine.readReport()).toBeNull()
    write('.code-analyze/report.json', '{oops')
    await expect(engine.readReport()).rejects.toBeInstanceOf(ReportUnreadable)
    write('.code-analyze/report.json', '{"schema": 99}')
    await expect(engine.readReport()).rejects.toBeInstanceOf(ReportUnreadable)
    write('.code-analyze/report.json', '[1]')
    await expect(engine.readReport()).rejects.toBeInstanceOf(ReportUnreadable)
  })
  it('scan is told the project root and returns the fresh report', async () => {
    const report = await engine.scan()
    expect(report.scores.health).toBe(90)
    expect(calls()[0].argv).toEqual(['scan', '--root', tmp])
  })
  it('estimate asks without calling the AI', async () => {
    expect(await engine.estimate('a.py')).toMatchObject({ lines: 100, chunks: 1, backend: 'claude-code:default' })
    expect(calls()[0].argv).toEqual(['deep', '--estimate', '--root', tmp, '--', 'a.py'])
  })
  it('deep streams events and reports exit code', async () => {
    const seen: string[] = []
    expect(await engine.deep('a.py', e => seen.push(e.event)).done).toBe(0)
    expect(seen).toEqual(['start', 'chunk', 'file', 'done'])      // 被拆成两段的一行拼得回来，不是 JSON 的行跳过
  })
  it('stop ends a running deep with code 4', async () => {
    const slow = new Engine({ ...fakeLaunch, env: { ...fakeLaunch.env, FAKE_SLOW: '1' } }, tmp, noEnv)
    const seen: string[] = []
    let started = () => {}
    const ready = new Promise<void>(r => { started = r })
    const run = slow.deep('a.py', e => { seen.push(e.event); if (e.event === 'start') started() })
    await ready
    run.stop()
    expect(await run.done).toBe(4)
    expect(seen).toEqual(['start', 'done'])
  })
  it('deep on an engine that cannot start resolves with -1 instead of hanging', async () => {
    expect(await new Engine({ command: 'no-such-engine', args: [], env: {}, cwd: os.tmpdir() }, tmp, noEnv).deep('a.py', () => {}).done).toBe(-1)
  })
  it('ignore passes the reason as one argument even with spaces and quotes', async () => {
    await engine.ignore('abc', '有意为之 "见 #12"')
    expect(calls()[0].argv).toEqual(['ignore', 'abc', '--reason', '有意为之 "见 #12"', '--root', tmp])
    await engine.unignore('abc')
    expect(calls()[1].argv).toEqual(['unignore', 'abc', '--root', tmp])
  })
  it('a target that looks like an option is still passed as a target', async () => {
    await engine.estimate('--force')
    expect(calls()[0].argv).toEqual(['deep', '--estimate', '--root', tmp, '--', '--force'])
  })
  it('engine saying no → EngineFailed carrying its own words', async () => {
    const failing = new Engine({ ...fakeLaunch, env: { ...fakeLaunch.env, FAKE_FAIL: '1' } }, tmp, noEnv)
    const err = await failing.ignore('abc', 'x').catch(e => e)
    expect(err).toBeInstanceOf(EngineFailed)
    expect(err.message).toContain('没有这条发现')
    expect(err.code).toBe(2)
  })
})
