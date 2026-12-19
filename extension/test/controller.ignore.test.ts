import { beforeEach, describe, expect, it } from 'vitest'
import { Controller } from '../src/controller'
import { FakeEngine, FakeHost, type BootOptions } from './fakes'
import { clone, fp1, mock } from './helpers'

let fake: FakeEngine
let host: FakeHost

async function boot(o: BootOptions): Promise<Controller> {
  fake = new FakeEngine(o)
  const c = new Controller(fake, host)
  await c.init()
  return c
}

beforeEach(() => { host = new FakeHost() })

describe('controller: ignore', () => {
  it('cancel or empty reason sends nothing to the engine', async () => {
    const c = await boot({ report: clone(mock) })
    host.reason = undefined; await c.handle('ignore', fp1)
    host.reason = '   '; await c.handle('ignore', fp1)
    expect(fake.ignoreCalls).toEqual([]); expect(host.infos).toEqual(['写一句原因再忽略'])
  })
  it('ignore then undo refreshes squiggles both times', async () => {
    const c = await boot({ report: clone(mock) }); host.reason = '上一层统一重试了'; await c.handle('pick', fp1); await c.handle('ignore', fp1)
    expect(fake.ignoreCalls).toEqual([[fp1, '上一层统一重试了']]); expect(c.ui).toMatchObject({ note: 'ignored', selected: undefined })
    expect(host.findingsSet.at(-1)!.length).toBe(7)
    expect(host.htmls.at(-1)).toContain('已忽略 1 条，不再显示，也不再扣分'); expect(host.htmls.at(-1)).toContain('data-action="undoIgnore"')
    await c.handle('undoIgnore'); expect(fake.unignoreCalls).toEqual([fp1]); expect(host.findingsSet.at(-1)!.length).toBe(8)
    expect(c.ui).toMatchObject({ note: undefined, selected: fp1 })
  })
  it('the reason is trimmed before it is saved', async () => {
    const c = await boot({ report: clone(mock) }); host.reason = '  有意为之  '; await c.handle('ignore', fp1)
    expect(fake.ignoreCalls).toEqual([[fp1, '有意为之']])
  })
  it('ignoring something that is not there says so and asks nothing', async () => {
    const c = await boot({ report: clone(mock) }); host.reason = 'x'; await c.handle('ignore', 'nope')
    expect(fake.ignoreCalls).toEqual([]); expect(host.infos).toEqual(['这条发现已经不在了，重新体检后再看'])
  })
  it('undo with nothing to undo does nothing', async () => {
    const c = await boot({ report: clone(mock) }); await c.handle('undoIgnore')
    expect(fake.unignoreCalls).toEqual([])
  })
  it('an engine refusal is said, and the finding stays', async () => {
    const c = await boot({ report: clone(mock) }); host.reason = 'x'
    fake.ignore = async () => { throw new Error('忽略记录写不进去') }
    await c.handle('ignore', fp1)
    expect(host.infos).toEqual(['没忽略成：忽略记录写不进去']); expect(c.ui.note).toBeUndefined(); expect(host.findingsSet.at(-1)!.length).toBe(8)
  })
  it('clearing the note forgets what could be undone', async () => {
    const c = await boot({ report: clone(mock) }); host.reason = 'x'; await c.handle('ignore', fp1)
    await c.handle('clearNote'); await c.handle('undoIgnore')
    expect(fake.unignoreCalls).toEqual([])
  })
})
