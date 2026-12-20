// 把打好的安装包整理成发版要挂的两个文件：固定名字的安装包，和它的校验文件。
// 扩展自己更新时两个都要：先看校验文件，对不上就不装。
import { createHash } from 'node:crypto'
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)))
const { version } = JSON.parse(readFileSync(path.join(root, 'package.json'), 'utf8'))
const built = path.join(root, `code-analyze-${version}.vsix`)
const out = path.join(root, 'release')
mkdirSync(out, { recursive: true })
const bytes = readFileSync(built)
copyFileSync(built, path.join(out, 'code-analyze.vsix'))
const sum = createHash('sha256').update(bytes).digest('hex')
writeFileSync(path.join(out, 'code-analyze.vsix.sha256'), `${sum}  code-analyze.vsix\n`)
console.log(`v${version}\n${path.join(out, 'code-analyze.vsix')}\n${path.join(out, 'code-analyze.vsix.sha256')}`)
