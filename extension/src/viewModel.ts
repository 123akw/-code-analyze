// 把引擎的结果和界面状态变成「侧边栏上要显示什么」。纯函数，不碰 VS Code。
import type { Deduction, Estimate, Finding, FirstSeenBy, GitCheck, Report, Scope, Severity, SkipReason } from './types'

export type View = 'empty' | 'scanning' | 'result' | 'confirm' | 'deep' | 'nopython' | 'noengine' | 'noai' | 'broken' | 'unreadable'

/** 结果分三页：问题、文件、分支。 */
export type Tab = 'find' | 'file' | 'git'

export interface UiState {
  view: View
  tab?: Tab                         // 没选过时，有问题先看问题，没有就看文件
  selected?: string                 // 选中的发现的指纹
  deepTarget?: string
  force?: boolean                   // 这次深查不用上次的结果，全部重查
  stopping?: boolean                // 点了停止，引擎还在收尾
  estimate?: Estimate
  aiLabel?: string
  aiSendsTo?: string                // 用自配接口时，代码会发去的主机名
  progress?: { done: number; total: number; findings: number }
  note?: 'done' | 'clean' | 'stopped' | 'ignored'
  detail?: string                   // 引擎或 AI 自己说的原因，原样给人看
  collapsed: Record<string, boolean>
}

export type Tone = 'ok' | 'fg' | 'warn' | 'err' | 'dim'
export interface Btn { label: string; action: string; arg?: string; primary?: boolean }
/** 化验单上的一行。low：不及格，标一个向下的箭头。 */
export interface SlipRow { label: string; value: string; low: boolean }
export interface Stamp { top: string; value: string; word: string; tone: Tone }
/** 顶上那张化验单。at：哪次体检的，换了一次就重新盖章。 */
export interface Slip { project: string; when: string; cover: string; at: string; rows: SlipRow[]; stamp?: Stamp; missing?: string }
/** 医嘱：现在最该干的一件事。 */
export interface Next { text: string; button?: Btn }
/** next：往下看的那一条。lost：原来那行代码找不到了。 */
export interface FindingRow { fp: string; file: string; spot: string; lost: string; next: string; sev: string; tone: Tone; title: string; where: string; stale: string; on: boolean; how: string; who: string; fix: string; example: string }
export interface HotRow { path: string; lines: string; churn: string | null; health: string; grade: string; tone: Tone; status: string; by: string; button: string; action: string; why: string[] }
export interface GapRow { layer: string; count: number; names: string }
export interface IgnoredItem { fp: string; title: string; where: string; reason: string }
export interface ScopeGroup { reason: SkipReason; text: string; paths: string[]; more: string }
/** 体检扫了哪些、没扫哪些。aside 写在栏目标题上，收起时也看得到。 */
export interface ScopeModel { aside: string; lines: string[]; groups: ScopeGroup[]; tail: string[] }
/** 分支和提交：每条先一句点评，再是数字，再是怎么收拾。 */
export interface GitItem { id: string; say: string; fact: string; tip: string; names: string[]; more: string }
export interface GitModel { verdict: string; tone: Tone; lines: string[]; items: GitItem[]; tail: string }
/** 没有结果可看时占满整个侧边栏的说明。 */
export interface Screen { title?: string; tone?: Tone; lines: string[]; dim?: string; detail?: string; busy?: boolean; buttons: Btn[] }
/** 压在结果上方的一块：深查前确认、深查中、深查用不了、深查中断。 */
export interface Panel { file?: string; border: 'accent' | 'line' | 'warn' | 'err'; title: string; lines: string[]; warn?: string; dim?: string; bar?: number | 'busy'; buttons: Btn[] }

/** 现在跑的是哪一版；update：查到的新版；installed：已经装好、重启后生效的版本。 */
export interface About { version: string; update?: string; installed?: string }

