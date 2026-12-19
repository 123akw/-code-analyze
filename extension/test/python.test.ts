import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { bundledLaunch, candidates, findPython, parseVersion } from '../src/python'
import { PythonMissing } from '../src/types'

describe('python', () => {
  it('findPython takes the first candidate that is 3.9 or newer', async () => {
    const run = async (b: string) => ({ python3: '3.8.10', python: '3.12.1' } as Record<string, string>)[b] ?? null
    expect(await findPython(['python3', 'python'], run)).toEqual({ bin: 'python', version: '3.12.1' })
    await expect(findPython(['python3'], run)).rejects.toBeInstanceOf(PythonMissing)
    await expect(findPython(['nope'], run)).rejects.toBeInstanceOf(PythonMissing)
  })
  it('3.9 itself is new enough, 2.7 and garbage are not', async () => {
    const run = async (b: string) => ({ a: '2.7.18', b: 'banana', c: '3.9.0' } as Record<string, string>)[b] ?? null
    expect(await findPython(['a', 'b', 'c'], run)).toEqual({ bin: 'c', version: '3.9.0' })
  })
  it('parseVersion reads what `python --version` prints', () => {
    expect(parseVersion('Python 3.9.6\n')).toBe('3.9.6')
    expect(parseVersion('Python 3.13.0rc1')).toBe('3.13.0')
    expect(parseVersion('command not found')).toBeNull()
  })
  it('candidates: the configured path first, py -3 only on Windows', () => {
    expect(candidates('/opt/py/bin/python', 'darwin')).toEqual(['/opt/py/bin/python', 'python3', 'python'])
    expect(candidates('', 'linux')).toEqual(['python3', 'python'])
    expect(candidates('  ', 'win32')).toEqual(['python3', 'python', 'py -3'])
  })
  it('bundledLaunch points PYTHONPATH at the shipped engine and its vendor dir', () => {
    const l = bundledLaunch('/usr/bin/python3', '/ext')
    expect(l.command).toBe('/usr/bin/python3')
    expect(l.args).toEqual(['-m', 'code_analyze'])
    expect(l.env.PYTHONPATH.split(path.delimiter)).toEqual([path.join('/ext', 'engine'), path.join('/ext', 'engine', 'vendor')])
  })
  it('bundledLaunch keeps the launcher arguments of `py -3`', () => {
    expect(bundledLaunch('py -3', '/ext')).toMatchObject({ command: 'py', args: ['-3', '-m', 'code_analyze'] })
  })
})
