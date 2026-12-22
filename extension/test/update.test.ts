// 自己查新版、点一下就更新。不碰 VS Code，也不真的联网：网络和安装都从外面给。
import { createHash } from 'node:crypto'
import { describe, expect, it } from 'vitest'
import { Controller } from '../src/controller'
import { NetDown, allowedUrl, retrying } from '../src/net'
import { renderSidebar } from '../src/render'
import { DAY, HOUR, RELEASE_PAGE, Updater, isNewer, readLatest, type UpdateDeps } from '../src/update'
import { buildSidebar } from '../src/viewModel'
import { FakeEngine, FakeHost } from './fakes'
import { clone, mock } from './helpers'

const VSIX = new Uint8Array([0x50, 0x4b, 3, 4, 1, 2, 3, 4, 5, 6])
const sha = (b: Uint8Array) => createHash('sha256').update(b).digest('hex')
const URL = (v: string) => `https://github.com/123akw/-code-analyze/releases/download/v${v}/code-analyze.vsix`
const TAG = (v: string) => `https://github.com/123akw/-code-analyze/releases/tag/v${v}`

class Fake implements UpdateDeps {
  current = '0.1.2'
  on = true
  time = 1_000_000_000_000
  state: Record<string, unknown> = {}
  /** 版本页会跳到哪：最新版的标签页。 */
  location = TAG('0.1.3')
  /** 随安装包发布的校验文件里写的值；undefined 就是没有这个文件。 */
  sum: string | undefined = sha(VSIX)
  sums: string[] = []
  bytes: Uint8Array = VSIX
  netDown = false
  installFails = ''
  fetched: string[] = []
  downloaded: string[] = []
  installed: string[] = []
  restarts = 0
  pages = 0
  asked: string[][] = []
  answers: (string | undefined)[] = []
  changes = 0
  enabled = () => this.on
  now = () => this.time
  get = (key: string) => this.state[key]
  set = async (key: string, value: unknown) => { if (value === undefined) delete this.state[key]; else this.state[key] = value }
  latestLocation = async () => { this.fetched.push(RELEASE_PAGE); if (this.netDown) throw new Error('连不上 github.com'); return this.location }
  fetchText = async (url: string) => { this.sums.push(url); return this.sum === undefined ? undefined : `${this.sum}  code-analyze.vsix\n` }
  download = async (url: string) => { this.downloaded.push(url); if (this.netDown) throw new Error('连不上 github.com'); return this.bytes }
  save = async (_bytes: Uint8Array, name: string) => `/store/${name}`
  install = async (file: string) => { if (this.installFails) throw new Error(this.installFails); this.installed.push(file) }
  restart = async () => { this.restarts++ }
  ask = async (msg: string, ...buttons: string[]) => { this.asked.push([msg, ...buttons]); return this.answers.shift() }
  openPage = () => { this.pages++ }
  changed = () => { this.changes++ }
}

describe('版本号比较', () => {
  it('compares by number, not by text', () => {
    expect(isNewer('0.1.10', '0.1.9')).toBe(true)
    expect(isNewer('v0.2.0', '0.1.9')).toBe(true)
    expect(isNewer('0.1.2', '0.1.2')).toBe(false)
    expect(isNewer('0.1.1', '0.1.2')).toBe(false)
  })
  it('anything that is not x.y.z is never newer', () => {
    for (const bad of ['', 'latest', '0.2', '0.2.0-beta', '1.2.3.4', 'v1.2.x']) expect(isNewer(bad, '0.1.2')).toBe(false)
  })
})

