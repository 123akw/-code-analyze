// 发现现在在第几行。结果文件里记的是查的时候的行号；人接着改代码，行号就得跟着走。
// 两个办法一起用：按每次编辑挪行号；再拿发现引用的那行原文对一下，对不上就找最近的一处。纯函数，不碰 VS Code。
import type { Finding } from './types'

/** 一次编辑：把 [start, end) 这段换成 text。行和列都从 0 数，和 VS Code 给的一样。 */
export interface Edit { startLine: number; startChar: number; endLine: number; endChar: number; text: string }

/** 一次编辑之后，原来在 line（从 1 数）的那行代码到了第几行。 */
export function shiftLine(line: number, e: Edit): number {
  const at = line - 1
  const added = e.text.split('\n').length - 1
  if (at < e.startLine) return line
  if (at > e.endLine) return line + added - (e.endLine - e.startLine)
  // 编辑正好停在这一行的行首：这一行原样还在，只是被前面换进来的内容顶了下去
  if (at === e.endLine && e.endChar === 0 && (e.startLine < at || e.startChar === 0)) return e.startLine + added + 1
  return e.startLine + 1          // 改的就是这一行，或者这一行被整段换掉了：留在这段开头
}

const norm = (s: string): string => s.split(/\s+/).filter(Boolean).join(' ')

/** 引用的第一行非空文字；太短认不出位置时返回空串。和引擎 validate.py 的 needle_of 一个口径。 */
function needleOf(quote: string): string {
  for (const raw of quote.split('\n')) {
    const text = norm(raw)
    if (text) return text.replace(/ /g, '').length >= 3 ? text : ''
  }
  return ''
}

/** 引用的那行代码现在在第几行：还在原处就不动；挪走了就取最近的一处；找不到就留在原处。 */
export function locate(lines: readonly string[], line: number, quote: string): number {
  const keep = lines.length ? Math.max(1, Math.min(line, lines.length)) : line
  const needle = needleOf(quote)
  if (!needle || !lines.length) return keep
  if (norm(lines[keep - 1]).includes(needle)) return keep
  let best: number | undefined
  lines.forEach((text, i) => {
    if (!norm(text).includes(needle)) return
    if (best === undefined || Math.abs(i + 1 - line) < Math.abs(best - line)) best = i + 1
  })
  return best ?? keep
}

export class LiveLines {
  private findings: Finding[] = []
  private readonly lines = new Map<string, number>()

  /** 换了一份新结果：全部按结果里的行号来。 */
  reset(findings: Finding[]): void {
    this.findings = findings
    this.lines.clear()
    for (const f of findings) this.lines.set(f.fingerprint, f.line)
  }

  /** 这个文件里有没有发现。 */
  touches(file: string): boolean {
    return this.findings.some(f => f.file === file)
  }

  lineOf(fingerprint: string, fallback: number): number {
    return this.lines.get(fingerprint) ?? fallback
  }

  /** 全部发现，行号换成现在的。 */
  current(): Finding[] {
    return this.findings.map(f => ({ ...f, line: this.lineOf(f.fingerprint, f.line) }))
  }

  private each(file: string, next: (f: Finding, line: number) => number): boolean {
    let changed = false
    for (const f of this.findings) {
      if (f.file !== file) continue
      const before = this.lineOf(f.fingerprint, f.line)
      const after = next(f, before)
      if (after !== before) { this.lines.set(f.fingerprint, after); changed = true }
    }
    return changed
  }

  /** 这个文件刚被改了。edits 的位置都按改之前算（VS Code 就是这么给的），text 是改完以后的全文。返回行号有没有变。 */
  edit(file: string, edits: Edit[], text: readonly string[]): boolean {
    const ordered = [...edits].sort((a, b) => b.startLine - a.startLine || b.startChar - a.startChar)     // 从后往前挪，前面的位置才不受影响
    const shifted = this.each(file, (_, line) => ordered.reduce(shiftLine, line))
    return this.sync(file, text) || shifted
  }

  /** 这个文件刚打开，或者在别处被改过：按引用的原文重新对位置。 */
  sync(file: string, text: readonly string[]): boolean {
    return this.each(file, (f, line) => locate(text, line, f.quote))
  }

  /** 这个文件关掉了：没存的改动不算数，回到结果里的行号。 */
  forget(file: string): boolean {
    return this.each(file, f => f.line)
  }
}
