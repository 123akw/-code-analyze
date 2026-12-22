// 测试用的假引擎和假宿主：控制器只认这两个接口，不碰 VS Code。
import type { EngineLike, Host } from '../src/controller'
import { EngineFailed, EngineMissing, PythonMissing, ReportUnreadable, type DeepEvent, type Doctor, type Estimate, type Finding, type Report } from '../src/types'
import { clone, mock } from './helpers'

export interface BootOptions { python?: 'missing'; doctor?: 'missing'; report?: Report | null | 'corrupt'; selected?: string | null }

export class FakeEngine implements EngineLike {
  estimateCalls = 0
  scanCalls = 0
  ignoreCalls: [string, string][] = []
  unignoreCalls: string[] = []
  deepTargets: string[] = []
  stopCalls = 0
  estimateForce: boolean[] = []
  deepForce: boolean[] = []
  lastError = ''
  report: Report | null | 'corrupt'
  private finish?: (code: number) => void
  private onEvent?: (e: DeepEvent) => void
  private ignored: Finding[] = []

  constructor(private readonly o: BootOptions) { this.report = o.report === undefined ? null : o.report }

  async doctor(): Promise<Doctor> {
    if (this.o.python === 'missing') throw new PythonMissing('没找到 Python')
    if (this.o.doctor === 'missing') throw new EngineMissing('引擎起不来：No module named code_analyze')
    const selected = this.o.selected === undefined ? 'claude-code:default' : this.o.selected
    return { engine: '0.1.0', python: '3.12.1', git: true, backends: [{ id: 'claude-code', found: selected !== null, version: '2.1' }], selected }
  }
  async readReport(): Promise<Report | null> {
    if (this.report === 'corrupt') throw new ReportUnreadable('结果文件不是完整的 JSON')
    return this.report ? clone(this.report) : null
  }
  async scan(): Promise<Report> {
    this.scanCalls++
    if (this.report === null || this.report === 'corrupt') this.report = clone(mock)
    return clone(this.report)
  }
  async estimate(target: string, force = false): Promise<Estimate> {
    this.estimateCalls++
    this.estimateForce.push(force)
    const lines = (this.report as Report).files.find(f => f.path === target)?.lines ?? 100
    return { lines, chunks: Math.ceil(lines / 1200), cached_chunks: 0, minutes: Math.max(1, Math.round(lines / 600)), backend: 'claude-code:default' }
  }
  deep(target: string, onEvent: (e: DeepEvent) => void, force = false): { done: Promise<number>; stop(): void } {
    this.deepTargets.push(target)
    this.deepForce.push(force)
    this.onEvent = onEvent
    const done = new Promise<number>(resolve => { this.finish = resolve })
    return { done, stop: () => { this.stopCalls++ } }
  }
  emit(e: DeepEvent) { this.onEvent?.(e) }
  /** 让正在跑的深查以这个退出码结束；report 是结束时引擎写下的新结果。 */
  async finishDeep(code: number, report?: Report, lastError = '') {
    if (report) this.report = report
    this.lastError = lastError
    this.finish?.(code)
    await new Promise(r => setTimeout(r, 0))
  }
  async ignore(fp: string, reason: string): Promise<Report> {
    this.ignoreCalls.push([fp, reason])
    const r = this.report as Report
    const hit = r.findings.find(f => f.fingerprint === fp)
    if (!hit) throw new EngineFailed(`没有这条发现：${fp}`, 2)
    this.ignored.push(hit)
    r.findings = r.findings.filter(f => f.fingerprint !== fp); r.ignored_count++
    return clone(r)
  }
  async unignore(fp: string): Promise<Report> {
    this.unignoreCalls.push(fp)
    const r = this.report as Report
    const hit = this.ignored.find(f => f.fingerprint === fp)
    if (hit) { r.findings.unshift(hit); r.ignored_count--; this.ignored = this.ignored.filter(f => f !== hit) }
    return clone(r)
  }
}

export class FakeHost implements Host {
  calls: unknown[][] = []
  infos: string[] = []
  htmls: string[] = []
  findingsSet: Finding[][] = []
  openAtResult = true
  reason: string | undefined = undefined
  chooseCalls = 0
  settingsCalls = 0
  ai: { label: string | undefined; sendsTo: string | undefined } = { label: 'Claude Code', sendsTo: undefined }
  live: Record<string, number> = {}
  unsavedFiles = new Set<string>()
  post(html: string) { this.htmls.push(html) }
  async openAt(file: string, line: number) { this.calls.push(['openAt', file, line]); return this.openAtResult }
  opened: string[] = []
  async openFile(file: string) { if (this.openAtResult) this.opened.push(file); return this.openAtResult }
  showHover() { this.calls.push(['showHover']) }
  setFindings(findings: Finding[]) { this.findingsSet.push(findings) }
  info(msg: string) { this.infos.push(msg) }
  openSettings() { this.settingsCalls++ }
  async chooseAI() { this.chooseCalls++ }
  labelFor: unknown[] = []
  async aiLabel(doctor: Doctor) { this.labelFor.push(doctor.selected); return this.ai }
  async askReason() { return this.reason }
  liveLine(fingerprint: string, line: number) { return this.live[fingerprint] ?? line }
  unsaved(file: string) { return this.unsavedFiles.has(file) }
  aboutNow: { version: string; update?: string; installed?: string } | undefined = undefined
  about() { return this.aboutNow }
  update() { this.calls.push(['update']) }
  restart() { this.calls.push(['restart']) }
  checkUpdate() { this.calls.push(['checkUpdate']) }
}

/** 往结果里加两条 web/server.py 的发现，当作深查查出来的。 */
export function withServerFindings(): Report {
  const r = clone(mock)
  const make = (fp: string, line: number): Finding => ({ ...r.findings[0], fingerprint: fp, file: 'web/server.py', line, item: 'G4', item_name: '状态进得去出不来', title: '重启期间挂起的任务，重启后没人再排它' })
  r.findings.push(make('f9a000000009', 1904), make('f10a00000010', 2210))
  r.files[0].deep = { status: 'checked', backend: 'claude-code:default', commit: null, checked_at: '2026-12-19T09:00:00Z', covered: [[1, 4820]], uncovered: [], impl: 100, guard: 40, alert: 100 }
  return r
}