describe('从版本页的跳转地址读出最新版', () => {
  it('takes the version, and builds the download and checksum links itself', () => {
    expect(readLatest(TAG('0.1.3'))).toEqual({ version: '0.1.3', url: URL('0.1.3'), sumUrl: `${URL('0.1.3')}.sha256` })
  })
  it('refuses anything that is not this repository\'s own version page', () => {
    expect(readLatest('https://github.com/someone/else/releases/tag/v9.9.9')).toBeNull()
    expect(readLatest('http://github.com/123akw/-code-analyze/releases/tag/v0.1.3')).toBeNull()
    expect(readLatest('https://evil.example.com/123akw/-code-analyze/releases/tag/v0.1.3')).toBeNull()
    expect(readLatest(`${TAG('0.1.3')}/../../x`)).toBeNull()
    expect(readLatest(`${TAG('0.1.3')}?x=1`)).toBeNull()
  })
  it('refuses when there is no release, or the tag is not a version', () => {
    expect(readLatest('https://github.com/123akw/-code-analyze/releases')).toBeNull()
    expect(readLatest('https://github.com/123akw/-code-analyze/releases/tag/nightly')).toBeNull()
    expect(readLatest('')).toBeNull()
  })
})

describe('只去 GitHub 拿东西', () => {
  it('https to GitHub and its file servers only', () => {
    expect(allowedUrl('https://github.com/123akw/-code-analyze/releases/latest')).toBe(true)
    expect(allowedUrl('https://api.github.com/repos/123akw/-code-analyze/releases/latest')).toBe(false)
    expect(allowedUrl(URL('0.1.3'))).toBe(true)
    expect(allowedUrl('https://release-assets.githubusercontent.com/github-production-release-asset/1/x')).toBe(true)
    expect(allowedUrl('https://objects.githubusercontent.com/x')).toBe(true)
    expect(allowedUrl('http://github.com/x')).toBe(false)
    expect(allowedUrl('https://github.com.evil.example/x')).toBe(false)
    expect(allowedUrl('https://evilgithubusercontent.com/x')).toBe(false)
    expect(allowedUrl('file:///etc/passwd')).toBe(false)
    expect(allowedUrl('not a url')).toBe(false)
  })
})

describe('连不上就再试几次', () => {
  it('tries again when the connection fails, and gives the answer once it works', async () => {
    let calls = 0
    const got = await retrying(async () => { if (++calls < 3) throw new NetDown('连不上 github.com'); return 'ok' }, 3, 0)
    expect(got).toBe('ok'); expect(calls).toBe(3)
  })
  it('gives up after the last try, with the last reason', async () => {
    let calls = 0
    await expect(retrying(async () => { calls++; throw new NetDown('连 github.com 超时') }, 3, 0)).rejects.toThrow('连 github.com 超时')
    expect(calls).toBe(3)
  })
  it('does not repeat when the server answered, even if the answer is a refusal', async () => {
    let calls = 0
    await expect(retrying(async () => { calls++; throw new Error('github.com 回了 403') }, 3, 0)).rejects.toThrow('403')
    expect(calls).toBe(1)
  })
})

