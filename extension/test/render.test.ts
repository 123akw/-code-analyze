import { describe, expect, it } from 'vitest'
import { esc, hoverMarkdown, mdEsc, renderSidebar } from '../src/render'
import { buildSidebar, whoText, type UiState } from '../src/viewModel'
import { customerFinding, mock, scanOnly, withFinding } from './helpers'

const ui: UiState = { view: 'result', collapsed: {} }
const html = (u: Partial<UiState>, report = mock as typeof mock | null) => renderSidebar(buildSidebar(report, { ...ui, ...u }))

describe('renderSidebar', () => {
  it('null report → empty view; unreadable keeps a rescan button', () => {
    expect(renderSidebar(buildSidebar(null, { view: 'empty', collapsed: {} }))).toContain('开始体检')
    expect(renderSidebar(buildSidebar(null, { view: 'unreadable', collapsed: {} }))).toContain('重新体检')
  })
  it('render escapes model text', () => {
    const evil = withFinding(mock, { title: '<img src=x onerror=alert(1)>', file: 'a"><script>.py' })
    const out = renderSidebar(buildSidebar(evil, { view: 'result', collapsed: {} }))
    expect(out).not.toContain('<img'); expect(out).not.toContain('<script>'); expect(out).toContain('&lt;img')
  })
  it('confirm names the AI and warns where code goes for a custom endpoint', () => {
    const base = { view: 'confirm' as const, deepTarget: 'a.py', estimate: { lines: 100, chunks: 1, cached_chunks: 0, minutes: 1, backend: 'claude-code:default' }, collapsed: {} }
    expect(renderSidebar(buildSidebar(mock, { ...base, aiLabel: 'Claude Code' }))).toContain('用 Claude Code 来查')
    const out = renderSidebar(buildSidebar(mock, { ...base, aiLabel: '自配接口', aiSendsTo: 'api.example.com' }))
    expect(out).toContain('被查的代码会发到 api.example.com')
    expect(out).toContain('它在只读模式下运行，不改任何文件')
  })
  it('every clickable thing is a button with an action, and nothing is inline', () => {
    const out = html({ selected: mock.findings[0].fingerprint }) + html({ tab: 'file' })
    expect(out).not.toMatch(/\son[a-z]+=/i)         // 没有内联事件
    expect(out).not.toContain('style=')             // 没有内联样式（内容安全策略会拦）
    expect(out).not.toContain('<script')
    expect(out).toContain(`data-action="pick" data-arg="${mock.findings[0].fingerprint}"`)
    expect(out).toContain('data-action="askDeep" data-arg="web/server.py"')
    expect(out).toContain('data-action="toggle" data-arg="gap"')
    expect(out).toContain('data-action="scan"')
  })
  it('sections in the order of the mockup, with its words', () => {
    const out = html({})
    const at = ['代码体检单', '总分', '医嘱：', '>问题 8<', '客户会比你先发现', '其他问题', '缺的环节', '体检范围'].map(k => out.indexOf(k))
    expect(at.every(i => i >= 0)).toBe(true); expect([...at].sort((a, b) => a - b)).toEqual(at)
    expect(out).toContain('深查过 18%')
    expect(out).toContain('哪一项还有高危问题没处理，就不会高于 59 分')
    expect(html({ tab: 'file' })).toContain('90 天改 47 次')
    expect(html({ tab: 'file' })).toContain('Claude Code 查过')
  })
  it('collapsed section hides its rows but keeps its header', () => {
    const out = html({ collapsed: { gap: true } })
    expect(out).toContain('缺的环节'); expect(out).not.toContain('外部等待没有上限')
  })
  it('scan-only result explains why there is no total', () => {
    const out = html({ tab: 'find' }, scanOnly())
    expect(out).toContain('还没有总分。实现、防护、告警三项要深查过才有分数')
    expect(out).toContain('还没有问题可看。深查过的文件，查出的问题会列在这里。')
    expect(out).not.toContain('客户会比你先发现'); expect(out).not.toContain('缺的环节')
  })
  it('each state that blocks the user says what happened and offers the next step', () => {
    const np = html({ view: 'nopython' }, null)
    expect(np).toContain('体检用不了：没找到 Python'); expect(np).toContain('data-action="recheck"'); expect(np).toContain('data-action="openSettings"')
    const ne = html({ view: 'noengine', detail: 'No module named code_analyze' }, null)
    expect(ne).toContain('体检用不了：分析引擎起不来'); expect(ne).toContain('No module named code_analyze'); expect(ne).toContain('data-action="recheck"')
    const na = html({ view: 'noai', deepTarget: 'a.py' })
    expect(na).toContain('深查用不了：没有可用的 AI'); expect(na).toContain('这台机器上没找到 Claude Code 和 Codex，也还没配置接口')
    expect(na).toContain('data-action="chooseAI"'); expect(na).toContain('data-action="cancelDeep"')
    const na2 = html({ view: 'noai', deepTarget: 'a.py', detail: 'Codex 的登录失效了，请在终端里重新登录 Codex 后再试。' })
    expect(na2).toContain('深查用不了'); expect(na2).toContain('登录失效了'); expect(na2).not.toContain('这台机器上没找到')
    const br = html({ view: 'broken', deepTarget: 'web/server.py', detail: 'Claude Code 超过 600 秒没有回应' })
    expect(br).toContain('深查中断了'); expect(br).toContain('Claude Code 超过 600 秒没有回应'); expect(br).toContain('web/server.py 这次没有查出结果')
    expect(br).toContain('接着查'); expect(br).toContain('先这样')
    const sc = html({ view: 'scanning' }, null)
    expect(sc).toContain('正在体检'); expect(sc).not.toContain('data-action="scan"')
    const dp = html({ view: 'deep', deepTarget: 'web/server.py' })
    expect(dp).toContain('正在深查 web/server.py'); expect(dp).toContain('data-action="stopDeep"')
  })
  it('esc covers the five characters', () => {
    expect(esc(`<a href="x" title='y'>&</a>`)).toBe('&lt;a href=&quot;x&quot; title=&#39;y&#39;&gt;&amp;&lt;/a&gt;')
  })
})