export interface SidebarModel {
  view: View
  canScan: boolean
  about?: About
  screen?: Screen
  panel?: Panel
  docked: boolean                   // panel 固定在最下面；只有深查前的确认框跟着文件走
  note?: { text: string; button: string; action: string }
  hasResults: boolean
  slip?: Slip
  next?: Next
  tab: Tab
  tabs: { key: Tab; label: string }[]
  first: FindingRow[]               // 客户会先发现的；其余的在 findings 里，不重复列
  hot: HotRow[]
  findings: FindingRow[]
  low: FindingRow[]                 // 问题多时，小毛病单独收着
  changed: Record<string, { text: string; button: string }>      // 查完以后改过的、没查完的文件
  findEmpty?: 'unchecked' | 'clean'
  hotNote?: string                  // 为什么没有修改次数
  findNote?: string                 // AI 报了、但引用对不上代码而没采用的条数
  gaps: GapRow[]
  ignored: IgnoredItem[]
  scope: ScopeModel | null
  git: GitModel | null
  open: { gap: boolean; ign: boolean; scope: boolean; low: boolean }
}

const SEV_CN: Record<Severity, string> = { high: '高', medium: '中', low: '低' }
const SEV_TONE: Record<Severity, Tone> = { high: 'err', medium: 'warn', low: 'dim' }
const SEV_ORDER: Record<Severity, number> = { high: 0, medium: 1, low: 2 }
export const LAYER_CN = { impl: '实现', guard: '防护', alert: '告警' } as const
const LAYERS = ['impl', 'guard', 'alert'] as const
const RESULT_VIEWS: View[] = ['result', 'confirm', 'deep', 'noai', 'broken']

export const sevText = (s: Severity): string => SEV_CN[s] ?? '低'
const fmt = (n: number): string => n.toLocaleString('en-US')
const tone = (v: number): Tone => (v >= 80 ? 'ok' : v >= 60 ? 'fg' : v >= 40 ? 'warn' : 'err')

/** 'claude-code:default' → 'Claude Code'。 */
export function backendName(id: string | null | undefined): string {
  const kind = (id ?? '').split(':')[0]
  return kind === 'claude-code' ? 'Claude Code' : kind === 'codex' ? 'Codex' : kind === 'api' ? '自配接口' : kind
}

function screenOf(ui: UiState): Screen | undefined {
  const again: Btn[] = [{ label: '重新检测', action: 'recheck', primary: true }, { label: '打开设置', action: 'openSettings' }]
  switch (ui.view) {
    case 'empty':
      return { lines: ['这个项目还没体检过。'], dim: '体检只读代码和 git 记录，几秒出结果，不联网，也不用大模型。', buttons: [{ label: '开始体检', action: 'scan', primary: true }] }
    case 'scanning':
      return { lines: ['正在体检'], dim: '在算每个文件的大小、复杂度、重复代码和近 90 天的修改次数。', busy: true, buttons: [] }
    case 'nopython':
      return { title: '体检用不了：没找到 Python', tone: 'err', buttons: again,
        lines: ['分析引擎已经随扩展装好，不用另外安装。它要用 Python 3.9 或更新的版本来运行，这台机器上没找到。',
          '装好 Python 后点「重新检测」。Python 装在别的位置的话，在设置里填上它的路径。'] }
    case 'noengine':
      return { title: '体检用不了：分析引擎起不来', tone: 'err', buttons: again, detail: ui.detail,
        lines: ['找到了 Python，但分析引擎没能启动。', '设置里填过引擎路径的话，先确认那个路径还在；没填过就重装一次扩展，再点「重新检测」。'] }
    case 'unreadable':
      return { title: '上次的体检结果读不了', tone: 'err', buttons: [{ label: '重新体检', action: 'scan', primary: true }],
        lines: ['结果文件坏了，或者是别的版本写的。重新体检一次就好，深查过的结果和忽略记录都还在。'] }
    default:
      return undefined
  }
}

const shortCommit = (commit: string | null | undefined): string => (commit ? `（上次查的是提交 ${commit.slice(0, 7)}）` : '')

/** 一条健康分扣分，写成人话。函数名来自被查的代码，显示时要转义（render 里做）。 */
function deductionText(d: Deduction): string {
  const lost = `扣 ${d.points} 分`
  switch (d.metric) {
    case 'lines': return `文件有 ${fmt(d.value)} 行，${lost}`
    case 'func_lines': return `函数 ${d.where} 有 ${fmt(d.value)} 行，${lost}`
    case 'ccn': return `函数 ${d.where} 分支太多（复杂度 ${d.value}），${lost}`
    case 'nesting': return `函数 ${d.where} 嵌套了 ${d.value} 层，${lost}`
    case 'dup': return `${Math.round(d.value * 100)}% 的代码和别处重复，${lost}`
    case 'churn': return `近期改了 ${d.value} 次，${lost}`
    default: return `${d.metric}：${lost}`
  }
}

