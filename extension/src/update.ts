// 自己查有没有新版，问过人以后下载、安装。不碰 VS Code：联网、存文件、安装、弹提示都从外面给。
import { createHash } from 'node:crypto'

const REPO = '123akw/-code-analyze'
/** 版本页。打开它会跳到最新版的标签页，跳转地址里就有版本号。不走 GitHub 的接口：那个对不登录的请求限流。 */
export const RELEASE_PAGE = `https://github.com/${REPO}/releases/latest`
const TAG_PAGE = `https://github.com/${REPO}/releases/tag/`
const DOWNLOAD = `https://github.com/${REPO}/releases/download/`
const ASSET = 'code-analyze.vsix'
const MAX_BYTES = 50_000_000
export const HOUR = 60 * 60 * 1000
export const DAY = 24 * HOUR

const BTN_UPDATE = '更新'
const BTN_SKIP = '这一版不再提醒'
const BTN_RESTART = '重新加载窗口'
const BTN_PAGE = '打开下载页'

function parse(v: string): [number, number, number] | null {
  const m = /^v?(\d+)\.(\d+)\.(\d+)$/.exec(String(v).trim())
  return m ? [Number(m[1]), Number(m[2]), Number(m[3])] : null
}

/** candidate 比 current 新吗。不是 x.y.z 的一律不算新。 */
export function isNewer(candidate: string, current: string): boolean {
  const a = parse(candidate), b = parse(current)
  if (!a || !b) return false
  for (let i = 0; i < 3; i++) if (a[i] !== b[i]) return a[i] > b[i]
  return false
}

export interface Latest { version: string; url: string; sumUrl: string }

/** 从版本页跳去的地址里读出最新版。必须是本仓库自己的标签页，标签必须是 vX.Y.Z，否则不认。 */
export function readLatest(location: string): Latest | null {
  if (typeof location !== 'string' || !location.startsWith(TAG_PAGE)) return null
  const tag = location.slice(TAG_PAGE.length)
  const ver = /^v\d+\.\d+\.\d+$/.test(tag) ? parse(tag) : null
  if (!ver) return null
  const url = `${DOWNLOAD}${tag}/${ASSET}`
  return { version: ver.join('.'), url, sumUrl: `${url}.sha256` }
}

export interface UpdateDeps {
  current: string
  /** 设置里有没有开着自动查新版。 */
  enabled(): boolean
  now(): number
  /** 跨窗口、跨重启记住的几样东西：checkedAt、found、skip、installed、told、toldAt。 */
  get(key: string): unknown
  set(key: string, value: unknown): Promise<void>
  /** 版本页会跳到哪个地址。 */
  latestLocation(): Promise<string>
  /** 取一小段文字；地址上没有这个文件就是 undefined。 */
  fetchText(url: string): Promise<string | undefined>
  download(url: string, maxBytes: number): Promise<Uint8Array>
  /** 把安装包存到扩展自己的目录，返回路径。 */
  save(bytes: Uint8Array, name: string): Promise<string>
  install(file: string): Promise<void>
  /** 重新加载窗口，让装好的新版生效。只重启扩展进程不行：VS Code 那样不会换成新装的版本。 */
  restart(): Promise<void>
  /** 弹一条提示，返回点了哪个按钮；关掉就是 undefined。 */
  ask(msg: string, ...buttons: string[]): Promise<string | undefined>
  openPage(): void
  /** available 或 installed 变了，侧边栏该重画了。 */
  changed(): void
}

const reason = (e: unknown): string => (e instanceof Error ? e.message : String(e)).replace(/[。.\s]+$/, '')

export class Updater {
  /** 查到的、比现在新的版本。 */
  available: string | undefined
  /** 已经装好、还没重启生效的版本。 */
  installed: string | undefined
  private busy = false
  /** 这个窗口打开时就记着「已经装好」的版本。打开的是新窗口，跑的却还是旧版，说明那次其实没装上，不能再拿它说「重新加载就好」。 */
  private notTaken: unknown

  constructor(private readonly d: UpdateDeps) {
    this.notTaken = d.get('installed')
    this.recall()
  }

  /** 把别的窗口、上一次运行记下的状态拿回来；已经不比现在新的就丢掉。 */
  private recall(): void {
    const newer = (key: string): string | undefined => {
      const v = this.d.get(key)
      return typeof v === 'string' && isNewer(v, this.d.current) ? v : undefined
    }
    this.installed = this.d.get('installed') === this.notTaken ? undefined : newer('installed')
    this.available = this.installed ? undefined : newer('found')
  }