describe('自动查新版', () => {
  it('finds a newer version and asks first; nothing is installed without a click', async () => {
    const d = new Fake(); const u = new Updater(d)
    await u.check()
    expect(d.asked).toEqual([['代码体检有新版 0.1.3（现在是 0.1.2）。', '更新', '这一版不再提醒']])
    expect(d.downloaded).toEqual([]); expect(d.installed).toEqual([])
    expect(u.available).toBe('0.1.3')
    expect(d.changes).toBeGreaterThan(0)
  })

  it('click 更新: downloads, installs, then one more click makes it take effect', async () => {
    const d = new Fake(); d.answers = ['更新', '重新加载窗口']; const u = new Updater(d)
    await u.check()
    expect(d.downloaded).toEqual([URL('0.1.3')])
    expect(d.sums).toEqual([`${URL('0.1.3')}.sha256`])
    expect(d.installed).toEqual(['/store/code-analyze-0.1.3.vsix'])
    expect(d.asked[1]).toEqual(['代码体检已更新到 0.1.3，重新加载窗口后生效。', '重新加载窗口'])
    expect(d.restarts).toBe(1)
    expect(u.available).toBeUndefined()
  })

  it('installed but not restarted yet: says so and stops offering', async () => {
    const d = new Fake(); d.answers = ['更新', undefined]; const u = new Updater(d)
    await u.check()
    expect(d.restarts).toBe(0)
    expect(u.installed).toBe('0.1.3')
    d.time += 2 * DAY
    await u.check()
    expect(d.asked).toHaveLength(2)                    // 没有再问第二轮
  })

  it('installed, yet this window started with the old one: the install did not take, so offer it again', async () => {
    const d = new Fake(); d.state = { installed: '0.1.3' }              // 上次说装好了，可重新打开跑的还是 0.1.2
    const u = new Updater(d)
    expect(u.installed).toBeUndefined()
    await u.check()
    expect(u.available).toBe('0.1.3'); expect(u.installed).toBeUndefined()
  })

  it('installed from another window while this one is open: this one offers the reload too', async () => {
    const d = new Fake(); d.location = TAG('0.1.2'); const u = new Updater(d)
    await u.check()
    d.state.installed = '0.1.3'
    await u.check()
    expect(u.installed).toBe('0.1.3')
  })

  it('already the latest: says nothing', async () => {
    const d = new Fake(); d.location = TAG('0.1.2'); const u = new Updater(d)
    await u.check()
    expect(d.asked).toEqual([]); expect(u.available).toBeUndefined()
  })

  it('at most once an hour', async () => {
    const d = new Fake(); d.location = TAG('0.1.2'); const u = new Updater(d)
    await u.check(); await u.check()
    expect(d.fetched).toHaveLength(1)
    d.time += HOUR + 1
    await u.check()
    expect(d.fetched).toHaveLength(2)
  })

  it('a release that came out after this morning\'s check is found the same day', async () => {
    const d = new Fake(); d.location = TAG('0.1.2'); const u = new Updater(d)
    await u.check()
    expect(d.asked).toEqual([])
    d.location = TAG('0.1.3'); d.time += 3 * HOUR      // 早上查过以后才发的新版
    await new Updater(d).check()                       // 下午重开了窗口
    expect(d.asked).toEqual([['代码体检有新版 0.1.3（现在是 0.1.2）。', '更新', '这一版不再提醒']])
  })

  it('within the hour it still remembers there is a newer one, without asking the network or the person again', async () => {
    const d = new Fake(); const first = new Updater(d)
    await first.check()
    const second = new Updater(d)                      // 换了个窗口，或者重启了
    await second.check()
    expect(d.fetched).toHaveLength(1); expect(d.asked).toHaveLength(1)
    expect(second.available).toBe('0.1.3')
  })

  it('a version it already told you about is not announced again until the next day', async () => {
    const d = new Fake(); const u = new Updater(d)
    await u.check()                                    // 弹了一次，没点就关掉了
    d.time += 2 * HOUR
    await u.check()
    expect(d.fetched).toHaveLength(2); expect(d.asked).toHaveLength(1)
    expect(u.available).toBe('0.1.3')                  // 侧边栏上的按钮一直在
    d.time += DAY
    await u.check()
    expect(d.asked).toHaveLength(2)
  })

  it('这一版不再提醒: stays quiet for that version, speaks up for the next', async () => {
    const d = new Fake(); d.answers = ['这一版不再提醒']; const u = new Updater(d)
    await u.check()
    d.time += 2 * DAY
    await u.check()
    expect(d.asked).toHaveLength(1)
    expect(u.available).toBe('0.1.3')                  // 侧边栏上还能点
    d.location = TAG('0.1.4'); d.time += 2 * DAY
    await u.check()
    expect(d.asked).toHaveLength(2)
    expect(d.asked[1][0]).toBe('代码体检有新版 0.1.4（现在是 0.1.2）。')
  })

  it('switched off: does not touch the network', async () => {
    const d = new Fake(); d.on = false; const u = new Updater(d)
    await u.check()
    expect(d.fetched).toEqual([]); expect(d.asked).toEqual([])
  })

  it('no network: silent, and tries again next time instead of waiting a day', async () => {
    const d = new Fake(); d.netDown = true; const u = new Updater(d)
    await u.check()
    expect(d.asked).toEqual([])
    d.netDown = false
    await u.check()
    expect(d.fetched).toHaveLength(2); expect(d.asked).toHaveLength(1)
  })

  it('an answer we cannot read is treated like no network', async () => {
    const d = new Fake(); d.location = 'https://github.com/123akw/-code-analyze/releases'; const u = new Updater(d)
    await u.check()
    expect(d.asked).toEqual([]); expect(u.available).toBeUndefined()
  })

  it('never goes back to an older version', async () => {
    const d = new Fake(); d.location = TAG('0.1.1'); const u = new Updater(d)
    await u.check(true)
    expect(d.installed).toEqual([])
    expect(d.asked).toEqual([['代码体检已经是最新版（0.1.2）。']])
  })
})