/** kept：这个文件留下了几条发现；recorded：这个文件有没有留下深查记录（一块都没查成就没有）。 */
interface FileFacts { kept(file: string): number; recorded(file: string): boolean }

function panelOf(ui: UiState, facts: FileFacts): Panel | undefined {
  const file = ui.deepTarget ?? ''
  switch (ui.view) {
    case 'confirm': {
      const lines: string[] = []
      if (ui.estimate) {
        const { lines: all, todo_lines: todo = all } = ui.estimate
        const time = `预计 ${Math.max(1, ui.estimate.minutes)} 分钟（估计值）。`
        lines.push(todo === 0 && all > 0 ? '代码和上次查的一样，直接用上次的结果，不花额度。'
          : todo < all ? `这个文件 ${fmt(all)} 行，只查改过的和没查过的约 ${fmt(todo)} 行，${time}其余用上次的结果，不花额度。` : `要读约 ${fmt(all)} 行，${time}`)
        if (ui.estimate.cached_chunks > 0 && ui.estimate.todo_lines === undefined) lines.push('其中一部分上次查过、代码没变，会直接用上次的结果。')
        if (ui.force) lines.push('会全部重新查一遍，不用上次的结果。')
      }
      if (ui.aiLabel) lines.push(`用 ${ui.aiLabel} 来查。`)
      return { file, border: 'accent', title: `深查 ${file}？`, lines,
        warn: ui.aiSendsTo ? `被查的代码会发到 ${ui.aiSendsTo}。` : undefined,
        dim: '会用掉这个 AI 的一部分额度。它在只读模式下运行，不改任何文件。',
        buttons: [{ label: '开始深查', action: 'confirmDeep', primary: true }, { label: '换一个 AI', action: 'chooseAI' }, { label: '先不查', action: 'cancelDeep' }] }
    }
    case 'deep': {
      const p = ui.progress
      const pct = p && p.total > 0 ? Math.round((p.done / p.total) * 100) : 0
      if (ui.stopping) return { border: 'line', title: `正在停止深查 ${file}`, bar: 'busy', lines: ['已经查完的部分会留着。'], buttons: [] }
      const tail = '可以接着干别的，查完会在这里提示。'
      return { border: 'line', title: `正在深查 ${file}`, bar: p && p.done > 0 ? pct : 'busy',
        lines: [p && p.done > 0 ? `已读约 ${pct}%，目前查出 ${p.findings} 条。${tail}` : `刚开始读。${tail}`],
        buttons: [{ label: '停止深查', action: 'stopDeep' }] }
    }
    case 'noai':
      return { border: 'warn', title: ui.detail ? '深查用不了' : '深查用不了：没有可用的 AI',
        lines: [ui.detail ?? '深查要把代码交给一个 AI 来读。这台机器上没找到 Claude Code 和 Codex，也还没配置接口。体检不受影响，照常可用。'],
        buttons: [{ label: '选择 AI', action: 'chooseAI', primary: true }, { label: '先不查', action: 'cancelDeep' }] }
    case 'broken': {
      const kept = facts.kept(file)
      const why = (ui.detail ?? '深查没有跑完').replace(/[。.\s]+$/, '')
      return { border: 'err', title: '深查中断了',
        lines: [facts.recorded(file) ? `${why}。${kept > 0 ? `已经查到的 ${kept} 条问题留着，` : ''}${file} 标成「没查完」。` : `${why}。${file} 这次没有查出结果。`],
        buttons: [{ label: '接着查', action: 'confirmDeep', primary: true }, { label: '换一个 AI', action: 'chooseAI' }, { label: '先这样', action: 'cancelDeep' }] }
    }
    default:
      return undefined
  }
}

