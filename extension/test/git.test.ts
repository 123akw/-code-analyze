// 「分支和提交」这一栏。
import { describe, expect, it } from 'vitest'
import { renderSidebar } from '../src/render'
import type { GitCheck } from '../src/types'
import { buildSidebar } from '../src/viewModel'
import { clone, mock } from './helpers'

const base: GitCheck = { verdict: '清爽', say: '分支清清爽爽。', main: 'main', branches: 6, commits: 100, shallow: false, notes: [] }
const page = (git: GitCheck | null | undefined, collapsed = {}) => {
  const r = clone(mock); r.git = git
  return renderSidebar(buildSidebar(r, { view: 'result', collapsed }))
}
const merged = { id: 'merged', say: '活儿早干完了，人还在工位上坐着。', fact: '至少 40 个分支已经并进主线，还留着。', tip: '内容都在主线里了，可以删。', count: 40, names: ['done/<b>x</b>'] }

describe('分支和提交', () => {
  it('each note is a remark, the number, what to do, and which branches', () => {
    const html = page({ ...base, verdict: '有点乱', say: '', notes: [merged] })
    const at = [merged.say, merged.fact, merged.tip, '看是哪些分支', '还有 39 个没列出'].map(t => html.indexOf(t))
    expect(at.every((x, i) => x > (at[i - 1] ?? 0))).toBe(true)
    expect(html).toContain('不影响总分')
  })
  it('git section escapes names', () => {
    const html = page({ ...base, notes: [{ ...merged, fact: '「<img src=x>」出现了 9 次。' }] })
    expect(html).toContain('done/&lt;b&gt;x&lt;/b&gt;'); expect(html).not.toContain('<img')
  })
  it('a clean repository gets a kind word', () => {
    expect(page(base)).toContain('分支清清爽爽。'); expect(page(base)).toContain('6 个分支')
    expect(page({ ...base, branches: 0 })).toContain('只有一条主线')
  })
  it('no section outside git, or when an older version wrote the result', () => {
    expect(page(null)).not.toContain('分支和提交'); expect(page(undefined)).not.toContain('分支和提交')
  })
  it('says why there is nothing to say', () => {
    expect(page({ ...base, verdict: '没量出来' })).toContain('不影响代码体检')
    expect(page({ ...base, verdict: '先不点评' })).toContain('还小')
    expect(page({ ...base, verdict: '历史不全' })).toContain('浅克隆')
  })
  it('can be folded', () => { expect(page(base, { git: true })).not.toContain('分支清清爽爽。') })
})
