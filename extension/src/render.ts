// 把侧边栏模型变成 HTML 片段，以及悬浮说明的 Markdown。纯函数。
// 不写内联样式、不写内联脚本（内容安全策略会拦）；可点的东西都是带 data-action 的按钮。
import type { Finding } from './types'
import { LAYER_CN, sevText, whoText, type Btn, type FindingRow, type HotRow, type Panel, type Screen, type SidebarModel, type Slip } from './viewModel'

export function esc(s: string): string {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;')
}

const p = (text: string, cls = '') => `<p${cls ? ` class="${cls}"` : ''}>${esc(text)}</p>`

function button(b: Btn): string {
  const arg = b.arg === undefined ? '' : ` data-arg="${esc(b.arg)}"`
  return `<button class="${b.primary ? 'pri' : 'sub'}" data-action="${esc(b.action)}"${arg}>${esc(b.label)}</button>`
}

const buttons = (bs: Btn[]) => (bs.length ? `<div class="btns">${bs.map(button).join('')}</div>` : '')

/** 进度条用 SVG 画：宽度是属性不是样式，内容安全策略不拦。 */
function bar(width: number | 'busy', tone = 'accent', cls = ''): string {
  if (width === 'busy') return `<div class="bar busy ${cls}" role="progressbar" aria-label="进行中"><span></span></div>`
  const w = Math.max(0, Math.min(100, Math.round(width)))
  return `<svg class="bar ${cls}" viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true"><rect class="track" width="100" height="6"/><rect class="fill tone-${tone}" width="${w}" height="6"/></svg>`
}

function screen(s: Screen): string {
  return `<div class="screen">${s.title ? p(s.title, `strong tone-${s.tone ?? 'fg'}`) : ''}${s.lines.map(l => p(l)).join('')}`
    + `${s.busy ? bar('busy') : ''}${s.dim ? p(s.dim, 'dim') : ''}${s.detail ? `<pre class="detail">${esc(s.detail)}</pre>` : ''}${buttons(s.buttons)}</div>`
}

function panel(x: Panel): string {
  return `<div class="panel border-${x.border}">${p(x.title, 'strong')}${x.bar === undefined ? '' : bar(x.bar)}`
    + `${x.lines.map(l => p(l, x.bar === undefined ? '' : 'dim')).join('')}${x.warn ? p(x.warn, 'tone-warn') : ''}${x.dim ? p(x.dim, 'dim') : ''}${buttons(x.buttons)}</div>`
}

const chevron = (open: boolean) =>
  `<svg class="chev${open ? ' open' : ''}" aria-hidden="true" width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M4 2l4 4-4 4"/></svg>`

function section(key: string, open: boolean, title: string, titleCls: string, aside: string, body: string): string {
  return `<section><button class="sec" data-action="toggle" data-arg="${key}" aria-expanded="${open}">${chevron(open)}`
    + `<span class="${titleCls}">${esc(title)}</span>${aside ? `<span class="aside">${esc(aside)}</span>` : ''}</button>${open ? body : ''}</section>`
}

/** 盖在化验单上的红章。边缘用滤镜弄毛一点，像真的印泥。 */
function stamp(s: NonNullable<Slip['stamp']>): string {
  const label = `${s.top} ${s.value}，${s.word}`
  return `<svg class="stamp tone-${s.tone}" viewBox="0 0 112 112" role="img" aria-label="${esc(label)}">`
    + '<defs><filter id="ink"><feTurbulence baseFrequency=".9" numOctaves="2" seed="4"/><feDisplacementMap in="SourceGraphic" scale="1.1"/></filter></defs>'
    + '<g transform="rotate(-13 56 56)" fill="none" stroke="currentColor" filter="url(#ink)"><circle cx="56" cy="56" r="48" stroke-width="3"/><circle cx="56" cy="56" r="43"/>'
    + `<g fill="currentColor" stroke="none" text-anchor="middle"><text x="56" y="35" font-size="14">${esc(s.top)}</text><text x="56" y="67" font-size="36">${esc(s.value)}</text><text x="56" y="87" font-size="17">${esc(s.word)}</text></g></g></svg>`
}