function noteOf(ui: UiState, facts: FileFacts): SidebarModel['note'] {
  const file = ui.deepTarget ?? ''
  const ok = { button: '知道了', action: 'clearNote' }
  switch (ui.note) {
    case 'done': return { text: `查完了：${file} 共查出 ${facts.kept(file)} 条问题。`, button: '去看看', action: 'seeFound' }
    case 'clean': return { text: `查完了：${file} 里没发现清单上的问题。`, ...ok }
    case 'stopped': return { text: facts.recorded(file) ? `已停止。${file} 只查了一部分，标成「没查完」，已查到的问题留着。` : `已停止。${file} 这次还没查出结果，没有留下记录。`, ...ok }
    case 'ignored': return { text: '已忽略 1 条，不再显示，也不再扣分。记录存在项目里，同事拉代码后同样生效。', button: '撤销', action: 'undoIgnore' }
    default: return undefined
  }
}

const LANG_CN: Record<string, string> = {
  python: 'Python', javascript: 'JavaScript', js: 'JavaScript', typescript: 'TypeScript', ts: 'TypeScript', tsx: 'TSX', jsx: 'JSX',
  go: 'Go', java: 'Java', c: 'C', cpp: 'C/C++', csharp: 'C#', ruby: 'Ruby', php: 'PHP', rust: 'Rust', swift: 'Swift', kotlin: 'Kotlin',
  vue: 'Vue', lua: 'Lua', scala: 'Scala', dart: 'Dart', objectivec: 'Objective-C', objc: 'Objective-C',
}
const kindsText = (kinds: { kind: string; count: number }[], max = 6): string =>
  kinds.slice(0, max).map(k => `${k.kind} ${fmt(k.count)} 个`).join('、') + (kinds.length > max ? ' 等' : '')

function skipText(reason: SkipReason, count: number, kinds: { kind: string; count: number }[]): string {
  const n = fmt(count)
  switch (reason) {
    case 'unsupported': return `没扫 ${n} 个代码文件：${kindsText(kinds)}。这些类型还不支持，体检和深查都不看它们。`
    case 'excluded': return `没扫 ${n} 个文件，被排除规则挡掉：${kindsText(kinds)}。规则在 .code-analyze/config.json 的 exclude 里，可以改。`
    case 'large': return `没扫 ${n} 个文件，文件太大（缺省上限 1 MB）。`
    case 'minified': return `没扫 ${n} 个文件，里面有超长的行，多半是压缩或生成出来的。`
    case 'binary': return `没扫 ${n} 个文件，内容是二进制。`
    case 'link': return `没扫 ${n} 个符号链接，不查它们指向的东西。`
    default: return `没扫 ${n} 个文件，读不出来。`
  }
}

/** 体检扫了哪些、没扫哪些。文件名来自被查的项目，显示时要转义（render 里做）。 */
function scopeOf(report: Report): ScopeModel {
  const sc: Scope | undefined = report.scope
  if (!sc) {
    return { aside: '重新体检后显示', groups: [], tail: [],
      lines: ['这份结果是旧版本体检出来的，没记下扫了哪些文件。点上面的「重新体检」，这里会列出扫了哪些、没扫哪些。'] }
  }
  const files = report.files.length
  const byLang = new Map<string, number>()
  for (const f of report.files) byLang.set(f.language, (byLang.get(f.language) ?? 0) + 1)
  const langs = [...byLang].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([name, count]) => ({ kind: LANG_CN[name] ?? name, count }))
  const deep = report.files.filter(f => f.deep).length
  const left = sc.skipped.reduce((a, g) => a + g.count, 0)
  const tail: string[] = []
  if (sc.other > 0) tail.push(`另有 ${fmt(sc.other)} 个文件不是代码（图片、文档、数据、配置等），不在体检范围内。`)
  if (sc.dirs.length) tail.push(`${report.has_git ? '这些目录是套在里面的别的 git 仓库（子模块），要单独打开来体检' : '这里不是 git 仓库，这些目录整个没看'}：${sc.dirs.join('、')}。`)
  return {
    aside: `扫了 ${fmt(files)} 个文件${left ? `，没扫 ${fmt(left)} 个` : ''}`,
    lines: [
      `扫了 ${fmt(files)} 个文件，共 ${fmt(report.totals.lines)} 行${langs.length ? `：${kindsText(langs)}` : ''}。`,
      deep === 0 ? '还没有深查过任何文件。体检只算健康分，不调 AI；「问题」和实现、防护、告警三项，要深查过的文件才有。'
        : deep >= files ? `这 ${fmt(files)} 个文件都深查过。`
        : `其中 ${fmt(deep)} 个深查过。另外 ${fmt(files - deep)} 个只算了健康分，AI 没看过，所以不会列出问题。`,
    ],
    groups: sc.skipped.map(g => ({
      reason: g.reason, text: skipText(g.reason, g.count, g.kinds), paths: g.paths,
      more: g.count > g.paths.length ? `还有 ${fmt(g.count - g.paths.length)} 个没列出` : '',
    })),
    tail,
  }
}

