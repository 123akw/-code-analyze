// 把分析引擎和它的依赖放进 extension/engine/，随扩展一起装。使用者机器上只要有 Python 3.9 以上。
// 用法：node scripts/bundle-engine.mjs   （在 extension/ 目录下）
import { execFileSync } from 'node:child_process'
import { cpSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ext = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const repo = path.resolve(ext, '..')
const engine = path.join(ext, 'engine')
const vendor = path.join(engine, 'vendor')

function walk(dir, visit) {
  for (const name of readdirSync(dir)) {
    const full = path.join(dir, name)
    if (statSync(full).isDirectory()) { if (visit(full, true) !== false) walk(full, visit) } else visit(full, false)
  }
}

rmSync(engine, { recursive: true, force: true })
mkdirSync(vendor, { recursive: true })

// 1. 引擎源码
cpSync(path.join(repo, 'src', 'code_analyze'), path.join(engine, 'code_analyze'), { recursive: true })

// 2. 依赖：装成纯文件，不编译、不带可执行入口
// 版本写死：每次打出来的包里是同一份依赖，和 THIRD_PARTY_NOTICES.md 里写的对得上。要升级就两处一起改。
const PINNED = ['lizard==1.26.2', 'pathspec==1.1.1', 'pygments==2.21.0']
execFileSync('uv', ['pip', 'install', '--quiet', '--target', vendor, '--no-compile', '--python-version', '3.9', ...PINNED], { stdio: 'inherit', cwd: repo })

// 3. 清掉用不着的
rmSync(path.join(vendor, 'bin'), { recursive: true, force: true })
const junk = []
walk(engine, (full, isDir) => {
  const name = path.basename(full)
  if (isDir && name === '__pycache__') { junk.push(full); return false }
  if (!isDir && /\.(pyc|pyo)$/.test(name)) junk.push(full)
})
junk.forEach(p => rmSync(p, { recursive: true, force: true }))

// 4. 不能带和平台绑定的库：带了的话换一台机器就跑不了
const native = []
walk(engine, (full, isDir) => { if (!isDir && /\.(so|pyd|dylib|dll)$/.test(full)) native.push(path.relative(engine, full)) })
if (native.length) {
  console.error('带进了和平台绑定的库，不能随扩展分发：\n  ' + native.join('\n  '))
  process.exit(1)
}

// 5. 随带的库和许可证，写成一份说明
const notices = ['# 随扩展带的第三方库', '', '代码体检的扩展安装包里带着下面这些库，原样分发，没有改动。', '']
const libs = []
for (const name of readdirSync(vendor).filter(n => n.endsWith('.dist-info')).sort()) {
  const info = path.join(vendor, name)
  const meta = readFileSync(path.join(info, 'METADATA'), 'utf8')
  const field = key => (new RegExp(`^${key}: (.+)$`, 'm').exec(meta) ?? [])[1]?.trim() ?? ''
  const licenseName = field('License-Expression') || field('License').split('\n')[0]
    || (/^Classifier: License :: OSI Approved :: (.+)$/m.exec(meta) ?? [])[1] || '见下面的许可证全文'
  const texts = []
  walk(info, (full, isDir) => { if (!isDir && /(licen[sc]e|copying|notice|authors)/i.test(path.basename(full))) texts.push(full) })
  libs.push(`${field('Name')} ${field('Version')}`)
  notices.push(`## ${field('Name')} ${field('Version')}`, '', `- 许可证：${licenseName}`, `- 主页：${field('Home-page') || (/^Project-URL: [^,]+, (.+)$/m.exec(meta) ?? [])[1] || '见 PyPI'}`, '')
  for (const file of texts.sort()) notices.push('```', readFileSync(file, 'utf8').trimEnd(), '```', '')
  if (!texts.length) notices.push('（这个库的安装包里没有单独的许可证文件，许可证以上面写的为准。）', '')
}
const text = notices.join('\n')
writeFileSync(path.join(repo, 'THIRD_PARTY_NOTICES.md'), text)
writeFileSync(path.join(ext, 'THIRD_PARTY_NOTICES.md'), text)

if (!existsSync(path.join(vendor, 'lizard.py'))) {
  console.error('依赖没装进去：找不到 vendor/lizard.py')
  process.exit(1)
}
console.log(`引擎已放进 ${path.relative(repo, engine)}，随带：${libs.join('、')}`)