function slip(s: Slip, about: string): string {
  const meta = [s.project, s.when, s.cover].filter(Boolean)
  return `<div class="slip"${s.at ? ` data-at="${esc(s.at)}"` : ''}><div class="name"><span class="title">代码体检单</span>${about}</div>`
    + `${meta.length ? `<div class="meta">${meta.map(t => `<span>${esc(t)}</span>`).join('')}</div>` : ''}`
    + `<table class="lab"><thead><tr><th>项目</th><th>结果，60 及格</th></tr></thead><tbody>${s.rows.map(r =>
      `<tr><td>${esc(r.label)}</td><td class="${r.low ? 'tone-err' : r.value === '待查' ? 'none' : ''}">${esc(r.value)}${r.low ? '<span aria-label="偏低"> ↓</span>' : ''}</td></tr>`).join('')}</tbody></table>`
    + `${s.stamp ? stamp(s.stamp) : ''}</div>`
}

function findingRow(f: FindingRow, grouped = false): string {
  const part = (label: string, text: string) => (text ? `<dt>${label}</dt><dd>${esc(text)}</dd>` : '')
  return `<button class="row${f.on ? ' on' : ''}" data-action="${f.on ? 'fold' : 'pick'}" data-arg="${esc(f.fp)}" aria-expanded="${f.on}">`
    + `<span class="sev tone-${f.tone}">${esc(f.sev)}</span><span class="col"><span>${esc(f.title)}</span>`
    + `<span class="meta"><span class="mono">${esc(grouped ? f.spot : f.where)}</span>${(grouped ? f.lost : f.stale) ? `<span>${esc(grouped ? f.lost : f.stale)}</span>` : ''}</span></span></button>`
    + (f.on ? `<div class="more" data-show="find:${esc(f.fp)}"><dl>${part('会怎么出事', f.how)}${part('谁会先发现', f.who)}${part('怎么改', f.fix)}${part('真实病例', f.example)}</dl>`
      + `<div class="btns"><button class="sub" data-action="pick" data-arg="${esc(f.fp)}">跳到代码</button>${f.next ? `<button class="sub" data-action="pick" data-arg="${esc(f.next)}">下一条</button>` : ''}<button class="sub" data-action="ignore" data-arg="${esc(f.fp)}">不算问题，忽略</button></div></div>` : '')
}

const fileName = (path: string) => {
  const cut = path.lastIndexOf('/')
  return `<button class="open" data-action="openFile" data-arg="${esc(path)}" title="打开这个文件"><b>${esc(path.slice(cut + 1))}</b> <span class="dim">${esc(path.slice(0, Math.max(0, cut)))}</span></button>`
}

function findTab(m: SidebarModel): string {
  const offered = new Set<string>()          // 「重查」每个文件给一个就够
  // 同一个文件有好几条时，文件名和「改过了」只在上面说一次
  const list = (rows: FindingRow[]) => rows.map((f, i) => {
    const grouped = rows[i - 1]?.file === f.file || rows[i + 1]?.file === f.file
    if (!grouped || rows[i - 1]?.file === f.file) return findingRow(f, grouped)
    const was = m.changed[f.file]
    const again = was && !offered.has(f.file) && m.view !== 'deep' ? `<button class="sub" data-action="askDeep" data-arg="${esc(f.file)}">${esc(was.button)}</button>` : ''
    offered.add(f.file)
    return `<div class="grp"><div class="col">${fileName(f.file)}${was ? `<span class="dim">${esc(was.text)}</span>` : ''}</div>${again}</div>${findingRow(f, true)}`
  }).join('')
  const empty = m.findEmpty === 'unchecked' ? p('还没有问题可看。深查过的文件，查出的问题会列在这里。', 'dim pad')
    : m.findEmpty === 'clean' ? p('深查过的文件里没发现清单上的问题。', 'dim pad') : ''
  const gap = m.gaps.length
    ? section('gap', m.open.gap, '缺的环节', '', '', `<div class="gaps">${m.gaps.map(g =>
        `<div class="gap"><span>${esc(g.layer)}</span><span class="dim">${g.count} 处</span><span>${esc(g.names)}</span></div>`).join('')}</div>`)
    : ''
  return `${empty}${m.first.length ? `<h2 class="tone-err">客户会比你先发现</h2>${list(m.first)}` : ''}`
    + `${m.findings.length ? `${m.first.length ? '<h2>其他问题</h2>' : '<h2>问题</h2>'}${list(m.findings)}` : ''}`
    + `${m.low.length ? section('low', m.open.low, '小毛病', '', `${m.low.length} 条，有空再收拾`, list(m.low)) : ''}`
    + `${m.findNote ? p(m.findNote, 'dim pad') : ''}${gap}`
}