const GIT_TONE: Record<string, Tone> = { 清爽: 'ok', 有点乱: 'warn', 挺乱: 'warn', 拧成麻花: 'err' }

function gitOf(g: GitCheck | null | undefined): GitModel | null {
  if (!g) return null
  const lines = g.verdict === '没量出来' ? ['这次没量出来，不影响代码体检。重新体检可以再试一次。']
    : g.verdict === '先不点评' ? ['还小，先不点评。提交满 20 次，或者分支到 5 个再看。']
    : g.verdict === '历史不全' ? ['这是浅克隆，提交历史不全，分支只看了数量和名字，没发现问题。']
    : g.notes.length ? [] : [g.say, g.branches ? `除了主线有 ${fmt(g.branches)} 个分支，没有要收拾的。` : '只有一条主线。']
  return {
    verdict: g.verdict, tone: GIT_TONE[g.verdict] ?? 'dim', lines,
    items: g.notes.map(n => ({ id: n.id, say: n.say, fact: n.fact, tip: n.tip, names: n.names,
      more: n.names.length && n.count > n.names.length ? `还有 ${fmt(n.count - n.names.length)} 个没列出` : '' })),
    tail: '远程分支按本机上次同步的算。这一栏不影响总分。',
  }
}

export function whoText(v: FirstSeenBy): string {
  return v === 'system' ? '系统自动告警' : v === 'customer' ? '客户或下游' : '内部人员碰巧看到'
}

const PASS = 60
const blankSlip = (): Slip => ({ project: '', when: '', cover: '', at: '', rows: ['健康', '实现', '防护', '告警'].map(label => ({ label, value: '待查', low: false })) })

function whenText(iso: string): string {
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  const two = (n: number) => String(n).padStart(2, '0')
  return `${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}`
}

function slipOf(report: Report): Slip {
  const s = report.scores
  const row = (label: string, v: number | null): SlipRow => ({ label, value: v === null ? '待查' : String(v), low: v !== null && v < PASS })
  const total = s.total
  const risky = s.capped.length > 0          // 还有高危没处理，分再高也不盖绿章
  return {
    project: report.root.split(/[\\/]/).filter(Boolean).at(-1) ?? '', when: whenText(report.generated_at), at: report.generated_at,
    cover: s.coverage > 0 ? `深查过 ${Math.max(1, Math.round(s.coverage * 100))}%` : '还没深查过',
    rows: [row('健康', s.health), ...LAYERS.map(l => row(LAYER_CN[l], s[l]))],
    stamp: total === null ? { top: '健康', value: String(s.health), word: s.health_grade, tone: tone(s.health) }
      : { top: '总分', value: String(total), word: total < PASS ? '不及格' : risky ? '有隐患' : total < 80 ? '及格' : '良好', tone: total < PASS ? 'err' : risky || total < 80 ? 'warn' : 'ok' },
    missing: total === null ? '还没有总分。实现、防护、告警三项要深查过才有分数。'
      : s.coverage < 0.1 ? `只深查过 ${Math.max(1, Math.round(s.coverage * 100))}% 的代码，总分先当参考。` : undefined,
  }
}

/** 标题常常是「毛病，后果」：医嘱里只说前半句，太长就截断。 */
function brief(title: string): string {
  const head = title.split(/[，。；,;]/)[0]
  const text = head.length >= 4 ? head : title
  return text.length > 24 ? `${text.slice(0, 24)}…` : text
}

