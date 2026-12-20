// 联网只为一件事：去 GitHub 看有没有新版、把安装包拿下来。别的地址一概不去。
import https from 'node:https'

const HOSTS = new Set(['github.com'])
const HEADERS = { 'User-Agent': 'code-analyze-vscode' }

/** 只认 https，只认 GitHub 和它放文件的服务器。跳转后的地址也要过这一关。 */
export function allowedUrl(url: string): boolean {
  let u: URL
  try { u = new URL(url) } catch { return false }
  return u.protocol === 'https:' && (HOSTS.has(u.hostname) || u.hostname.endsWith('.githubusercontent.com'))
}

/** 没连上，或者连上了但中途断了、超时了。这一类值得再试。 */
export class NetDown extends Error {}
/** 地址上没有这个文件。 */
export class NotFound extends Error {}

/** 连不上就隔一会儿再试，最多 tries 次。对方明确回了话（哪怕是拒绝）就不重复。 */
export async function retrying<T>(run: () => Promise<T>, tries = 3, waitMs = 800): Promise<T> {
  for (let n = 1; ; n++) {
    try {
      return await run()
    } catch (e) {
      if (!(e instanceof NetDown) || n >= tries) throw e
      await new Promise(done => setTimeout(done, waitMs * n))
    }
  }
}

const down = (host: string, e: Error): NetDown => {
  if (e instanceof NetDown) return e
  const code = (e as NodeJS.ErrnoException).code
  return new NetDown(`连不上 ${host}${code ? `（${code}）` : ''}`)
}

export interface GetOptions { maxBytes: number; timeoutMs: number }

function getOnce(url: string, opts: GetOptions, hops: number): Promise<Uint8Array> {
  return new Promise((resolve, reject) => {
    if (!allowedUrl(url)) { reject(new Error('地址不是 GitHub 的，没有去取')); return }
    const host = new URL(url).hostname
    let tooBig = false
    const req = https.get(url, { headers: HEADERS }, res => {
      const status = res.statusCode ?? 0
      if (status >= 300 && status < 400 && res.headers.location) {
        res.resume()
        if (hops <= 0) { reject(new Error('跳转次数太多')); return }
        let next: string
        try { next = new URL(res.headers.location, url).toString() } catch { reject(new Error(`${host} 给的跳转地址不对`)); return }
        getOnce(next, opts, hops - 1).then(resolve, reject)
        return
      }
      if (status === 404) { res.resume(); reject(new NotFound(`${host} 上没有这个文件`)); return }
      if (status !== 200) { res.resume(); reject(new Error(`${host} 回了 ${status}`)); return }
      const parts: Buffer[] = []
      let size = 0
      res.on('data', (chunk: Buffer) => {
        size += chunk.length
        if (size > opts.maxBytes) { tooBig = true; req.destroy(); return }
        parts.push(chunk)
      })
      res.on('end', () => { if (!tooBig) resolve(new Uint8Array(Buffer.concat(parts))) })
      res.on('error', e => reject(tooBig ? new Error('文件比预期的大，没有下完') : down(host, e)))
    })
    req.setTimeout(opts.timeoutMs, () => req.destroy(new NetDown(`连 ${host} 超时`)))
    req.on('error', e => reject(tooBig ? new Error('文件比预期的大，没有下完') : down(host, e)))
  })
}

/** 取一个地址的内容，跟着跳转走。不带任何账号信息，也不带项目里的任何东西。 */
export function httpsGet(url: string, opts: GetOptions): Promise<Uint8Array> {
  return retrying(() => getOnce(url, opts, 5))
}

function redirectOnce(url: string, timeoutMs: number): Promise<string> {
  return new Promise((resolve, reject) => {
    if (!allowedUrl(url)) { reject(new Error('地址不是 GitHub 的，没有去取')); return }
    const host = new URL(url).hostname
    const req = https.get(url, { headers: HEADERS }, res => {
      res.resume()
      const status = res.statusCode ?? 0
      if (status < 300 || status >= 400 || !res.headers.location) { reject(new Error(`${host} 回了 ${status}`)); return }
      try { resolve(new URL(res.headers.location, url).toString()) } catch { reject(new Error(`${host} 给的跳转地址不对`)) }
    })
    req.setTimeout(timeoutMs, () => req.destroy(new NetDown(`连 ${host} 超时`)))
    req.on('error', e => reject(down(host, e)))
  })
}

/** 这个地址会跳到哪。不跟着跳，只把目的地址拿回来。 */
export function redirectOf(url: string, timeoutMs: number): Promise<string> {
  return retrying(() => redirectOnce(url, timeoutMs))
}
