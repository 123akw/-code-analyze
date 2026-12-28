// 引擎输出的结构（和引擎 report.py、cli.py 的字段一一对应）以及扩展自己的几种错误。

export class PythonMissing extends Error {}      // 没找到 3.9 以上的 Python
export class EngineMissing extends Error {}      // 找到了 Python 但引擎起不来
export class ReportUnreadable extends Error {}   // 结果文件坏了或者是别的版本写的
export class EngineFailed extends Error {        // 引擎跑了但说不行，message 是引擎自己的话
  constructor(message: string, readonly code: number) { super(message) }
}

export type Layer = 'impl' | 'guard' | 'alert'
export type Severity = 'high' | 'medium' | 'low'
export type FirstSeenBy = 'system' | 'internal' | 'customer'
export type Grade = '清爽' | '还行' | '发臭' | '屎山'

export interface Finding {
  fingerprint: string
  item: string
  item_name: string
  layer: Layer
  severity: Severity
  file: string
  line: number
  function: string
  quote: string
  title: string
  how: string
  first_seen_by: FirstSeenBy
  fix: string
  case: string
  status: 'active' | 'stale' | 'recheck'
}

/** 一条被忽略的发现：是什么、在哪、为什么不算。 */
export interface IgnoredRow { fingerprint: string; file: string; line: number; item: string; title: string; reason: string; at: string }

export interface Deduction { metric: string; points: number; threshold: number; value: number; where: string }

export interface FileDeep {
  status: 'checked' | 'partial' | 'stale'
  backend: string
  commit: string | null
  checked_at: string
  covered: [number, number][]
  uncovered: [number, number][]
  impl: number | null
  guard: number | null
  alert: number | null
}

export interface FileRow {
  path: string
  language: string
  lines: number
  churn: number | null
  health: number
  grade: Grade
  deductions: Deduction[]
  deep: FileDeep | null
}

export type SkipReason = 'unsupported' | 'excluded' | 'large' | 'minified' | 'binary' | 'link' | 'unreadable'
/** 体检扫了哪些、哪些没扫。paths 最多列 50 个，count 是实数。 */
export interface Scope {
  seen: number
  scanned: number
  other: number                      // 不是代码的文件：图片、文档、数据、配置
  skipped: { reason: SkipReason; count: number; kinds: { kind: string; count: number }[]; paths: string[] }[]
  dirs: string[]                     // 整个没看的目录：没有 git 时是依赖和产物目录，有 git 时是套在里面的别的仓库
}

export interface Report {
  schema: 1
  engine_version: string
  root: string
  commit: string | null
  generated_at: string
  has_git: boolean
  shallow?: boolean
  totals: { files: number; lines: number }
  scores: { health: number; health_grade: Grade; impl: number | null; guard: number | null; alert: number | null; total: number | null; capped: string[]; coverage: number }
  files: FileRow[]
  hotspots: string[]
  findings: Finding[]
  ignored_count: number
  ignored?: IgnoredRow[]
  dropped: number
  gaps: { layer: Layer; item: string; name: string; count: number }[]
  scope?: Scope                      // 旧版本写的结果里没有
  git?: GitCheck | null              // 同上；不是 git 仓库时是 null
}

/** 分支和提交体检。文字都是引擎写好的；分支名和提交说明来自被查的项目，显示时要转义。 */
export interface GitNote { id: string; say: string; fact: string; tip: string; count: number; names: string[] }
export interface GitCheck { verdict: string; say: string; main: string | null; branches: number; commits: number; shallow: boolean; notes: GitNote[] }

/** cwd：引擎在哪个目录里启动。绝不能是被检查的项目——Python 会把当前目录里的文件当模块加载。 */
export interface Launch { command: string; args: string[]; env: Record<string, string>; cwd: string }
export interface Doctor { engine: string; python: string; git: boolean; backends: { id: string; found: boolean; version: string }[]; selected: string | null }
export interface Estimate { lines: number; chunks: number; cached_chunks: number; todo_lines?: number; minutes: number; backend: string | null }
export type DeepEvent = { event: 'start' | 'chunk' | 'error' | 'file' | 'done'; [k: string]: unknown }
