// 侧边栏的全部行为：收到一个动作，调引擎，改界面状态，重新画。不碰 VS Code，宿主从外面给。
import { renderSidebar } from './render'
import { EngineMissing, PythonMissing, ReportUnreadable, type DeepEvent, type Doctor, type Estimate, type Finding, type Report } from './types'
import { buildSidebar, type About, type Tab, type UiState } from './viewModel'

/** 把 VS Code 相关的事隔在外面，测试里用假的。 */
export interface Host {
  post(html: string): void
  openAt(file: string, line: number): Promise<boolean>
  /** 只是打开文件，不动人原来的光标位置。 */
  openFile(file: string): Promise<boolean>
  showHover(): void
  setFindings(findings: Finding[]): void
  info(msg: string): void
  openSettings(): void
  chooseAI(): Promise<void>
  aiLabel(doctor: Doctor): Promise<{ label: string | undefined; sendsTo: string | undefined }>
  askReason(): Promise<string | undefined>
  /** 这条发现现在在第几行（人改过代码以后，行号和结果里记的不一样）。 */
  liveLine(fingerprint: string, line: number): number
  /** 这个文件在编辑器里有没有没保存的改动。 */
  unsaved(file: string): boolean
  /** 现在是哪一版、有没有新版。 */
  about(): About | undefined
  /** 下载并安装新版。 */
  update(): void
  /** 重新加载窗口，让装好的新版生效。 */
  restart(): void
  /** 现在就查一次有没有新版，查到查不到都回话。 */
  checkUpdate(): void
}

export interface EngineLike {
  doctor(): Promise<Doctor>
  readReport(): Promise<Report | null>
  scan(): Promise<Report>
  estimate(target: string, force?: boolean): Promise<Estimate>
  deep(target: string, onEvent: (e: DeepEvent) => void, force?: boolean): { done: Promise<number>; stop(): void }
  ignore(fingerprint: string, reason: string): Promise<Report>
  unignore(fingerprint: string): Promise<Report>
  lastError: string
}

const SECTIONS = ['scope', 'gap', 'ign', 'low']
const TABS: Tab[] = ['find', 'file', 'git']
const CLOSED_AT_FIRST = ['ign', 'scope', 'low']          // 平时收着的栏
const message = (e: unknown): string => (e instanceof Error ? e.message : String(e))

export class Controller {
  ui: UiState = { view: 'empty', collapsed: {} }
  protected report: Report | null = null
  private run: { stop(): void } | undefined
  private stopping = false
  private lastEventError: string | undefined
  private queue: Promise<void> = Promise.resolve()
  private lastIgnored: string | undefined

  protected readonly actions: Record<string, (arg?: string) => Promise<void> | void> = {
    scan: async () => { await this.scan() },
    askDeep: arg => this.askDeep(arg),
    askRecheck: arg => this.askDeep(arg, true),
    confirmDeep: () => this.confirmDeep(),
    stopDeep: () => this.stopDeep(),
    cancelDeep: () => this.cancelDeep(),
    pick: arg => this.pick(arg),
    fold: () => { this.ui.selected = undefined; this.render() },
    openFile: arg => this.openFile(arg),
    tab: arg => { if (TABS.includes(arg as Tab)) { this.ui.tab = arg as Tab; this.render() } },
    seeFound: () => { this.ui.tab = 'find'; this.ui.note = undefined; this.render() },
    toggle: arg => this.toggle(arg),
    clearNote: () => { this.ui.note = undefined; this.lastIgnored = undefined; this.render() },
    ignore: arg => this.ignore(arg),
    undoIgnore: () => this.undoIgnore(),
    unignore: arg => this.unignore(arg),
    recheck: () => this.start(),
    update: () => this.host.update(),
    checkUpdate: () => this.host.checkUpdate(),
    restart: () => this.host.restart(),
    refresh: () => this.render(),
    openSettings: () => this.host.openSettings(),
    chooseAI: () => this.chooseAI(),
  }

  constructor(protected readonly engine: EngineLike, protected readonly host: Host) {}

  /** doctor → 读已有结果 → 决定首屏。 */
  init(): Promise<void> {
    return this.enqueue(() => this.start())
  }

  /** 动作一个接一个做，不交叉。不认识的动作不理。 */
  handle(action: string, arg?: string): Promise<void> {
    if (!Object.prototype.hasOwnProperty.call(this.actions, action)) return Promise.resolve()
    if (action === 'stopDeep') {          // 停止不排队：前面有个输入框开着，也要能马上停
      this.stopDeep()
      return Promise.resolve()
    }
    return this.enqueue(async () => { await this.actions[action](arg) })
  }

  private enqueue(job: () => Promise<void>): Promise<void> {
    this.queue = this.queue.then(job).catch(e => { this.host.info(`出错了：${message(e)}`) })
    return this.queue
  }

