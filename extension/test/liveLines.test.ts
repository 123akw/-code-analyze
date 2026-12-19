import { describe, expect, it } from 'vitest'
import { LiveLines, locate, shiftLine, type Edit } from '../src/liveLines'
import type { Finding } from '../src/types'
import { mock } from './helpers'

const finding = (fingerprint: string, file: string, line: number, quote: string): Finding => ({ ...mock.findings[0], fingerprint, file, line, quote })
const insert = (line: number, text: string, char = 0): Edit => ({ startLine: line, startChar: char, endLine: line, endChar: char, text })

const CODE = ['import time', '', 'def wait(client):', '    while client.status() != "ready":', '        time.sleep(5)', '    return client.get()']

describe('shiftLine', () => {
  it('lines typed above push the finding down', () => {
    expect(shiftLine(4, insert(0, '# a\n# b\n# c\n'))).toBe(7)
  })
  it('lines deleted above pull it up', () => {
    expect(shiftLine(4, { startLine: 0, startChar: 0, endLine: 2, endChar: 0, text: '' })).toBe(2)
  })
  it('an edit below leaves it alone', () => {
    expect(shiftLine(4, insert(5, 'x\n'))).toBe(4)
  })
  it('typing inside the line leaves it alone', () => {
    expect(shiftLine(4, insert(3, 'xx', 8))).toBe(4)
  })
  it('a new line typed at the very start of the line pushes it down', () => {
    expect(shiftLine(4, insert(3, '    log()\n'))).toBe(5)
  })
  it('Enter pressed in the middle of the line keeps the finding on the first half', () => {
    expect(shiftLine(4, insert(3, '\n', 10))).toBe(4)
  })
  it('a line swallowed by a replaced block lands where the block starts', () => {
    expect(shiftLine(4, { startLine: 1, startChar: 0, endLine: 5, endChar: 3, text: 'pass' })).toBe(2)
  })
})

describe('locate', () => {
  it('stays put when the quoted code is still on that line', () => {
    expect(locate(CODE, 4, '    while client.status() != "ready":')).toBe(4)
  })
  it('finds the quoted code when it moved', () => {
    expect(locate(['# new', '# new', ...CODE], 4, 'while client.status() != "ready":')).toBe(6)
  })
  it('picks the nearest copy when the same code appears twice', () => {
    const twice = ['pass  # x', 'a = 1', 'b = 2', 'c = 3', 'pass  # x']
    expect(locate(twice, 4, 'pass  # x')).toBe(5)
  })
  it('keeps the old line when the quoted code is gone or too short to recognise', () => {
    expect(locate(CODE, 4, 'nothing like this')).toBe(4)
    expect(locate(CODE, 4, ')')).toBe(4)
  })
  it('never points past the end of the file', () => {
    expect(locate(CODE, 99, 'nothing like this')).toBe(6)
  })
})

describe('LiveLines', () => {
  const report = [finding('a', 'svc/w.py', 4, CODE[3]), finding('b', 'svc/other.py', 9, 'x = compute()')]

  it('starts from the lines in the report', () => {
    const live = new LiveLines(); live.reset(report)
    expect(live.current().map(f => [f.fingerprint, f.line])).toEqual([['a', 4], ['b', 9]])
    expect(live.lineOf('a', 1)).toBe(4); expect(live.lineOf('nope', 12)).toBe(12)
    expect(live.touches('svc/w.py')).toBe(true); expect(live.touches('svc/none.py')).toBe(false)
  })
  it('follows an edit in that file only', () => {
    const live = new LiveLines(); live.reset(report)
    const changed = live.edit('svc/w.py', [insert(0, '# a\n# b\n')], ['# a', '# b', ...CODE])
    expect(changed).toBe(true)
    expect(live.current().map(f => [f.fingerprint, f.line])).toEqual([['a', 6], ['b', 9]])
  })
  it('takes several edits from one keystroke (multi-cursor) in any order', () => {
    const live = new LiveLines(); live.reset([finding('a', 'f.py', 4, 'zzz-not-in-file')])
    live.edit('f.py', [insert(0, 'x\n'), insert(2, 'y\n')], [])
    expect(live.lineOf('a', 0)).toBe(6)
  })
  it('re-finds the code when a file is opened after being changed elsewhere', () => {
    const live = new LiveLines(); live.reset(report)
    expect(live.sync('svc/w.py', ['', '', '', ...CODE])).toBe(true)
    expect(live.lineOf('a', 0)).toBe(7)
    expect(live.sync('svc/w.py', ['', '', '', ...CODE])).toBe(false)
  })
  it('goes back to the report when the file is closed', () => {
    const live = new LiveLines(); live.reset(report)
    live.edit('svc/w.py', [insert(0, '#\n')], ['#', ...CODE])
    live.forget('svc/w.py')
    expect(live.lineOf('a', 0)).toBe(4)
  })
  it('a fresh report replaces everything', () => {
    const live = new LiveLines(); live.reset(report)
    live.edit('svc/w.py', [insert(0, '#\n')], ['#', ...CODE])
    live.reset([finding('a', 'svc/w.py', 5, CODE[3])])
    expect(live.current().map(f => f.line)).toEqual([5])
  })
})