describe('hoverMarkdown', () => {
  it('hover says how it fails, who finds it first, the fix and the case, in that order', () => {
    const md = hoverMarkdown(customerFinding)
    const at = ['会怎么出事', '谁会先发现', '建议怎么改', '真实病例'].map(k => md.indexOf(k))
    expect(at.every(i => i >= 0)).toBe(true); expect([...at].sort((a, b) => a - b)).toEqual(at)
    expect(md).toContain('客户或下游'); expect(md).toContain('这条不算问题，忽略它')
    expect(md).toContain('严重程度：高'); expect(md).toContain('防护层'); expect(md).toContain('清单 G3：批量没有熔断')
  })
  it('hover escapes markdown and command links', () => {
    const md = hoverMarkdown({ ...customerFinding, title: '[点我](command:workbench.action.terminal.new) <b>x</b>', how: '`rm` *x*' })
    expect(md).not.toContain('](command:workbench'); expect(md).not.toContain('<b>')
    expect((md.match(/\]\(command:/g) ?? []).length).toBe(1)          // 只有我们自己那条「忽略」链接
  })
  it('the ignore link carries exactly this finding', () => {
    const md = hoverMarkdown(customerFinding)
    expect(md).toContain(`](command:codeAnalyze.ignore?${encodeURIComponent(JSON.stringify([customerFinding.fingerprint]))})`)
  })
  it('stale finding says so; a finding with no case has no empty row', () => {
    expect(hoverMarkdown({ ...customerFinding, status: 'stale' })).toContain('已过期：查完以后这个文件改过，重查后才准。')
    expect(hoverMarkdown({ ...customerFinding, case: '' })).not.toContain('真实病例')
  })
  it('model text cannot break out with newlines or tables', () => {
    const md = hoverMarkdown({ ...customerFinding, how: '第一行\n\n# 大标题\n| a | b |' })
    expect(md).not.toMatch(/\n# 大标题/); expect(mdEsc('a|b')).toBe('a\\|b')
  })
  it('whoText', () => {
    expect([whoText('system'), whoText('internal'), whoText('customer')]).toEqual(['系统自动告警', '内部人员碰巧看到', '客户或下游'])
  })
})