function fileRow(h: HotRow): string {
  const facts = [`${h.lines} 行`, h.churn === null ? '' : `90 天改 ${h.churn} 次`, h.status === '已过期' ? '改过了，要重查' : h.status === '已查' && h.by ? `${h.by} 查过` : h.status].filter(Boolean).join('，')
  return `<div class="file"><span class="mark tone-${h.tone}" title="健康分，${esc(h.grade)}">${esc(h.health)}</span><div class="col">`
    + fileName(h.path)
    + `<span class="dim">${esc(facts)}</span>`
    + `${h.why.length ? `<details class="why" data-keep="hot:${esc(h.path)}"><summary>${esc(h.grade)}，为什么是这个分</summary><ul>${h.why.map(w => `<li>${esc(w)}</li>`).join('')}</ul></details>` : ''}</div>`
    + `<button class="sub" data-action="${esc(h.action)}" data-arg="${esc(h.path)}">${esc(h.button)}</button></div>`
}

function fileTab(m: SidebarModel): string {
  // 确认框就放在它说的那个文件下面；从右键菜单来的、不在列表里的文件，放在列表最上面
  const box = m.panel && !m.docked ? `<div data-show="confirm:${esc(m.panel.file ?? '')}">${panel(m.panel)}</div>` : ''
  const listed = m.hot.some(h => h.path === m.panel?.file)
  return `${box && !listed ? box : ''}${m.hotNote ? p(m.hotNote, 'dim pad') : ''}`
    + `${m.hot.length ? '<h2>越乱、改得越勤，排得越前</h2>' : p('没有健康分低的文件。想深查某个文件，在资源管理器里右键它，选「代码体检：深查这个文件」。', 'dim pad')}`
    + m.hot.map(h => fileRow(h) + (listed && h.path === m.panel?.file ? box : '')).join('')
}

function gitTab(m: SidebarModel): string {
  const g = m.git
  if (!g) return ''
  return `<div class="git">${g.lines.length ? `<div>${g.lines.map((l, i) => p(l, i === 0 && g.lines.length > 1 ? 'kai' : '')).join('')}</div>` : ''}`
    + `${g.items.map(i => `<div>${p(i.say, 'kai')}${p(i.fact)}${p(i.tip, 'dim')}${i.names.length
      ? `<details class="why" data-keep="git:${esc(i.id)}"><summary>看是哪些分支</summary><ul>${i.names.map(n => `<li class="mono">${esc(n)}</li>`).join('')}${i.more ? `<li>${esc(i.more)}</li>` : ''}</ul></details>` : ''}</div>`).join('')}`
    + `${p(g.tail, 'dim')}</div>`
}

