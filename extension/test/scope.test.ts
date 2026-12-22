// 侧边栏要说清楚：体检扫了哪些，哪些没扫，为什么没扫。
import { describe, expect, it } from 'vitest'
import { Controller } from '../src/controller'
import { renderSidebar } from '../src/render'
import type { Report, Scope } from '../src/types'
import { buildSidebar, type UiState } from '../src/viewModel'
import { FakeEngine, FakeHost } from './fakes'
import { clone, mock, scanOnly } from './helpers'

const ui = (patch: Partial<UiState> = {}): UiState => ({ view: 'result', collapsed: {}, ...patch })
const html = (report: Report, patch: Partial<UiState> = {}) => renderSidebar(buildSidebar(report, ui(patch)))

/** 两个 Python、一个 JS；脚本和网页没扫。 */
function small(scope: Partial<Scope> = {}): Report {
  const r = scanOnly()
  r.files = r.files.slice(0, 3)
  r.files[0].language = 'python'; r.files[1].language = 'python'; r.files[2].language = 'javascript'
  r.files[0].lines = 1000; r.files[1].lines = 200; r.files[2].lines = 34
  r.totals = { files: 3, lines: 1234 }
  r.hotspots = []
  r.scope = { seen: 3, scanned: 3, other: 0, skipped: [], dirs: [], ...scope }
  return r
}

const unsupported = {
  reason: 'unsupported' as const, count: 24,
  kinds: [{ kind: '.sh', count: 15 }, { kind: '.html', count: 9 }],
  paths: ['deploy/run.sh', 'site/<b>.html'],
}

describe('体检范围：一眼看到扫了几个、没扫几个', () => {
  it('folded at first, with the counts on the heading', () => {
    const page = html(small({ seen: 27, skipped: [unsupported] }))
    expect(page).toContain('data-arg="scope" aria-expanded="false"')
    expect(page).toContain('体检范围')
    expect(page).toContain('扫了 3 个文件，没扫 24 个')
    expect(page).not.toContain('deploy/run.sh')
  })

  it('nothing left out: the heading only says how many were scanned', () => {
    const m = buildSidebar(small(), ui())
    expect(m.scope?.aside).toBe('扫了 3 个文件')
    expect(m.scope?.groups).toEqual([])
  })

  it('is always at hand below the tabs, whichever one is open', () => {
    for (const tab of ['find', 'file'] as const) {
      const page = html(small({ skipped: [unsupported] }), { tab })
      expect(page.indexOf('data-arg="scope"')).toBeGreaterThan(page.indexOf('class="tabs"')); expect(page).toContain('没扫 24 个')
    }
  })

  it('opens and closes like the other sections', async () => {
    const host = new FakeHost()
    const c = new Controller(new FakeEngine({ report: small({ skipped: [unsupported] }) }), host); await c.init()
    await c.handle('toggle', 'scope')
    expect(host.htmls.at(-1)).toContain('data-arg="scope" aria-expanded="true"')
    await c.handle('toggle', 'scope')
    expect(host.htmls.at(-1)).toContain('data-arg="scope" aria-expanded="false"')
  })
})

describe('体检范围：展开后说清楚', () => {
  const opened = { collapsed: { scope: false } }

  it('what was scanned: files, lines, languages', () => {
    const m = buildSidebar(small(), ui(opened))
    expect(m.scope?.lines[0]).toBe('扫了 3 个文件，共 1,234 行：Python 2 个、JavaScript 1 个。')
  })

  it('scanning is not deep checking: says how many the AI never read', () => {
    expect(buildSidebar(small(), ui(opened)).scope?.lines[1])
      .toBe('还没有深查过任何文件。体检只算健康分，不调 AI；「问题」和实现、防护、告警三项，要深查过的文件才有。')
    const r = small()
    r.files[0].deep = clone(mock).files.find(f => f.deep)!.deep
    expect(buildSidebar(r, ui(opened)).scope?.lines[1])
      .toBe('其中 1 个深查过。另外 2 个只算了健康分，AI 没看过，所以不会列出问题。')
    r.files.forEach(f => { f.deep = r.files[0].deep })
    expect(buildSidebar(r, ui(opened)).scope?.lines[1]).toBe('这 3 个文件都深查过。')
  })

  it('unsupported kinds: count, kinds, and which files', () => {
    const m = buildSidebar(small({ seen: 27, skipped: [unsupported] }), ui(opened))
    expect(m.scope?.groups).toEqual([{
      reason: 'unsupported', text: '没扫 24 个代码文件：.sh 15 个、.html 9 个。这些类型还不支持，体检和深查都不看它们。',
      paths: ['deploy/run.sh', 'site/<b>.html'], more: '还有 22 个没列出',
    }])
  })

  it('file names from the project are shown as text, not markup', () => {
    const page = html(small({ skipped: [unsupported] }), opened)
    expect(page).toContain('site/&lt;b&gt;.html')
    expect(page).not.toContain('site/<b>.html')
  })

  it('every other reason has its own plain sentence', () => {
    const one = (reason: Scope['skipped'][number]['reason'], kind = '.js') =>
      buildSidebar(small({ skipped: [{ reason, count: 2, kinds: [{ kind, count: 2 }], paths: ['a.js', 'b.js'] }] }), ui(opened)).scope!.groups[0]
    expect(one('excluded', '**/*.min.js').text).toBe('没扫 2 个文件，被排除规则挡掉：**/*.min.js 2 个。规则在 .code-analyze/config.json 的 exclude 里，可以改。')
    expect(one('large').text).toBe('没扫 2 个文件，文件太大（缺省上限 1 MB）。')
    expect(one('minified').text).toBe('没扫 2 个文件，里面有超长的行，多半是压缩或生成出来的。')
    expect(one('binary').text).toBe('没扫 2 个文件，内容是二进制。')
    expect(one('link').text).toBe('没扫 2 个符号链接，不查它们指向的东西。')
    expect(one('unreadable').text).toBe('没扫 2 个文件，读不出来。')
    expect(one('large').more).toBe('')
  })

  it('non-code files and folders left out wholesale are mentioned last', () => {
    const m = buildSidebar({ ...small({ seen: 31, other: 28, dirs: ['node_modules', 'sub/venv'] }), has_git: false }, ui(opened))
    expect(m.scope?.tail).toEqual([
      '另有 28 个文件不是代码（图片、文档、数据、配置等），不在体检范围内。',
      '这里不是 git 仓库，这些目录整个没看：node_modules、sub/venv。',
    ])
    expect(m.scope?.aside).toBe('扫了 3 个文件')
  })

  it('the heading counts every reason, not only unsupported kinds', () => {
    const m = buildSidebar(small({ skipped: [unsupported, { reason: 'excluded', count: 4, kinds: [{ kind: '**/*.min.js', count: 4 }], paths: [] }] }), ui())
    expect(m.scope?.aside).toBe('扫了 3 个文件，没扫 28 个')
  })

  it('a result written by an older version says to scan again', () => {
    const r = small(); delete r.scope
    const m = buildSidebar(r, ui(opened))
    expect(m.scope?.aside).toBe('重新体检后显示')
    expect(m.scope?.lines).toEqual(['这份结果是旧版本体检出来的，没记下扫了哪些文件。点上面的「重新体检」，这里会列出扫了哪些、没扫哪些。'])
  })
})
