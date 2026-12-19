// 扩展入口：把控制器接到 VS Code 上。这里只做接线，行为都在 controller.ts。
import { readFile } from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import * as vscode from 'vscode'
import { aiLabel, backendEnv, runChooseAI, type AiSettings, type AiStore, type AiUi } from './ai'
import { Controller, type EngineLike, type Host } from './controller'
import { Engine } from './engine'
import { bundledLaunch, candidates, findPython, probeVersion } from './python'
import { SidebarView } from './sidebarView'
import type { DeepEvent, Doctor, Finding, Launch } from './types'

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
    if (custom) return { command: custom, args: [], env: {} }
    const python = await findPython(candidates(cfg.get<string>('pythonPath') ?? '', process.platform), probeVersion)
    return bundledLaunch(python.bin, this.extensionDir)
  }

  get lastError(): string { return this.current?.lastError ?? '' }
  set lastError(v: string) { if (this.current) this.current.lastError = v }
  async doctor() { return (await this.get()).doctor() }
  async readReport() { return (await this.get()).readReport() }
  async scan() { return (await this.get()).scan() }
  async estimate(target: string) { return (await this.get()).estimate(target) }
  async ignore(fingerprint: string, reason: string) { return (await this.get()).ignore(fingerprint, reason) }
  async unignore(fingerprint: string) { return (await this.get()).unignore(fingerprint) }
  deep(target: string, onEvent: (e: DeepEvent) => void) {
    let stop = () => {}
    let stopped = false
    const done = this.get().then(engine => {
      const run = engine.deep(target, onEvent)
      stop = run.stop
      if (stopped) run.stop()
      return run.done
    }, () => -1)
    return { done, stop: () => { stopped = true; stop() } }
  }
}

const SECRET = 'codeAnalyze.apiKey'
const SETTING: Record<keyof AiSettings, string> = { ai: 'ai', baseUrl: 'api.baseUrl', model: 'api.model', claudeModel: 'claudeCode.model', codexModel: 'codex.model' }

/** 设置存在 VS Code 的用户设置里，密钥只存进系统钥匙串。 */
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
    getKey: async () => context.secrets.get(SECRET),
    setKey: async key => { await context.secrets.store(SECRET, key) },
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

export function activate(context: vscode.ExtensionContext): void {
  const folder = vscode.workspace.workspaceFolders?.[0]
  let controller: Controller | undefined
  let started = false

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
        return true
      } catch {
        return false
      }
    },
    showHover: () => { void vscode.commands.executeCommand('editor.action.showHover') },
    setFindings: (_findings: Finding[]) => { /* 波浪线在任务 17 接上 */ },
    info: msg => { void vscode.window.showInformationMessage(msg) },
    openSettings: () => { void vscode.commands.executeCommand('workbench.action.openSettings', 'codeAnalyze') },
    chooseAI: async () => { await runChooseAI(store, await doctor(), aiUi, await codexModelCache()) },
    aiLabel: async () => aiLabel(await doctor(), store.get()),
    askReason: async () => undefined,
  }

  controller = new Controller(engine, host)
  const act = async (action: string, arg?: string) => {
    if (!started) { started = true; await controller!.init() }
    await vscode.commands.executeCommand(`${SidebarView.id}.focus`)
    await controller!.handle(action, arg)
  }

  context.subscriptions.push(
    vscode.commands.registerCommand('codeAnalyze.scan', () => act('scan')),
    vscode.commands.registerCommand('codeAnalyze.stopDeep', () => act('stopDeep')),
    vscode.commands.registerCommand('codeAnalyze.chooseAI', () => act('chooseAI')),
    vscode.commands.registerCommand('codeAnalyze.deep', (uri?: vscode.Uri) => {
      const target = uri ?? vscode.window.activeTextEditor?.document.uri
      if (!target || target.scheme !== 'file') return
      const rel = path.relative(root, target.fsPath)
      if (!rel || rel.startsWith('..') || path.isAbsolute(rel)) {
        void vscode.window.showInformationMessage('这个文件不在当前项目里，查不了。')
        return
      }
      return act('askDeep', rel.split(path.sep).join('/'))
    }),
    vscode.workspace.onDidChangeConfiguration(e => {
      if (e.affectsConfiguration('codeAnalyze.pythonPath') || e.affectsConfiguration('codeAnalyze.enginePath')) {
        engine.reset()
        if (started) void controller!.handle('recheck')
      }
    }),
  )
}

export function deactivate(): void {}