function results(m: SidebarModel): string {
  const n = m.next
  const order = `<div class="order">${m.slip?.missing ? p(m.slip.missing, 'dim') : ''}${n ? p(`医嘱：${n.text}`, 'kai') : ''}`
    + `<div class="btns">${n?.button ? button(n.button) : ''}${m.canScan ? '<button class="sub" data-action="scan">重新体检</button>' : ''}</div></div>`
  const tabs = `<div class="tabs">${m.tabs.map(t => `<button data-action="tab" data-arg="${t.key}" aria-pressed="${t.key === m.tab}">${esc(t.label)}</button>`).join('')}</div>`
  const body = m.tab === 'find' ? findTab(m) : m.tab === 'git' ? gitTab(m) : fileTab(m)

  const sc = m.scope
  const scope = sc
    ? section('scope', m.open.scope, '体检范围', '', sc.aside, `<div class="scope">${sc.lines.map(l => p(l)).join('')}${sc.groups.map(g =>
        `<div>${p(g.text)}${g.paths.length ? `<details class="why" data-keep="scope:${esc(g.reason)}"><summary>看是哪些文件</summary><ul>${g.paths.map(f => `<li class="mono">${esc(f)}</li>`).join('')}`
        + `${g.more ? `<li>${esc(g.more)}</li>` : ''}</ul></details>` : ''}</div>`).join('')}${sc.tail.map(l => p(l, 'dim')).join('')}</div>`)
    : ''
  const ign = m.ignored.length
    ? section('ign', m.open.ign, '已忽略', '', `${m.ignored.length} 条`, `<div>${m.ignored.map(i =>
        `<div class="hot"><div class="col"><span>${esc(i.title)}</span><span class="meta"><span class="mono">${esc(i.where)}</span></span>`
        + `<span class="dim">原因：${esc(i.reason)}</span></div><button class="sub" data-action="unignore" data-arg="${esc(i.fp)}">恢复</button></div>`).join('')}</div>`)
    : ''
  const rules = `<details class="rules" data-keep="rules"><summary>这些分怎么算的</summary>${p('健康分看代码有多乱，体检就有。另外三项只算深查过的文件；哪一项还有高危问题没处理，就不会高于 59 分。超过 1000 行的文件，按平均每千行有多少问题来扣。')}</details>`
  return `<div class="results">${order}${tabs}<div class="list">${body}</div>${scope}${ign}${rules}</div>`
}

export function renderSidebar(m: SidebarModel): string {
  const a = m.about
  const about = !a ? ''
    : `<span class="ver">版本 ${esc(a.version)}</span>`
      + (a.installed ? `<button class="sub" data-action="restart">重新加载，换成 ${esc(a.installed)}</button>`
        : a.update ? `<button class="sub" data-action="update">更新到 ${esc(a.update)}</button>`
          : '<button class="quiet" data-action="checkUpdate">检查更新</button>')
  const top = m.slip ? slip(m.slip, about) : a ? `<div class="top">${about}</div>` : ''
  const docked = m.panel && m.docked ? panel(m.panel)
    : m.note ? `<div class="note">${p(m.note.text)}<button class="sub" data-action="${esc(m.note.action)}">${esc(m.note.button)}</button></div>` : ''
  return `${top}${m.screen ? screen(m.screen) : ''}${m.hasResults ? results(m) : ''}${docked ? `<div class="dock">${docked}</div>` : ''}`
}

/** 把模型写的文字变成不会被当成 Markdown 或 HTML 的一行。 */
export function mdEsc(s: string): string {
  return String(s).replace(/\s+/g, ' ').trim()
    .replace(/[\\`*_[\]()#|~]/g, '\\$&')
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

/** 鼠标停在有问题的那一行时浮出来的说明。只有最后那条「忽略」链接是命令。 */
export function hoverMarkdown(f: Finding): string {
  const rows: [string, string][] = [['会怎么出事', f.how], ['谁会先发现', whoText(f.first_seen_by)], ['建议怎么改', f.fix]]
  if (f.case.trim()) rows.push(['真实病例', f.case])
  const parts = [
    `代码体检　严重程度：${sevText(f.severity)}　${LAYER_CN[f.layer] ?? ''}层　清单 ${mdEsc(f.item)}：${mdEsc(f.item_name)}`,
    `**${mdEsc(f.title)}**`,
    ...rows.map(([label, text]) => `**${label}**　${mdEsc(text)}`),
  ]
  if (f.status === 'stale') parts.push('已过期：查完以后这个文件改过，重查后才准。')
  if (f.status === 'recheck') parts.push('待重查：原来那行代码找不到了，重查后才准。')
  parts.push('---', `[这条不算问题，忽略它](command:codeAnalyze.ignore?${encodeURIComponent(JSON.stringify([f.fingerprint]))})`)
  return parts.join('\n\n')
}