describe('手动检查更新', () => {
  it('ignores the once-a-day limit, the off switch and 不再提醒', async () => {
    const d = new Fake(); d.on = false; d.answers = ['这一版不再提醒', undefined]; const u = new Updater(d)
    await u.check(true); await u.check(true)
    expect(d.fetched).toHaveLength(2); expect(d.asked).toHaveLength(2)
  })

  it('no network: says why and offers the download page', async () => {
    const d = new Fake(); d.netDown = true; d.answers = ['打开下载页']; const u = new Updater(d)
    await u.check(true)
    expect(d.asked).toEqual([['没查到有没有新版：连不上 github.com。', '打开下载页']])
    expect(d.pages).toBe(1)
  })
})

describe('下载下来的东西不对就不装', () => {
  const run = async (patch: (d: Fake) => void) => {
    const d = new Fake(); d.answers = ['更新', '打开下载页']; patch(d)
    const u = new Updater(d); await u.check()
    return { d, u }
  }

  it('checksum does not match', async () => {
    const { d, u } = await run(f => { f.bytes = new Uint8Array([0x50, 0x4b, 3, 4, 9, 9, 9, 9, 9, 9]) })
    expect(d.installed).toEqual([])
    expect(d.asked[1]).toEqual(['自动更新没成功：下载的安装包和发布的不一致。可以手动下载安装。', '打开下载页'])
    expect(d.pages).toBe(1)
    expect(u.available).toBe('0.1.3')                  // 还能再试
  })

  it('cut short on the way: the checksum catches it', async () => {
    const { d } = await run(f => { f.bytes = new Uint8Array([0x50, 0x4b, 3, 4]) })
    expect(d.installed).toEqual([])
    expect(d.asked[1][0]).toBe('自动更新没成功：下载的安装包和发布的不一致。可以手动下载安装。')
  })

  it('the release has no checksum file: does not install blind', async () => {
    const { d } = await run(f => { f.sum = undefined })
    expect(d.installed).toEqual([])
    expect(d.asked[1][0]).toBe('自动更新没成功：这一版没有附校验文件。可以手动下载安装。')
  })

  it('a checksum file that is not a checksum', async () => {
    const { d } = await run(f => { f.sum = '<html>404</html>' })
    expect(d.installed).toEqual([])
    expect(d.asked[1][0]).toBe('自动更新没成功：这一版没有附校验文件。可以手动下载安装。')
  })

  it('not a package at all', async () => {
    const html = new TextEncoder().encode('<html>503</html>')
    const { d } = await run(f => { f.bytes = html; f.sum = sha(html) })
    expect(d.installed).toEqual([])
    expect(d.asked[1][0]).toBe('自动更新没成功：下载到的不是安装包。可以手动下载安装。')
  })

  it('download fails', async () => {
    const d = new Fake(); d.answers = ['更新', undefined]; const u = new Updater(d)
    d.download = async () => { throw new Error('下载超时') }
    await u.check()
    expect(d.asked[1][0]).toBe('自动更新没成功：下载超时。可以手动下载安装。')
    expect(d.pages).toBe(0)
  })

  it('VS Code refuses to install it', async () => {
    const { d } = await run(f => { f.installFails = 'Unable to install extension' })
    expect(d.asked[1][0]).toBe('自动更新没成功：Unable to install extension。可以手动下载安装。')
    expect(d.restarts).toBe(0)
  })

  it('the release changed between asking and clicking: installs what is there now, never something older', async () => {
    const d = new Fake(); d.answers = ['更新', undefined]; const u = new Updater(d)
    let calls = 0
    d.latestLocation = async () => (++calls === 1 ? TAG('0.1.3') : TAG('0.1.2'))
    await u.check()
    expect(d.installed).toEqual([])
    expect(d.asked[1]).toEqual(['代码体检已经是最新版（0.1.2）。'])
  })

  it('a failed try does not block the next click while its message is still on screen', async () => {
    const d = new Fake(); const u = new Updater(d)
    await u.check()
    d.netDown = true
    let dismiss = () => {}
    d.ask = async (msg: string, ...buttons: string[]) => {
      d.asked.push([msg, ...buttons])
      return msg.includes('没成功') ? new Promise<undefined>(done => { dismiss = () => done(undefined) }) : undefined
    }
    const first = u.apply()
    while (!d.asked.some(a => a[0].includes('没成功'))) await new Promise(r => setTimeout(r, 1))
    d.netDown = false
    await u.apply()                                    // 失败提示还挂着，再点一次
    expect(d.installed).toEqual(['/store/code-analyze-0.1.3.vsix'])
    dismiss(); await first
  })

  it('two clicks do not install twice', async () => {
    const d = new Fake(); const u = new Updater(d)
    await u.check()
    d.answers = [undefined, undefined]
    await Promise.all([u.apply(), u.apply()])
    expect(d.installed).toHaveLength(1)
  })
})