  private async note(found: string | undefined): Promise<void> {
    if (this.available === found) return
    this.available = found
    await this.d.set('found', found)
    this.d.changed()
  }

  private async latest(): Promise<Latest> {
    const got = readLatest(await this.d.latestLocation())
    if (!got) throw new Error('GitHub 的回答读不懂')
    return got
  }

  /** 查一次有没有新版。manual：人自己点的，不管一小时一次的限制、开关和「不再提醒」，查不到也要回话。 */
  async check(manual = false): Promise<void> {
    this.recall()
    if (this.installed) {
      if (manual) await this.offerRestart(this.installed)
      return
    }
    if (!manual) {
      if (!this.d.enabled()) return
      const last = this.d.get('checkedAt')
      if (typeof last === 'number' && this.d.now() - last < HOUR) return
    }
    let got: Latest
    try {
      got = await this.latest()
    } catch (e) {
      if (manual && await this.d.ask(`没查到有没有新版：${reason(e)}。`, BTN_PAGE) === BTN_PAGE) this.d.openPage()
      return
    }
    await this.d.set('checkedAt', this.d.now())
    if (!isNewer(got.version, this.d.current)) {
      await this.note(undefined)
      if (manual) await this.d.ask(`代码体检已经是最新版（${this.d.current}）。`)
      return
    }
    await this.note(got.version)
    if (!manual) {
      if (this.d.get('skip') === got.version) return
      // 同一版一天只弹一次，免得每小时烦人一回；侧边栏上的「更新到」按钮一直在
      const toldAt = this.d.get('toldAt')
      if (this.d.get('told') === got.version && typeof toldAt === 'number' && this.d.now() - toldAt < DAY) return
    }
    await this.d.set('told', got.version)
    await this.d.set('toldAt', this.d.now())
    const answer = await this.d.ask(`代码体检有新版 ${got.version}（现在是 ${this.d.current}）。`, BTN_UPDATE, BTN_SKIP)
    if (answer === BTN_UPDATE) await this.apply()
    else if (answer === BTN_SKIP) await this.d.set('skip', got.version)
  }

  /** 下载、核对、安装。装之前重新问一次 GitHub，装的是此刻的最新版，而且只往新的装。 */
  async apply(): Promise<void> {
    if (this.busy) return
    this.busy = true
    // 干完活就放开，再去弹提示：提示挂着没人点的时候，不能把下一次点击也挡住
    let then: () => Promise<void>
    try {
      then = await this.install()
    } catch (e) {
      const why = reason(e)
      then = async () => {
        if (await this.d.ask(`自动更新没成功：${why}。可以手动下载安装。`, BTN_PAGE) === BTN_PAGE) this.d.openPage()
      }
    } finally {
      this.busy = false
    }
    await then()
  }

  /** 返回装完以后要说的话。 */
  private async install(): Promise<() => Promise<void>> {
    const got = await this.latest()
    if (!isNewer(got.version, this.d.current)) {
      await this.note(undefined)
      return async () => { await this.d.ask(`代码体检已经是最新版（${this.d.current}）。`) }
    }
    // 校验值随安装包一起发布；没有就不装，不摸黑装
    const sum = /^([0-9a-f]{64})(\s|$)/.exec((await this.d.fetchText(got.sumUrl) ?? '').trim().toLowerCase())?.[1]
    if (!sum) throw new Error('这一版没有附校验文件')
    const bytes = await this.d.download(got.url, MAX_BYTES)
    if (createHash('sha256').update(bytes).digest('hex') !== sum) throw new Error('下载的安装包和发布的不一致')
    if (bytes[0] !== 0x50 || bytes[1] !== 0x4b) throw new Error('下载到的不是安装包')
    await this.d.install(await this.d.save(bytes, `code-analyze-${got.version}.vsix`))
    this.notTaken = undefined
    this.installed = got.version
    this.available = undefined
    await this.d.set('installed', got.version)
    await this.d.set('found', undefined)
    this.d.changed()
    return () => this.offerRestart(got.version)
  }

  private async offerRestart(version: string): Promise<void> {
    if (await this.d.ask(`代码体检已更新到 ${version}，重新加载窗口后生效。`, BTN_RESTART) === BTN_RESTART) await this.d.restart()
  }

  restart(): Promise<void> {
    return this.d.restart()
  }
}
