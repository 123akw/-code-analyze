// 扩展入口：把控制器接到 VS Code 上。这里只做接线，行为都在 controller.ts。
import { mkdir, readFile, readdir, rm, writeFile } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import * as vscode from 'vscode'
import { aiLabel, backendEnv, runChooseAI, type AiSettings, type AiStore, type AiUi } from './ai'
import { Controller, type EngineLike, type Host } from './controller'
import { findingsAt, toDiagnostics } from './editorLink'
import { LiveLines } from './liveLines'
import { Engine } from './engine'
import { bundledLaunch, candidates, findPython, probeVersion } from './python'
import { NotFound, httpsGet, redirectOf } from './net'
import { hoverMarkdown } from './render'
import { SidebarView } from './sidebarView'
import type { DeepEvent, Doctor, Finding, Launch } from './types'
import { HOUR, RELEASE_PAGE, Updater } from './update'

/** 第一次用到时才去找 Python、起引擎；设置改了或点了「重新检测」就重新找。 */
class LazyEngine implements EngineLike {
  private engine: Promise<Engine> | undefined
  private current: Engine | undefined

  constructor(private readonly root: string, private readonly extensionDir: string, private readonly backendEnv: () => Promise<Record<string, string>>) {}

  reset(): void { this.engine = undefined }

  private get(): Promise<Engine> {
    this.engine ??= this.launch().then(l => (this.current = new Engine(l, this.root, this.backendEnv)))
    this.engine.catch(() => { this.engine = undefined })       // 没找到就下次再找，不记住失败
    return this.engine
  }

  private async launch(): Promise<Launch> {
    const cfg = vscode.workspace.getConfiguration('codeAnalyze')
    const custom = (cfg.get<string>('enginePath') ?? '').trim()
    if (custom) return { command: custom, args: [], env: {}, cwd: this.extensionDir }
    const python = await findPython(candidates(cfg.get<string>('pythonPath') ?? '', process.platform), probeVersion)
    return bundledLaunch(python.bin, this.extensionDir)
  }

  get lastError(): string { return this.current?.lastError ?? '' }
  set lastError(v: string) { if (this.current) this.current.lastError = v }
  async doctor() { return (await this.get()).doctor() }
  async readReport() { return (await this.get()).readReport() }
  async scan() { return (await this.get()).scan() }
  async estimate(target: string, force = false) { return (await this.get()).estimate(target, force) }
  async ignore(fingerprint: string, reason: string) { return (await this.get()).ignore(fingerprint, reason) }
  async unignore(fingerprint: string) { return (await this.get()).unignore(fingerprint) }
  deep(target: string, onEvent: (e: DeepEvent) => void, force = false) {
    let stop = () => {}
    let stopped = false
    const done = this.get().then(engine => {
      const run = engine.deep(target, onEvent, force)
      stop = run.stop
      if (stopped) run.stop()
      return run.done
    }, () => -1)
    return { done, stop: () => { stopped = true; stop() } }
  }
}

const SECRET = 'codeAnalyze.apiKey'
const SETTING: Record<keyof AiSettings, string> = { ai: 'ai', baseUrl: 'api.baseUrl', model: 'api.model', claudeModel: 'claudeCode.model', codexModel: 'codex.model' }

/** 设置存在 VS Code 的用户设置里，密钥只存进系统钥匙串，一个接口地址一把。 */
function aiStore(context: vscode.ExtensionContext): AiStore {
  const cfg = () => vscode.workspace.getConfiguration('codeAnalyze')
  const text = (key: keyof AiSettings) => cfg().get<string>(SETTING[key]) ?? ''
  return {
    get: () => {
      const ai = text('ai')
      return { ai: ai === 'claude-code' || ai === 'codex' || ai === 'api' ? ai : 'auto', baseUrl: text('baseUrl'), model: text('model'), claudeModel: text('claudeModel'), codexModel: text('codexModel') }
    },
    set: async patch => {
      for (const [key, value] of Object.entries(patch) as [keyof AiSettings, string][]) {
        await cfg().update(SETTING[key], value, vscode.ConfigurationTarget.Global)
      }
    },
    getKey: async slot => context.secrets.get(`${SECRET}:${slot}`),
    setKey: async (slot, key) => { await context.secrets.store(`${SECRET}:${slot}`, key) },
  }
}

const aiUi: AiUi = {
  async pick(items, title) {
    const shown = items.map((item, index) => ({ label: item.label, description: item.description, picked: item.picked, index }))
    const quick = vscode.window.createQuickPick<(typeof shown)[number]>()
    quick.title = '代码体检'
    quick.placeholder = title
    quick.items = shown
    quick.activeItems = shown.filter(i => i.picked)
    return new Promise(resolve => {
      let chosen: number | undefined
      quick.onDidAccept(() => { chosen = quick.selectedItems[0]?.index; quick.hide() })
      quick.onDidHide(() => { quick.dispose(); resolve(chosen) })
      quick.show()
    })
  },
  input: o => Promise.resolve(vscode.window.showInputBox({
    title: '代码体检', prompt: o.prompt, placeHolder: o.placeholder, value: o.value, password: o.password, ignoreFocusOut: true,
    validateInput: o.validate ? v => o.validate!(v) ?? null : undefined,
  })),
}

