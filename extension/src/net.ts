// 联网只为一件事：去 GitHub 看有没有新版、把安装包拿下来。别的地址一概不去。
import https from 'node:https'

const HOSTS = new Set(['github.com'])

/** 只认 https，只认 GitHub 和它放文件的服务器。跳转后的地址也要过这一关。 */
export function allowedUrl(url: string): boolean {
  let u: URL
  try { u = new URL(url) } catch { return false }
  return u.protocol === 'https:' && (HOSTS.has(u.hostname) || u.hostname.endsWith('.githubusercontent.com'))
}

const HEADERS = { 'User-Agent': 'code-analyze-vscode' }

export interface GetOptions { maxBytes: number; timeoutMs: number }

/** 取一个地址的内容。不带任何账号信息，也不带项目里的任何东西。 */
export function httpsGet(url: string, opts: GetOptions, hops = 5): Promise<Uint8Array> {
  return new Promise((resolve, reject) => {
    if (!allowedUrl(url)) { reject(new Error('地址不是 GitHub 的，没有去取')); return }
    const host = new URL(url).hostname
    const req = https.get(url, { headers: HEADERS }, res => {
      const status = res.statusCode ?? 0
      if (status >= 300 && status < 400 && res.headers.location) {
        res.resume()
        if (hops <= 0) { reject(new Error('跳转次数太多')); return }
        let next: string
        try { next = new URL(res.headers.location, url).toString() } catch { reject(new Error(`${host} 给的跳转地址不对`)); return }
        httpsGet(next, opts, hops - 1).then(resolve, reject)
        return
      }
      if (status === 404) { res.resume(); reject(new NotFound(`${host} 上没有这个文件`)); return }
      if (status !== 200) { res.resume(); reject(new Error(`${host} 回了 ${status}`)); return }
      const parts: Buffer[] = []
      let size = 0
      res.on('data', (chunk: Buffer) => {
        size += chunk.length
        if (size > opts.maxBytes) { req.destroy(new Error('文件比预期的大，没有下完')); return }
        parts.push(chunk)
      })
      res.on('end', () => resolve(new Uint8Array(Buffer.concat(parts))))
      res.on('error', reject)
    })
    req.setTimeout(opts.timeoutMs, () => req.destroy(new Error(`连 ${host} 超时`)))
    req.on('error', e => reject(/超时|没有下完/.test(e.message) ? e : new Error(`连不上 ${host}`)))
  })
}

/** 这个地址会跳到哪。不跟着跳，只把目的地址拿回来。 */
export function redirectOf(url: string, timeoutMs: number): Promise<string> {
  return new Promise((resolve, reject) => {
    if (!allowedUrl(url)) { reject(new Error('地址不是 GitHub 的，没有去取')); return }
    const host = new URL(url).hostname
    const req = https.get(url, { headers: HEADERS }, res => {
      res.resume()
      const status = res.statusCode ?? 0
      if (status < 300 || status >= 400 || !res.headers.location) { reject(new Error(`${host} 回了 ${status}`)); return }
      try { resolve(new URL(res.headers.location, url).toString()) } catch { reject(new Error(`${host} 给的跳转地址不对`)) }
    })
    req.setTimeout(timeoutMs, () => req.destroy(new Error(`连 ${host} 超时`)))
    req.on('error', e => reject(/超时/.test(e.message) ? e : new Error(`连不上 ${host}`)))
  })
}

/** 一个地址回了 404 之类的「没有这个文件」。 */
export class NotFound extends Error {}
