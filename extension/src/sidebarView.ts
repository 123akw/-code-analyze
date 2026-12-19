// 侧边栏视图：一个只装自己资源的网页壳。内容由控制器算好发过来，点击发回给控制器。
import { randomBytes } from 'node:crypto'
import * as vscode from 'vscode'

export class SidebarView implements vscode.WebviewViewProvider {
  static readonly id = 'codeAnalyze.sidebar'
  private view: vscode.WebviewView | undefined
  private ready = false
  private html = ''

  constructor(
    private readonly extensionUri: vscode.Uri,
    private readonly onAction: (action: string, arg?: string) => void,
    private readonly onFirstShow: () => void,
  ) {}

  /** 控制器每次重画都调这个；页面还没开时先记着。 */
  post(html: string): void {
    this.html = html
    if (this.view && this.ready) void this.view.webview.postMessage({ type: 'html', html })
  }

  resolveWebviewView(view: vscode.WebviewView): void {
    this.view = view
    this.ready = false
    const media = vscode.Uri.joinPath(this.extensionUri, 'media')
    view.webview.options = { enableScripts: true, localResourceRoots: [media] }
    view.webview.onDidReceiveMessage((msg: { type?: unknown; action?: unknown; arg?: unknown }) => {
      if (msg?.type === 'ready') {
        this.ready = true
        if (this.html) void view.webview.postMessage({ type: 'html', html: this.html })
      } else if (msg?.type === 'action' && typeof msg.action === 'string') {
        this.onAction(msg.action, typeof msg.arg === 'string' ? msg.arg : undefined)
      }
    })
    view.onDidDispose(() => { this.view = undefined; this.ready = false })
    view.webview.html = this.shell(view.webview, media)
    this.onFirstShow()
  }

  private shell(webview: vscode.Webview, media: vscode.Uri): string {
    const nonce = randomBytes(16).toString('base64')
    const css = webview.asWebviewUri(vscode.Uri.joinPath(media, 'sidebar.css'))
    const js = webview.asWebviewUri(vscode.Uri.joinPath(media, 'sidebar.js'))
    const csp = `default-src 'none'; style-src ${webview.cspSource} 'nonce-${nonce}'; script-src 'nonce-${nonce}'`
    return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">`
      + `<meta http-equiv="Content-Security-Policy" content="${csp}">`
      + `<link rel="stylesheet" nonce="${nonce}" href="${css}"></head>`
      + `<body><div id="app"></div><script nonce="${nonce}" src="${js}"></script></body></html>`
  }
}