  protected render(): void {
    this.host.post(renderSidebar(buildSidebar(this.report, this.ui, this.host.about())))
  }

  protected setReport(report: Report | null): void {
    this.report = report
    if (this.ui.selected && !report?.findings.some(f => f.fingerprint === this.ui.selected)) this.ui.selected = undefined
    this.host.setFindings(report ? report.findings : [])
  }

  /** 引擎用不了时切到对应的说明，返回 true；别的错误原样抛出去。 */
  private engineDown(e: unknown): boolean {
    if (e instanceof PythonMissing) this.ui = { ...this.ui, view: 'nopython', detail: undefined }
    else if (e instanceof EngineMissing) this.ui = { ...this.ui, view: 'noengine', detail: e.message }
    else return false
    this.render()
    return true
  }

  private async start(): Promise<void> {
    if (this.run) return
    this.ui = { view: 'empty', tab: this.ui.tab, collapsed: this.ui.collapsed }
    try {
      await this.engine.doctor()
    } catch (e) {
      if (this.engineDown(e)) return
      throw e
    }
    try {
      this.setReport(await this.engine.readReport())
      this.ui.view = this.report ? 'result' : 'empty'
    } catch (e) {
      if (!(e instanceof ReportUnreadable)) throw e
      this.setReport(null)
      this.ui.view = 'unreadable'
    }
    this.render()
  }

  private busy(): boolean {
    if (!this.run) return false
    this.host.info(`正在深查 ${this.ui.deepTarget}，等它查完或者先停止。`)
    return true
  }

  private async scan(): Promise<boolean> {
    if (this.busy()) return false
    const before = this.ui
    this.ui = { view: 'scanning', tab: before.tab, collapsed: before.collapsed, selected: before.selected }
    this.render()
    try {
      this.setReport(await this.engine.scan())
      this.ui.view = 'result'
      this.render()
      return true
    } catch (e) {
      if (this.engineDown(e)) return false
      this.host.info(`体检没做成：${message(e)}`)
      this.ui = { ...before, view: before.view === 'scanning' ? 'empty' : before.view }
      this.render()
      return false
    }
  }

  /** force：不用上次的结果，全部重查。 */
  private async askDeep(target?: string, force = false): Promise<void> {
    if (!target || this.busy()) return
    if (this.host.unsaved(target)) {         // 引擎读的是磁盘上的文件，查出来的行号会和眼前的对不上
      this.host.info(`${target} 有没保存的改动。深查读的是存盘后的内容，先保存再查。`)
      return
    }
    if (!this.report && !(await this.scan())) return
    try {
      const doctor = await this.engine.doctor()
      const base: UiState = { view: 'noai', tab: 'file', deepTarget: target, force, collapsed: this.ui.collapsed, selected: this.ui.selected }
      if (doctor.selected === null) {
        this.ui = base
      } else {
        const estimate = await this.engine.estimate(target, force)
        const ai = await this.host.aiLabel(doctor)
        this.ui = { ...base, view: 'confirm', estimate, aiLabel: ai.label, aiSendsTo: ai.sendsTo }
      }
    } catch (e) {
      if (this.engineDown(e)) return
      this.host.info(`这个文件现在查不了：${message(e)}`)
      return
    }
    this.render()
  }

  private confirmDeep(): void {
    const target = this.ui.deepTarget
    if (this.run || !target || (this.ui.view !== 'confirm' && this.ui.view !== 'broken')) return
    this.stopping = false
    this.lastEventError = undefined
    this.ui = { ...this.ui, view: 'deep', progress: undefined, note: undefined, detail: undefined }
    const run = this.engine.deep(target, e => this.onDeepEvent(e), this.ui.force === true)
    this.run = run
    this.render()
    // 没起来（比如钥匙串读不了）也要收尾，不能一直停在「正在深查」
    void run.done.then(code => code, () => -1).then(code => this.enqueue(() => this.finished(code)))
  }

  private onDeepEvent(e: DeepEvent): void {
    if (this.ui.view !== 'deep') return
    const found = this.ui.progress?.findings ?? 0
    if (e.event === 'start') {
      this.ui.progress = { done: 0, total: Number(e.chunks) || 0, findings: 0 }
      this.ui.force = false       // 开跑了，旧答案已经扔掉；中断后「接着查」只补没查的，不从头再来
    } else if (e.event === 'chunk') this.ui.progress = { done: Number(e.done) || 0, total: Number(e.total) || 0, findings: found + (Number(e.findings) || 0) }
    else if (e.event === 'error') this.lastEventError = String(e.message ?? '')
    else return
    this.render()
  }

