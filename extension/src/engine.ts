import { spawn } from 'node:child_process'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { EngineFailed, EngineMissing, ReportUnreadable, type DeepEvent, type Doctor, type Estimate, type Launch, type Report } from './types'

/** 最多等多久。quickMs：自检；workMs：体检、估算、忽略这些要读整个项目的；stopMs：叫停以后多久还不退就强制结束。 */
interface Limits { quickMs: number; workMs: number; stopMs: number }
const LIMITS: Limits = { quickMs: 60_000, workMs: 15 * 60_000, stopMs: 15_000 }

interface Result { code: number; stdout: string; stderr: string }

/** 调引擎的唯一入口。参数一律用数组传，不拼成一条命令；密钥只走环境变量。 */
export class Engine {
  constructor(
    private readonly launch: Launch,
    private readonly root: string,
    private readonly backendEnv: () => Promise<Record<string, string>>,
    limits: Partial<Limits> = {},
  ) { this.limits = { ...LIMITS, ...limits } }

  private readonly limits: Limits

  private async envFor(withBackend: boolean) {
    return { ...process.env, ...this.launch.env, ...(withBackend ? await this.backendEnv() : {}) }
  }

  private start(args: string[], env: NodeJS.ProcessEnv) {
    return spawn(this.launch.command, [...this.launch.args, ...args], { cwd: this.launch.cwd, env, windowsHide: true })
  }

  private async run(args: string[], withBackend: boolean, limitMs: number): Promise<Result> {
    const env = await this.envFor(withBackend)
    return new Promise((resolve, reject) => {
      const child = this.start(args, env)
      const out: Buffer[] = []
      const err: Buffer[] = []
      // 动作是一个接一个排队做的：这里不设上限，一次卡住整个侧边栏就再也点不动了
      const timer = setTimeout(() => {
        child.kill('SIGKILL')
        reject(new EngineFailed(`超过 ${Math.max(1, Math.round(limitMs / 60_000))} 分钟没有跑完，已经停掉`, -1))
      }, limitMs)
      child.stdout.on('data', d => out.push(d))
      child.stderr.on('data', d => err.push(d))
      child.on('error', e => { clearTimeout(timer); reject(new EngineMissing(`引擎启动不了：${e.message}`)) })
      child.on('close', code => {
        clearTimeout(timer)
        resolve({ code: code ?? -1, stdout: Buffer.concat(out).toString('utf8'), stderr: Buffer.concat(err).toString('utf8') })
      })
    })
  }

  private async ok(args: string[], withBackend = false): Promise<string> {
    const r = await this.run(args, withBackend, this.limits.workMs)
    if (r.code !== 0) throw new EngineFailed(r.stderr.trim() || r.stdout.trim() || `引擎退出码 ${r.code}`, r.code)
    return r.stdout
  }

  private static lastJson<T>(stdout: string): T {
    const line = stdout.trim().split('\n').pop() ?? ''
    return JSON.parse(line) as T
  }

  async doctor(): Promise<Doctor> {
    let r: Result
    try {
      r = await this.run(['doctor', '--json', '--root', this.root], true, this.limits.quickMs)
    } catch (e) {
      throw e instanceof EngineMissing ? e : new EngineMissing((e as Error).message ?? String(e))
    }
    try {
      if (r.code !== 0) throw new Error(r.stderr)
      return Engine.lastJson<Doctor>(r.stdout)
    } catch {
      throw new EngineMissing(`引擎起不来：${r.stderr.trim().slice(-400) || '没有给出原因'}`)
    }
  }

  private async freshReport(): Promise<Report> {
    const report = await this.readReport()
    if (!report) throw new ReportUnreadable('引擎跑完了，但没有写出结果文件')
    return report
  }

  async scan(): Promise<Report> {
    await this.ok(['scan', '--root', this.root])
    return this.freshReport()
  }

  /** force：不用上次的结果，全部重查。 */
  async estimate(target: string, force = false): Promise<Estimate> {
    return Engine.lastJson<Estimate>(await this.ok(['deep', '--estimate', ...(force ? ['--force'] : []), '--root', this.root, '--', target], true))
  }

  /** done 给退出码（0 查完，4 没查完，3 没有能用的 AI，-1 引擎没起来）；stop 让引擎收尾后退出。 */
  deep(target: string, onEvent: (e: DeepEvent) => void, force = false): { done: Promise<number>; stop(): void } {
    let child: ReturnType<typeof spawn> | undefined
    let stopped = false
    let killer: ReturnType<typeof setTimeout> | undefined
    const halt = () => {          // 先请它收尾；到时间还不退就强制结束，不能让「正在停止」一直挂着
      const running = child
      if (!running) return
      running.kill('SIGTERM')
      killer ??= setTimeout(() => running.kill('SIGKILL'), this.limits.stopMs)
    }
    this.lastError = ''          // 上一次深查说的话不带到这一次
    const done = (async () => {
      const env = await this.envFor(true)
      child = this.start(['deep', '--json-events', ...(force ? ['--force'] : []), '--root', this.root, '--', target], env)
      if (stopped) halt()
      const running = child
      return new Promise<number>(resolve => {
        let buffer = ''
        const feed = (line: string) => {
          if (!line.trim()) return
          try {
            const event = JSON.parse(line)
            if (event && typeof event.event === 'string') onEvent(event as DeepEvent)
          } catch { /* 不是事件的输出，跳过 */ }
        }
        running.stdout!.setEncoding('utf8')
        running.stdout!.on('data', (text: string) => {
          buffer += text
          const lines = buffer.split('\n')
          buffer = lines.pop() ?? ''
          lines.forEach(feed)
        })
        running.stderr!.setEncoding('utf8')           // 一个汉字可能被切在两段里，让它自己拼
        running.stderr!.on('data', (text: string) => { this.lastError = (this.lastError + text).slice(-2000) })
        running.on('error', () => resolve(-1))
        running.on('close', code => { clearTimeout(killer); feed(buffer); resolve(code ?? -1) })
      })
    })()
    return { done, stop: () => { stopped = true; halt() } }
  }

  /** 最近一次深查在标准错误里说的话（引擎的报错是中文的，可以直接给人看）。 */
  lastError = ''

  async ignore(fingerprint: string, reason: string): Promise<Report> {
    await this.ok(['ignore', fingerprint, `--reason=${reason}`, '--root', this.root])      // 写成一个参数：原因以 - 开头也不会被当成选项
    return this.freshReport()
  }

  async unignore(fingerprint: string): Promise<Report> {
    await this.ok(['unignore', fingerprint, '--root', this.root])
    return this.freshReport()
  }

  async readReport(): Promise<Report | null> {
    let text: string
    try {
      text = await readFile(path.join(this.root, '.code-analyze', 'report.json'), 'utf8')
    } catch (e) {
      if ((e as NodeJS.ErrnoException).code === 'ENOENT') return null
      throw new ReportUnreadable(`结果文件读不了：${(e as Error).message}`)
    }
    let data: unknown
    try {
      data = JSON.parse(text)
    } catch {
      throw new ReportUnreadable('结果文件不是完整的 JSON')
    }
    if (!data || typeof data !== 'object' || Array.isArray(data) || (data as { schema?: unknown }).schema !== 1) {
      throw new ReportUnreadable('结果文件是别的版本写的')
    }
    return data as Report
  }
}
