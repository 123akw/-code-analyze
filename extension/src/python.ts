import { execFile } from 'node:child_process'
import path from 'node:path'
import { PythonMissing, type Launch } from './types'

const MIN: [number, number] = [3, 9]

/** 从 `python --version` 的输出里取出 "3.12.1" 这样的版本号。 */
export function parseVersion(text: string): string | null {
  const m = /Python\s+(\d+\.\d+(?:\.\d+)?)/.exec(text)
  return m ? m[1] : null
}

function newEnough(version: string): boolean {
  const [major, minor] = version.split('.').map(Number)
  if (!Number.isFinite(major) || !Number.isFinite(minor)) return false
  return major > MIN[0] || (major === MIN[0] && minor >= MIN[1])
}

/** 候选顺序：设置里填的 → python3 → python →（Windows）py -3。 */
export function candidates(configured: string, platform: string): string[] {
  const list = configured.trim() ? [configured.trim()] : []
  list.push('python3', 'python')
  if (platform === 'win32') list.push('py -3')
  return list
}

/** 只有 `py -3` 这一种写法带参数；别的候选整个当成路径（路径里可以有空格）。 */
function split(bin: string): [string, string[]] {
  return bin === 'py -3' ? ['py', ['-3']] : [bin, []]
}

export async function findPython(list: string[], run: (bin: string) => Promise<string | null>): Promise<{ bin: string; version: string }> {
  for (const bin of list) {
    const version = await run(bin).catch(() => null)
    if (version && newEnough(version)) return { bin, version }
  }
  throw new PythonMissing(`没找到 Python ${MIN[0]}.${MIN[1]} 或更新的版本`)
}

/** 真去问一下这个 Python 的版本；起不来、超时都算没有。 */
export function probeVersion(bin: string): Promise<string | null> {
  const [command, args] = split(bin)
  return new Promise(resolve => {
    execFile(command, [...args, '--version'], { timeout: 5000, windowsHide: true }, (err, stdout, stderr) => {
      resolve(err ? null : parseVersion(`${stdout}\n${stderr}`))
    })
  })
}

export function bundledLaunch(python: string, extensionDir: string): Launch {
  const [command, args] = split(python)
  const engine = path.join(extensionDir, 'engine')
  return {
    command,
    args: [...args, '-m', 'code_analyze'],
    cwd: engine,                         // 在引擎自己的目录里启动，不在被检查的项目里
    env: {
      PYTHONPATH: [engine, path.join(engine, 'vendor')].join(path.delimiter),
      PYTHONDONTWRITEBYTECODE: '1',      // 不往扩展目录里写缓存
      PYTHONUTF8: '1',                   // Windows 上中文不乱码
    },
  }
}
