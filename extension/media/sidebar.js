// 侧边栏页面里唯一的脚本：把点击发回扩展，把扩展给的内容换上去。
(function () {
  const vscode = acquireVsCodeApi()
  const app = document.getElementById('app')

  document.addEventListener('click', event => {
    const el = event.target instanceof Element ? event.target.closest('[data-action]') : null
    if (!el) return
    vscode.postMessage({ type: 'action', action: el.getAttribute('data-action'), arg: el.getAttribute('data-arg') ?? undefined })
  })

  window.addEventListener('message', event => {
    const msg = event.data
    if (!msg || msg.type !== 'html' || typeof msg.html !== 'string') return
    // 换内容前记下键盘焦点在哪个按钮上，换完放回去
    const active = document.activeElement
    const key = active && active.getAttribute ? [active.getAttribute('data-action'), active.getAttribute('data-arg')] : null
    // 人展开看着的说明也记下来：深查时会反复重画，不能每次都给收回去
    const details = () => Array.from(app.querySelectorAll('details[data-keep]'))
    const opened = new Set(details().filter(d => d.open).map(d => d.getAttribute('data-keep')))
    app.innerHTML = msg.html
    details().forEach(d => { if (opened.has(d.getAttribute('data-keep'))) d.open = true })
    if (key && key[0]) {
      const again = Array.from(app.querySelectorAll('[data-action]')).find(el => el.getAttribute('data-action') === key[0] && el.getAttribute('data-arg') === key[1])
      if (again) again.focus()
    }
  })

  vscode.postMessage({ type: 'ready' })
})()
