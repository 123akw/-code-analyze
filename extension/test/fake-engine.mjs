// 测试用的假引擎：按第一个参数模拟各命令，把收到的参数和密钥记到 FAKE_LOG 指的文件里。
import { appendFileSync, mkdirSync, writeFileSync } from 'node:fs'
import path from 'node:path'

const argv = process.argv.slice(2)
const cmd = argv[0]
const root = argv[argv.indexOf('--root') + 1]
if (process.env.FAKE_LOG) {
  appendFileSync(process.env.FAKE_LOG, JSON.stringify({ argv, key: process.env.CODE_ANALYZE_API_KEY ?? null, cwd: process.cwd() }) + '\n')
}
const say = (o) => process.stdout.write(JSON.stringify(o) + '\n')
const report = { schema: 1, engine_version: 'fake', root, commit: null, generated_at: '2026-12-19T00:00:00Z', has_git: false,
  totals: { files: 1, lines: 10 }, scores: { health: 90, health_grade: '清爽', impl: null, guard: null, alert: null, total: null, capped: [], coverage: 0 },
  files: [], hotspots: [], findings: [], ignored_count: 0, dropped: 0, gaps: [] }
const writeReport = () => {
  mkdirSync(path.join(root, '.code-analyze'), { recursive: true })
  writeFileSync(path.join(root, '.code-analyze', 'report.json'), JSON.stringify(report))
}

if (cmd === 'doctor') {
  say({ engine: 'fake', python: '3.12.1', git: true, backends: [{ id: 'claude-code', found: true, version: '1' }], selected: 'claude-code:default' })
} else if (cmd === 'scan' || cmd === 'ignore' || cmd === 'unignore') {
  if (process.env.FAKE_FAIL) { process.stderr.write('没有这条发现：abc\n'); process.exit(2) }
  writeReport()
} else if (cmd === 'deep' && argv.includes('--estimate')) {
  say({ lines: 100, chunks: 1, cached_chunks: 0, minutes: 1, backend: 'claude-code:default' })
} else if (cmd === 'deep') {
  // 真引擎也是先装好信号处理再开始报进度
  if (process.env.FAKE_SLOW) process.on('SIGTERM', () => { say({ event: 'done', status: 'partial', findings: 0 }); process.exit(4) })
  if (process.env.FAKE_STDERR) process.stderr.write(process.env.FAKE_STDERR + '\n')
  say({ event: 'start', chunks: 1, cached: 0 })
  if (process.env.FAKE_SLOW) {
    setInterval(() => {}, 1000)
  } else {
    process.stdout.write('{"event":"chunk","file":"a.py","done":1,"total":1,"findings":0,"cac')    // 一行分两次写出来
    setTimeout(() => {
      process.stdout.write('hed":false}\n不是 JSON 的一行\n')
      say({ event: 'file', path: 'a.py', status: 'checked' })
      say({ event: 'done', status: 'checked', findings: 0 })
    }, 20)
  }
} else {
  process.exit(2)
}