/** Codex 存在本机的模型清单；读不到就只给「缺省」和「自己填」。 */
async function codexModelCache(): Promise<string | undefined> {
  try {
    return await readFile(path.join(process.env.CODEX_HOME || path.join(os.homedir(), '.codex'), 'models_cache.json'), 'utf8')
  } catch {
    return undefined
  }
}

const NO_DOCTOR: Doctor = { engine: '', python: '', git: false, backends: [], selected: null }

/** 关窗口时把还在跑的深查停掉。 */
let shutdown: (() => void) | undefined

export function activate(context: vscode.ExtensionContext): void {
  const folder = vscode.workspace.workspaceFolders?.[0]
  let controller: Controller | undefined
  let started = false

  // 自己查新版。只去 GitHub 的版本页，不带项目里的任何东西；有新版先问，点了才装
  const version = String((context.extension.packageJSON as { version?: unknown }).version ?? '')
  const updater = new Updater({
    current: version,
    enabled: () => vscode.workspace.getConfiguration('codeAnalyze').get<boolean>('checkUpdates', true),
    now: () => Date.now(),
    get: key => context.globalState.get(`update.${key}`),
    set: async (key, value) => { await context.globalState.update(`update.${key}`, value) },
    latestLocation: () => redirectOf(RELEASE_PAGE, 15_000),
    fetchText: async url => {
      try {
        return Buffer.from(await httpsGet(url, { maxBytes: 4096, timeoutMs: 15_000 })).toString('utf8')
      } catch (e) {
        if (e instanceof NotFound) return undefined
        throw e
      }
    },
    download: (url, maxBytes) => Promise.resolve(vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: '代码体检：正在下载新版' },
      () => httpsGet(url, { maxBytes, timeoutMs: 120_000 }))),
    save: async (bytes, name) => {
      const dir = context.globalStorageUri.fsPath
      await mkdir(dir, { recursive: true })
      for (const old of await readdir(dir)) {          // 只留最新这一份安装包
        if (/^code-analyze-.*\.vsix$/.test(old)) await rm(path.join(dir, old), { force: true })
      }
      const file = path.join(dir, name)
      await writeFile(file, bytes)
      return file
    },
    install: async file => { await vscode.commands.executeCommand('workbench.extensions.installExtension', vscode.Uri.file(file)) },
    restart: async () => { await vscode.commands.executeCommand('workbench.action.reloadWindow') },
    ask: async (msg, ...buttons) => vscode.window.showInformationMessage(msg, ...buttons),
    openPage: () => { void vscode.env.openExternal(vscode.Uri.parse(RELEASE_PAGE)) },
    changed: () => { if (started) void controller?.handle('refresh') },
  })
  context.subscriptions.push(vscode.commands.registerCommand('codeAnalyze.checkUpdate', () => updater.check(true)))
  void updater.check().catch(() => undefined)
  // 窗口一直开着不关的人也要能收到：每小时看一眼，check 自己会挡掉一小时内的重复
  const hourly = setInterval(() => { void updater.check().catch(() => undefined) }, HOUR)
  context.subscriptions.push({ dispose: () => clearInterval(hourly) })

  const view = new SidebarView(
    context.extensionUri,
    (action, arg) => { void controller?.handle(action, arg) },
    () => { if (!started) { started = true; void controller?.init() } },
  )
  context.subscriptions.push(vscode.window.registerWebviewViewProvider(SidebarView.id, view))

  if (!folder) {
    view.post('<div class="screen"><p>先打开一个项目文件夹，再来体检。</p></div>')
    const none = () => { void vscode.window.showInformationMessage('先打开一个项目文件夹，再来体检。') }
    for (const id of ['scan', 'deep', 'stopDeep', 'chooseAI', 'ignore', 'unignore']) {
      context.subscriptions.push(vscode.commands.registerCommand(`codeAnalyze.${id}`, none))
    }
    return
  }

  const root = folder.uri.fsPath
  const store = aiStore(context)
  const engine = new LazyEngine(root, context.extensionPath, () => backendEnv(store))
  const doctor = () => engine.doctor().catch(() => NO_DOCTOR)

  /** 项目里的文件 → 相对路径（用 / 分隔）；不在项目里的返回 undefined。 */
  const relOf = (uri: vscode.Uri): string | undefined => {
    if (uri.scheme !== 'file') return undefined
    const rel = path.relative(root, uri.fsPath)
    return !rel || rel.startsWith('..') || path.isAbsolute(rel) ? undefined : rel.split(path.sep).join('/')
  }

  // 发现落到代码上：波浪线（诊断）、悬浮说明、小灯泡。都用编辑器自带的，不另画页面。
  // 行号用 live 里的：人接着改代码，波浪线和悬浮说明要跟着那行代码走。
  const live = new LiveLines()
  const diagnostics = vscode.languages.createDiagnosticCollection('代码体检')
  const LEVEL = { error: vscode.DiagnosticSeverity.Error, warning: vscode.DiagnosticSeverity.Warning, info: vscode.DiagnosticSeverity.Information }
  const pickedLine = vscode.window.createTextEditorDecorationType({ isWholeLine: true, backgroundColor: new vscode.ThemeColor('diffEditor.removedLineBackground') })
  let decorated: vscode.TextEditor | undefined
  const clearPicked = () => { decorated?.setDecorations(pickedLine, []); decorated = undefined }
  const uriOf = (file: string) => vscode.Uri.file(path.join(root, file))
  const openDoc = (file: string) => { const key = uriOf(file).toString(); return vscode.workspace.textDocuments.find(d => d.uri.toString() === key) }
  const linesOf = (doc: vscode.TextDocument): string[] => Array.from({ length: doc.lineCount }, (_, i) => doc.lineAt(i).text)

  /** 画波浪线：只给一个文件名就只重画那个文件。 */
  const draw = (only?: string) => {
    const all = toDiagnostics(live.current())
    if (only === undefined) diagnostics.clear()
    for (const file of only === undefined ? [...all.keys()] : [only]) {
      const doc = openDoc(file)
      diagnostics.set(uriOf(file), (all.get(file) ?? []).map(spec => {
        const at = spec.line - 1
        const range = doc && at >= 0 && at < doc.lineCount
          ? new vscode.Range(at, doc.lineAt(at).firstNonWhitespaceCharacterIndex, at, doc.lineAt(at).text.length)
          : new vscode.Range(Math.max(0, at), 0, Math.max(0, at), 999)      // 文件没打开：先画整行，打开时再按内容对准
        const d = new vscode.Diagnostic(range, spec.message, LEVEL[spec.severity])
        d.source = '代码体检'
        d.code = spec.code
        return d
      }))
    }
  }

  const showFindings = (next: Finding[]) => {
    live.reset(next)
    clearPicked()
    for (const doc of vscode.workspace.textDocuments) {       // 已经开着的文件：按现在的内容对一下位置（可能有没保存的改动）
      const rel = relOf(doc.uri)
      if (rel && live.touches(rel)) live.sync(rel, linesOf(doc))
    }
    draw()
  }

  const here = (doc: vscode.TextDocument, line: number): Finding[] => {
    const rel = relOf(doc.uri)
    return rel ? findingsAt(live.current(), rel, line + 1) : []
  }

  context.subscriptions.push(
    vscode.workspace.onDidChangeTextDocument(e => {
      const rel = relOf(e.document.uri)
      if (!rel || !e.contentChanges.length || !live.touches(rel)) return
      live.edit(rel, e.contentChanges.map(c => ({ startLine: c.range.start.line, startChar: c.range.start.character, endLine: c.range.end.line, endChar: c.range.end.character, text: c.text })), linesOf(e.document))
      draw(rel)
    }),
    vscode.workspace.onDidOpenTextDocument(doc => {
      const rel = relOf(doc.uri)
      if (!rel || !live.touches(rel)) return
      live.sync(rel, linesOf(doc))
      draw(rel)
    }),
    vscode.workspace.onDidCloseTextDocument(doc => {
      const rel = relOf(doc.uri)
      if (!rel || !live.touches(rel)) return
      live.forget(rel)
      draw(rel)
    }),
  )

  context.subscriptions.push(
    diagnostics,
    pickedLine,
    vscode.languages.registerHoverProvider({ scheme: 'file' }, {
      provideHover(doc, position) {
        const found = here(doc, position.line)
        if (!found.length) return undefined
        const md = new vscode.MarkdownString(found.map(hoverMarkdown).join('\n\n---\n\n'))
        md.supportHtml = false
        md.isTrusted = { enabledCommands: ['codeAnalyze.ignore'] }       // 只放行「忽略」这一条命令
        return new vscode.Hover(md, doc.lineAt(position.line).range)
      },
    }),
    vscode.languages.registerCodeActionsProvider({ scheme: 'file' }, {
      provideCodeActions(doc, range) {
        return here(doc, range.start.line).map(f => {
          const action = new vscode.CodeAction('代码体检：这条不算问题，忽略它', vscode.CodeActionKind.QuickFix)
          action.command = { command: 'codeAnalyze.ignore', title: action.title, arguments: [f.fingerprint] }
          return action
        })
      },
    }, { providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] }),
  )

  const host: Host = {
    post: html => view.post(html),
    async openAt(file, line) {
      try {
        const uri = vscode.Uri.file(path.join(root, file))
        const doc = await vscode.workspace.openTextDocument(uri)
        if (line < 1 || line > doc.lineCount) return false
        // 已经在某一栏开着就切过去，没开就在主编辑区打开
        const open = vscode.window.visibleTextEditors.find(e => e.document.uri.toString() === uri.toString())
        const editor = await vscode.window.showTextDocument(doc, { viewColumn: open?.viewColumn ?? vscode.ViewColumn.One, preview: true })
        const at = new vscode.Position(line - 1, doc.lineAt(line - 1).firstNonWhitespaceCharacterIndex)
        editor.selection = new vscode.Selection(at, at)
        editor.revealRange(new vscode.Range(at, at), vscode.TextEditorRevealType.InCenter)
        clearPicked()
        editor.setDecorations(pickedLine, [doc.lineAt(line - 1).range])
        decorated = editor
        return true
      } catch {
        return false
      }
    },
    async openFile(file) {
      try {
        const uri = vscode.Uri.file(path.join(root, file))
        const open = vscode.window.visibleTextEditors.find(e => e.document.uri.toString() === uri.toString())
        await vscode.window.showTextDocument(await vscode.workspace.openTextDocument(uri), { viewColumn: open?.viewColumn ?? vscode.ViewColumn.One, preview: true })
        return true
      } catch {
        return false
      }
    },
    showHover: () => { void vscode.commands.executeCommand('editor.action.showHover') },
    setFindings: showFindings,
    info: msg => { void vscode.window.showInformationMessage(msg) },
    openSettings: () => { void vscode.commands.executeCommand('workbench.action.openSettings', 'codeAnalyze') },
    chooseAI: async () => { await runChooseAI(store, await doctor(), aiUi, await codexModelCache()) },
    aiLabel: async doctor => aiLabel(doctor, store.get()),
    askReason: async () => vscode.window.showInputBox({
      title: '代码体检', prompt: '为什么不算问题？写一句，同事以后也看得到。', placeHolder: '比如：这里的重试由上一层统一做了', ignoreFocusOut: true,
    }),
    liveLine: (fingerprint, line) => live.lineOf(fingerprint, line),
    unsaved: file => openDoc(file)?.isDirty ?? false,
    about: () => ({ version, update: updater.available, installed: updater.installed }),
    update: () => { void updater.apply() },
    restart: () => { void updater.restart() },
    checkUpdate: () => { void updater.check(true) },
  }

  controller = new Controller(engine, host)
  shutdown = () => { void controller?.handle('stopDeep') }
  context.subscriptions.push({ dispose: () => shutdown?.() })
  const act = async (action: string, arg?: string, showSidebar = true) => {
    if (!started) { started = true; await controller!.init() }
    if (showSidebar) await vscode.commands.executeCommand(`${SidebarView.id}.focus`)
    await controller!.handle(action, arg)
  }

  context.subscriptions.push(
    vscode.commands.registerCommand('codeAnalyze.scan', () => act('scan')),
    vscode.commands.registerCommand('codeAnalyze.stopDeep', () => act('stopDeep')),
    vscode.commands.registerCommand('codeAnalyze.chooseAI', () => act('chooseAI')),
    // 从代码上的悬浮说明或小灯泡点过来：不抢走编辑器的焦点
    vscode.commands.registerCommand('codeAnalyze.ignore', (fingerprint?: unknown) => (typeof fingerprint === 'string' ? act('ignore', fingerprint, false) : undefined)),
    vscode.commands.registerCommand('codeAnalyze.unignore', () => act('undoIgnore', undefined, false)),
    vscode.commands.registerCommand('codeAnalyze.deep', (uri?: vscode.Uri) => {
      const target = uri ?? vscode.window.activeTextEditor?.document.uri
      if (!target) return
      const rel = relOf(target)
      if (!rel) {
        void vscode.window.showInformationMessage('这个文件不在当前项目里，查不了。')
        return
      }
      return act('askDeep', rel)
    }),
    vscode.workspace.onDidChangeConfiguration(e => {
      if (e.affectsConfiguration('codeAnalyze.pythonPath') || e.affectsConfiguration('codeAnalyze.enginePath')) {
        engine.reset()
        if (started) void controller!.handle('recheck')
      }
    }),
  )

  // 一激活就把上次的结果读出来：重启以后不用点开侧边栏，代码上的波浪线也在
  if (!started) { started = true; void controller.init() }
}

export function deactivate(): void {
  shutdown?.()
  shutdown = undefined
}
