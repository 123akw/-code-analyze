// 把侧边栏模型变成 HTML 片段，以及悬浮说明的 Markdown。纯函数。
// 不写内联样式、不写内联脚本（内容安全策略会拦）；可点的东西都是带 data-action 的按钮。
import type { Finding, FirstSeenBy } from './types'
import { LAYER_CN, sevText, type Btn, type FindingRow, type Panel, type Screen, type SidebarModel } from './viewModel'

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

function findingRow(f: FindingRow): string {
  return `<button class="row${f.on ? ' on' : ''}" data-action="pick" data-arg="${esc(f.fp)}">`
    + `<span class="sev tone-${f.tone}">${esc(f.sev)}</span><span class="col"><span>${esc(f.title)}</span>`
    + `<span class="meta"><span class="mono">${esc(f.where)}</span>${f.stale ? `<span>${esc(f.stale)}</span>` : ''}</span></span></button>`
}

function results(m: SidebarModel): string {
  const head = m.total !== null
    ? `<div class="total"><span class="big">${esc(m.total)}</span><span>总分</span><span class="dim">已深查 ${esc(m.cover)} 的代码</span></div>`
    : p('还没有总分。实现、防护、告警三项要深查过才有分数，从下面的热点里挑一个文件点「深查」。')
  const scores = m.scores.map(s =>
    `<div class="score"><span>${esc(s.label)}</span>${bar(s.width, s.tone)}<span class="num${s.value === '未查' ? ' dim' : ''}">${esc(s.value)}</span><span class="tone-${s.tone}">${esc(s.tag)}</span></div>`).join('')
  const top = `<div class="summary">${head}<div class="scores">${scores}</div>`
    + `${p('健康分看代码有多乱，体检就有。另外三项只算深查过的文件；哪一项还有高危问题没处理，就不会高于 59 分。', 'dim')}</div>`

  const sc = m.scope
  const scope = sc
    ? section('scope', m.open.scope, '体检范围', '', sc.aside, `<div class="scope">${sc.lines.map(l => p(l)).join('')}${sc.groups.map(g =>
        `<div>${p(g.text)}${g.paths.length ? `<details class="why" data-keep="scope:${esc(g.reason)}"><summary>看是哪些文件</summary><ul>${g.paths.map(f => `<li class="mono">${esc(f)}</li>`).join('')}`
        + `${g.more ? `<li>${esc(g.more)}</li>` : ''}</ul></details>` : ''}</div>`).join('')}${sc.tail.map(l => p(l, 'dim')).join('')}</div>`)
    : ''

  const first = m.first.length
    ? section('first', m.open.first, '客户会比你先发现的问题', 'tone-err', String(m.first.length), `<div>${m.first.map(findingRow).join('')}</div>`)
    : ''

  const hotRows = m.hot.map(h =>
    `<div class="hot"><div class="col"><span class="mono">${esc(h.path)}</span><span class="meta"><span>${esc(h.lines)} 行</span>`
    + `${h.churn === null ? '' : `<span>近 90 天改 ${esc(h.churn)} 次</span>`}<span class="tone-${h.tone}">健康 ${esc(h.health)} ${esc(h.grade)}</span>`
    + `${h.status ? `<span>${esc(h.status)}</span>` : ''}${h.by ? `<span>由 ${esc(h.by)} 查</span>` : ''}</span>`
    + `${h.why.length ? `<details class="why" data-keep="hot:${esc(h.path)}"><summary>为什么是这个分</summary><ul>${h.why.map(w => `<li>${esc(w)}</li>`).join('')}</ul></details>` : ''}</div>`
    + `<button class="sub" data-action="${esc(h.action)}" data-arg="${esc(h.path)}">${esc(h.button)}</button></div>`).join('')
  const hot = section('hot', m.open.hot, '热点', '', '又乱又常改的文件，最该先看',
    `<div>${m.hotNote ? p(m.hotNote, 'dim pad') : ''}${hotRows || p('没有健康分低的文件。想深查某个文件，在资源管理器里右键它，选「代码体检：深查这个文件」。', 'dim pad')}</div>`)

  const g = m.git
  const gitCol = g
    ? section('git', m.open.git, '分支和提交', '', g.verdict, `<div class="git">${g.lines.length ? `<div>${g.lines.map((l, i) => p(l, i === 0 && g.lines.length > 1 ? 'say' : '')).join('')}</div>` : ''}`
      + `${g.items.map(i => `<div>${p(i.say, 'say')}${p(i.fact)}${p(i.tip, 'dim')}${i.names.length
        ? `<details class="why" data-keep="git:${esc(i.id)}"><summary>看是哪些分支</summary><ul>${i.names.map(n => `<li class="mono">${esc(n)}</li>`).join('')}${i.more ? `<li>${esc(i.more)}</li>` : ''}</ul></details>` : ''}</div>`).join('')}`
      + `${p(g.tail, 'dim')}</div>`)
    : ''

  const empty = m.findEmpty === 'unchecked' ? p('还没有发现。深查过的文件，查出的问题会列在这里。', 'dim pad')
    : m.findEmpty === 'clean' ? p('深查过的文件里没发现清单上的问题。', 'dim pad') : ''
  const find = section('find', m.open.find, '发现', '', m.findSummary, `<div>${empty}${m.findings.map(findingRow).join('')}${m.findNote ? p(m.findNote, 'dim pad') : ''}</div>`)

  const gap = m.gaps.length
    ? section('gap', m.open.gap, '缺的环节', '', '', `<div class="gaps">${m.gaps.map(g =>
        `<div class="gap"><span>${esc(g.layer)}</span><span class="dim">${g.count} 处</span><span>${esc(g.names)}</span></div>`).join('')}</div>`)
    : ''
  const ign = m.ignored.length
    ? section('ign', m.open.ign, '已忽略', '', `${m.ignored.length} 条`, `<div>${m.ignored.map(i =>
        `<div class="hot"><div class="col"><span>${esc(i.title)}</span><span class="meta"><span class="mono">${esc(i.where)}</span></span>`
        + `<span class="dim">原因：${esc(i.reason)}</span></div><button class="sub" data-action="unignore" data-arg="${esc(i.fp)}">恢复</button></div>`).join('')}</div>`)
    : ''
  return `<div class="results">${top}${scope}${first}${hot}${gitCol}${find}${gap}${ign}</div>`
}

export function renderSidebar(m: SidebarModel): string {
  const a = m.about
  const ver = !a ? ''
    : `<span class="ver">版本 ${esc(a.version)}</span>`
      + (a.installed ? `<button class="sub" data-action="restart">重新加载，换成 ${esc(a.installed)}</button>`
        : a.update ? `<button class="sub" data-action="update">更新到 ${esc(a.update)}</button>`
          : '<button class="quiet" data-action="checkUpdate">检查更新</button>')
  const top = m.canScan || a ? `<div class="top">${ver}${m.canScan ? '<button class="sub" data-action="scan">重新体检</button>' : ''}</div>` : ''
  const note = m.note
    ? `<div class="note">${p(m.note.text)}<button class="sub" data-action="${esc(m.note.action)}">${esc(m.note.button)}</button></div>`
    : ''
  return `${top}${m.screen ? screen(m.screen) : ''}${m.panel ? panel(m.panel) : ''}${note}${m.hasResults ? results(m) : ''}`
}

export function whoText(v: FirstSeenBy): string {
  return v === 'system' ? '系统自动告警' : v === 'customer' ? '客户或下游' : '内部人员碰巧看到'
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
