// 侧边栏页面里唯一的脚本：把点击发回扩展，把扩展给的内容换上去。
(function () {
  const vscode = acquireVsCodeApi()
  const app = document.getElementById('app')
  let lastAt                        // 上一张化验单是哪次体检的；刚打开时还不知道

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
    const shown = new Set(Array.from(app.querySelectorAll('[data-show]')).map(el => el.getAttribute('data-show')))
    app.innerHTML = msg.html
    details().forEach(d => { if (opened.has(d.getAttribute('data-keep'))) d.open = true })
    // 换了一次体检结果，章重新盖一下
    const slip = app.querySelectorAll('[data-at]')[0]
    const at = slip ? slip.getAttribute('data-at') : ''
    if (at && lastAt !== undefined && at !== lastAt) app.querySelectorAll('.stamp').forEach(el => el.classList.add('hit'))
    if (at || lastAt === undefined) lastAt = at
    // 新展开的说明、新冒出来的确认框，要让人看得到
    app.querySelectorAll('[data-show]').forEach(el => { if (!shown.has(el.getAttribute('data-show'))) el.scrollIntoView({ block: 'nearest' }) })
    if (key && key[0]) {
      const all = Array.from(app.querySelectorAll('[data-action]'))
      const same = el => el.getAttribute('data-arg') === key[1]
      // 展开、收起是同一个按钮，动作名会变，退一步按它管的那条来认
      const again = all.find(el => same(el) && el.getAttribute('data-action') === key[0]) || (key[1] ? all.find(el => same(el) && el.hasAttribute('aria-expanded')) : undefined)
      if (again) again.focus()
    }
  })

  vscode.postMessage({ type: 'ready' })
})()