const baseName = (path: string): string => path.slice(path.lastIndexOf('/') + 1)

/** 现在最该干的一件事：还作数的高危问题 → 代码改过的高危问题要重查 → 最乱又没查过的文件 → 剩下的问题。 */
function nextOf(report: Report, sorted: Finding[], ui: UiState): Next {
  const free = ui.view !== 'deep'            // 正在深查时，不劝人再开一个
  const see = (f: Finding): Btn => ({ label: '带我去看', action: 'pick', arg: f.fingerprint, primary: true })
  const high = sorted.filter(f => f.severity === 'high')
  const live = high.filter(f => f.status === 'active')
  const top = live.find(f => f.first_seen_by === 'customer') ?? live[0]
  if (top) return { text: `先治「${brief(top.title)}」。${top.first_seen_by === 'customer' ? '这毛病一发作，客户比你先知道。' : '这条是高危，别拖。'}`, button: see(top) }
  if (high.length) {
    const file = high[0].file
    return { text: `${baseName(file)} 查完以后改过，上次的高危问题还在不在，得重查才知道。`, button: free ? { label: '重查它', action: 'askDeep', arg: file, primary: true } : undefined }
  }
  const raw = report.hotspots.find(path => !report.files.find(f => f.path === path)?.deep)
  if (raw) return { text: `先给 ${baseName(raw)} 做个深查。没查过的文件里数它最乱、改得最勤。`, button: free ? { label: '深查它', action: 'askDeep', arg: raw, primary: true } : undefined }
  if (sorted.length) return { text: `没有高危了。剩下的小毛病，从「${brief(sorted[0].title)}」开始收拾。`, button: see(sorted[0]) }
  return { text: '没什么大毛病，保持住。改完一批代码再来体检。' }
}

export function sortFindings(findings: Finding[]): Finding[] {
  return [...findings].sort((a, b) => SEV_ORDER[a.severity] - SEV_ORDER[b.severity] || a.file.localeCompare(b.file) || a.line - b.line)
}

const LONG_LIST = 10

/** 同一个文件的排在一起；文件之间按最要紧的那条排。 */
function byFile(findings: Finding[]): Finding[] {
  const groups = new Map<string, Finding[]>()
  for (const f of findings) groups.set(f.file, [...(groups.get(f.file) ?? []), f])
  return [...groups.values()].flat()
}