describe('侧边栏上看得到版本号', () => {
  const ui = { view: 'result' as const, collapsed: {} }
  it('shows the running version at the top', () => {
    const page = renderSidebar(buildSidebar(clone(mock), ui, { version: '0.1.2' }))
    expect(page).toContain('版本 0.1.2')
    expect(page).not.toContain('data-action="update"')
  })
  it('nothing pending: a button to check right now, without going through the command palette', () => {
    const page = renderSidebar(buildSidebar(clone(mock), ui, { version: '0.1.2' }))
    expect(page).toContain('<button class="quiet" data-action="checkUpdate">检查更新</button>')
    for (const about of [{ version: '0.1.2', update: '0.1.3' }, { version: '0.1.2', installed: '0.1.3' }])
      expect(renderSidebar(buildSidebar(clone(mock), ui, about))).not.toContain('data-action="checkUpdate"')
  })
  it('the check button reaches the host', async () => {
    const host = new FakeHost(); host.aboutNow = { version: '0.1.2' }
    const c = new Controller(new FakeEngine({ report: clone(mock) }), host); await c.init()
    await c.handle('checkUpdate')
    expect(host.calls).toEqual([['checkUpdate']])
  })
  it('shows it before the first scan too', () => {
    expect(renderSidebar(buildSidebar(null, { view: 'empty', collapsed: {} }, { version: '0.1.2' }))).toContain('版本 0.1.2')
  })
  it('a newer version: a button that says which', () => {
    const page = renderSidebar(buildSidebar(clone(mock), ui, { version: '0.1.2', update: '0.1.3' }))
    expect(page).toContain('<button class="sub" data-action="update">更新到 0.1.3</button>')
  })
  it('installed, waiting for restart: a button to make it take effect', () => {
    const page = renderSidebar(buildSidebar(clone(mock), ui, { version: '0.1.2', installed: '0.1.3' }))
    expect(page).toContain('<button class="sub" data-action="restart">重新加载，换成 0.1.3</button>')
    expect(page).not.toContain('data-action="update"')
  })
  it('the buttons reach the host, and refresh redraws', async () => {
    const host = new FakeHost(); host.aboutNow = { version: '0.1.2', update: '0.1.3' }
    const c = new Controller(new FakeEngine({ report: clone(mock) }), host); await c.init()
    expect(host.htmls.at(-1)).toContain('更新到 0.1.3')
    await c.handle('update'); await c.handle('restart')
    expect(host.calls).toEqual([['update'], ['restart']])
    host.aboutNow = { version: '0.1.2' }
    await c.handle('refresh')
    expect(host.htmls.at(-1)).not.toContain('更新到 0.1.3')
  })
  it('the download page is the repository\'s own', () => {
    expect(RELEASE_PAGE).toBe('https://github.com/123akw/-code-analyze/releases/latest')
  })
})