  private async finished(code: number): Promise<void> {
    this.run = undefined
    const target = this.ui.deepTarget ?? ''
    try {
      this.setReport(await this.engine.readReport())
    } catch { /* 读不了就先用手上的结果，下面照常收尾 */ }
    const said = this.engine.lastError.trim().slice(-600) || undefined
    const keep = { deepTarget: target, force: this.ui.force, tab: this.ui.tab, collapsed: this.ui.collapsed, selected: this.ui.selected }
    if (code === 0) {
      const count = this.report ? this.report.findings.filter(f => f.file === target).length : 0
      this.ui = { ...keep, view: 'result', note: count > 0 ? 'done' : 'clean' }
    } else if (this.stopping) {
      this.ui = { ...keep, view: 'result', note: 'stopped' }
    } else if (code === 3) {
      this.ui = { ...keep, view: 'noai', detail: said }
    } else {
      this.ui = { ...keep, view: 'broken', detail: this.lastEventError || said || (code === 4 ? undefined : '分析引擎中途退出了') }
    }
    this.stopping = false
    this.render()
  }

  private stopDeep(): void {
    if (!this.run || this.stopping) return
    this.stopping = true
    this.run.stop()
    this.ui = { ...this.ui, stopping: true }       // 马上让人看到「点到了」
    this.render()
  }

  private cancelDeep(): void {
    if (this.run || !['confirm', 'noai', 'broken'].includes(this.ui.view)) return
    this.ui = { view: this.report ? 'result' : 'empty', tab: this.ui.tab, collapsed: this.ui.collapsed, selected: this.ui.selected }
    this.render()
  }

  private async pick(fingerprint?: string): Promise<void> {
    const f = this.report?.findings.find(x => x.fingerprint === fingerprint)
    if (!f) return
    this.ui.selected = f.fingerprint
    this.ui.tab = 'find'
    if (f.severity === 'low') this.ui.collapsed = { ...this.ui.collapsed, low: false }      // 收着的话选中了也看不见
    this.render()
    if (await this.host.openAt(f.file, this.host.liveLine(f.fingerprint, f.line))) this.host.showHover()
    else this.host.info('这个位置已经找不到了，重新体检后再看')
  }

  private async openFile(file?: string): Promise<void> {
    if (!file || !this.report?.files.some(f => f.path === file)) return
    if (!(await this.host.openFile(file))) this.host.info(`${file} 打不开，可能已经删掉或改名了。重新体检后再看`)
  }

  private toggle(key?: string): void {
    if (!key || !SECTIONS.includes(key)) return
    const now = this.ui.collapsed[key] ?? CLOSED_AT_FIRST.includes(key)
    this.ui.collapsed = { ...this.ui.collapsed, [key]: !now }
    this.render()
  }

  /** 弹输入框问原因 → 调引擎。取消或者没写原因都不忽略。 */
  private async ignore(fingerprint?: string): Promise<void> {
    if (!fingerprint || !this.report?.findings.some(f => f.fingerprint === fingerprint)) {
      this.host.info('这条发现已经不在了，重新体检后再看')
      return
    }
    const answer = await this.host.askReason()
    if (answer === undefined) return
    const reason = answer.trim()
    if (!reason) {
      this.host.info('写一句原因再忽略')
      return
    }
    try {
      this.setReport(await this.engine.ignore(fingerprint, reason))
    } catch (e) {
      this.host.info(`没忽略成：${message(e)}`)
      return
    }
    this.lastIgnored = fingerprint
    this.ui = { ...this.ui, selected: undefined, note: 'ignored' }
    this.render()
  }

  private async undoIgnore(): Promise<void> {
    const fingerprint = this.lastIgnored
    if (!fingerprint) return
    try {
      this.setReport(await this.engine.unignore(fingerprint))
    } catch (e) {
      this.host.info(`没撤销成：${message(e)}`)
      return
    }
    this.lastIgnored = undefined
    this.ui = { ...this.ui, note: undefined, selected: this.report?.findings.some(f => f.fingerprint === fingerprint) ? fingerprint : undefined }
    this.render()
  }

  /** 从「已忽略」那一栏里恢复指定的一条。 */
  private async unignore(fingerprint?: string): Promise<void> {
    if (!fingerprint) return
    try {
      this.setReport(await this.engine.unignore(fingerprint))
    } catch (e) {
      this.host.info(`没恢复成：${message(e)}`)
      return
    }
    if (this.lastIgnored === fingerprint) { this.lastIgnored = undefined; this.ui.note = undefined }
    this.render()
  }

  private async chooseAI(): Promise<void> {
    await this.host.chooseAI()
    const waiting = ['confirm', 'noai', 'broken'].includes(this.ui.view)
    if (waiting && this.ui.deepTarget) await this.askDeep(this.ui.deepTarget, this.ui.force)      // 换了 AI，确认框跟着换
  }
}