export function buildSidebar(report: Report | null, ui: UiState, about?: About): SidebarModel {
  const hasResults = report !== null && RESULT_VIEWS.includes(ui.view)
  // 「已忽略」「体检范围」和小毛病平时收着，点了才展开
  const open = { gap: !ui.collapsed.gap, ign: ui.collapsed.ign === false, scope: ui.collapsed.scope === false, low: ui.collapsed.low === false }
  const facts: FileFacts = {
    kept: file => (report ? report.findings.filter(f => f.file === file).length : 0),
    recorded: file => !!report?.files.find(f => f.path === file)?.deep,
  }
  const base: SidebarModel = {
    view: ui.view, canScan: hasResults, hasResults, open, about,
    screen: report === null && ui.view === 'result' ? screenOf({ ...ui, view: 'empty' }) : screenOf(ui),
    panel: panelOf(ui, facts), docked: ui.view !== 'confirm',
    slip: ui.view === 'empty' || ui.view === 'scanning' ? blankSlip() : undefined,
    tab: 'file', tabs: [], first: [], hot: [], findings: [], low: [], changed: {}, gaps: [], ignored: [], scope: null, git: null,
  }
  if (!hasResults || report === null) return base

  const byPath = new Map(report.files.map(f => [f.path, f]))
  const LOST = '原来那行代码找不到了，重查后才准'
  const row = (f: Finding): FindingRow => ({
    file: f.file, spot: `第 ${f.line} 行${f.function && !['<module>', '(anonymous)'].includes(f.function) ? `，${f.function}` : ''}`, lost: f.status === 'recheck' ? LOST : '', next: '',
    fp: f.fingerprint, sev: sevText(f.severity), tone: SEV_TONE[f.severity] ?? 'dim', title: f.title, where: `${f.file}:${f.line}`,
    stale: f.status === 'stale' ? `已过期，代码改过了${shortCommit(byPath.get(f.file)?.deep?.commit)}`
      : f.status === 'recheck' ? LOST
      : byPath.get(f.file)?.deep?.status === 'partial' ? '这个文件没查完' : '',
    on: ui.selected === f.fingerprint, how: f.how, who: whoText(f.first_seen_by), fix: f.fix, example: f.case.trim(),
  })
  const sorted = sortFindings(report.findings)
  const customer = (f: Finding) => f.first_seen_by === 'customer'
  // 问题多时小毛病收起来；全是小毛病就没必要收
  const isLow = (f: Finding) => sorted.length > LONG_LIST && f.severity === 'low' && sorted[0].severity !== 'low'
  const part = (keep: (f: Finding) => boolean) => byFile(sorted.filter(keep)).map(row)
  const first = part(f => !isLow(f) && customer(f)), rest = part(f => !isLow(f) && !customer(f)), low = part(isLow)
  ;[...first, ...rest, ...low].forEach((r, i, all) => { r.next = all[i + 1]?.fp ?? '' })
  const changed: SidebarModel['changed'] = {}
  for (const f of report.files) {
    if (f.deep?.status === 'stale') changed[f.path] = { text: '改过了，要重查', button: '重查' }
    else if (f.deep?.status === 'partial') changed[f.path] = { text: '没查完', button: '接着查' }
  }

  const hot: HotRow[] = report.hotspots.flatMap(path => {
    const f = byPath.get(path)
    if (!f) return []
    const d = f.deep
    const status = !d ? '' : d.status === 'partial' ? '没查完' : d.status === 'stale' ? '已过期' : '已查'
    return [{ path, lines: fmt(f.lines), churn: f.churn === null ? null : String(f.churn), health: String(f.health), grade: f.grade, tone: tone(f.health),
      status, by: d ? backendName(d.backend) : '', button: !d ? '深查' : d.status === 'partial' ? '接着查' : '重查',
      // 代码没变还要再查，要的是「真的再查一遍」；改过的只补查改过的部分，不重花额度
      action: d && d.status === 'checked' ? 'askRecheck' : 'askDeep', why: (f.deductions ?? []).map(deductionText) }]
  })

  const gaps: GapRow[] = LAYERS.map(layer => {
    const items = report.gaps.filter(g => g.layer === layer && g.count > 0)
    return { layer: LAYER_CN[layer], count: items.reduce((a, g) => a + g.count, 0), names: items.map(g => (g.count > 1 ? `${g.name} ×${g.count}` : g.name)).join('、') }
  }).filter(g => g.count > 0)

  const git = gitOf(report.git)
  const tabs: SidebarModel['tabs'] = [{ key: 'find', label: `问题 ${sorted.length}` }, { key: 'file', label: `文件 ${hot.length}` }]
  if (git) tabs.push({ key: 'git', label: `分支 ${git.verdict}` })

  return {
    ...base,
    note: noteOf(ui, facts),
    slip: slipOf(report),
    next: nextOf(report, sorted, ui),
    tab: tabs.some(t => t.key === ui.tab) ? ui.tab! : sorted.length && ui.view !== 'confirm' ? 'find' : 'file',
    tabs,
    first,
    hot,
    findings: rest,
    low,
    changed,
    findEmpty: sorted.length ? undefined : report.files.some(f => f.deep) ? 'clean' : 'unchecked',
    hotNote: !report.has_git ? '这个目录不是 git 仓库，看不到哪些文件常改，这里只按代码有多乱来排。'
      : report.shallow ? '这是浅克隆，提交历史不全，没有算修改次数，这里只按代码有多乱来排。' : undefined,
    findNote: report.dropped > 0 ? `AI 另外报了 ${report.dropped} 条，引用的代码在文件里对不上，没有采用。` : undefined,
    gaps,
    scope: scopeOf(report),
    git,
    ignored: (report.ignored ?? []).map(i => ({ fp: i.fingerprint, title: i.title, where: `${i.file}:${i.line}`, reason: i.reason })),
  }
}
