import { describe, expect, it } from 'vitest'
import { aiLabel, backendEnv, choices, codexModels, modelChoices, runChooseAI, validateBaseUrl, type AiSettings, type AiStore, type AiUi } from '../src/ai'
import type { Doctor } from '../src/types'

const NONE: AiSettings = { ai: 'auto', baseUrl: '', model: '', claudeModel: '', codexModel: '' }

function doctor(found: { claude?: boolean; codex?: boolean }): Doctor {
  const backends = [
    { id: 'claude-code', found: !!found.claude, version: found.claude ? '2.1.348 (Claude Code)' : '' },
    { id: 'codex', found: !!found.codex, version: found.codex ? 'codex-cli 0.179.0' : '' },
    { id: 'api', found: false, version: '' },
  ]
  return { engine: '0.1.0', python: '3.12.1', git: true, backends, selected: found.claude ? 'claude-code:default' : found.codex ? 'codex:default' : null }
}

function fakeStore(initial: Partial<AiSettings>, key?: string) {
  let s: AiSettings = { ...NONE, ...initial }
  let k = key
  const store: AiStore = {
    get: () => ({ ...s }),
    set: async patch => { s = { ...s, ...patch } },
    getKey: async () => k,
    setKey: async (_slot, v) => { k = v },
  }
  return store
}

/** 按顺序回答：数字是在列表里选第几项，字符串是往输入框里填的字，undefined 是按了取消。 */
function scripted(answers: (number | string | undefined)[]) {
  const asked: string[] = []
  const rejected: string[] = []
  const ui: AiUi = {
    pick: async (items, title) => { asked.push(title); const a = answers.shift(); return typeof a === 'number' ? a : undefined },
    input: async o => {
      asked.push(o.prompt + (o.password ? '（隐藏）' : ''))
      const a = answers.shift()
      if (typeof a !== 'string') return undefined
      const problem = o.validate?.(a)
      if (problem) { rejected.push(problem); return undefined }
      return a
    },
  }
  return { ui, asked, rejected }
}

describe('ai', () => {
  it('lists all three, marks what is found and what is picked', () => {
    const cs = choices(doctor({ claude: true, codex: false }), NONE)
    expect(cs.map(c => [c.id, c.picked])).toEqual([['claude-code', true], ['codex', false], ['api', false]])
    expect(cs[0].description).toContain('本机已安装，直接可用'); expect(cs[0].description).toContain('2.1.348')
    expect(cs[1].description).toContain('本机没找到')
    expect(cs[2].description).toBe('填接口地址、模型名和密钥，兼容 OpenAI 格式的都行')
  })
  it('a configured endpoint shows its host, a chosen model shows its name', () => {
    const cs = choices(doctor({ claude: true, codex: true }), { ...NONE, ai: 'api', baseUrl: 'https://api.example.com/v1', model: 'm', codexModel: 'some-model' })
    expect(cs.map(c => c.picked)).toEqual([false, false, true])
    expect(cs[2].description).toContain('api.example.com'); expect(cs[1].description).toContain('模型 some-model')
  })
  it('backendEnv carries the key only for the custom endpoint', async () => {
    const store = fakeStore({ ai: 'claude-code', baseUrl: 'https://h/v1', model: 'm' }, 'sk-1')
    expect(await backendEnv(store)).toEqual({ CODE_ANALYZE_BACKEND: 'claude-code' })
    await store.set({ ai: 'api' })
    expect(await backendEnv(store)).toEqual({ CODE_ANALYZE_BACKEND: 'api', CODE_ANALYZE_API_BASE_URL: 'https://h/v1', CODE_ANALYZE_MODEL: 'm', CODE_ANALYZE_API_KEY: 'sk-1' })
  })
  it('backendEnv passes each CLI its own model, also on auto', async () => {
    const store = fakeStore({ ai: 'auto', claudeModel: 'opus', codexModel: 'some-model', model: 'api-model' }, 'sk-1')
    expect(await backendEnv(store)).toEqual({ CODE_ANALYZE_BACKEND: 'auto', CODE_ANALYZE_CLAUDE_MODEL: 'opus', CODE_ANALYZE_CODEX_MODEL: 'some-model' })
  })
  it('cancelling any of the three inputs saves nothing', async () => {
    for (const answers of [[2, undefined], [2, 'https://h/v1', undefined], [2, 'https://h/v1', 'm', undefined]]) {
      const store = fakeStore({})
      expect(await runChooseAI(store, doctor({}), scripted(answers).ui)).toBe(false)
      expect(store.get()).toEqual(NONE); expect(await store.getKey('')).toBeUndefined()
    }
  })
  it('custom endpoint: address, model, then the key hidden; all three saved together', async () => {
    const store = fakeStore({})
    const s = scripted([2, 'https://api.example.com/v1', 'my-model', 'sk-9'])
    expect(await runChooseAI(store, doctor({}), s.ui)).toBe(true)
    expect(store.get()).toMatchObject({ ai: 'api', baseUrl: 'https://api.example.com/v1', model: 'my-model' }); expect(await store.getKey('https://api.example.com')).toBe('sk-9')
    expect(s.asked.at(-1)).toContain('（隐藏）')
  })
  it('a bad address or an empty model or key is refused', async () => {
    const bad = scripted([2, 'api.example.com'])
    await runChooseAI(fakeStore({}), doctor({}), bad.ui); expect(bad.rejected).toEqual(['地址要以 http:// 或 https:// 开头'])
    const empty = scripted([2, 'https://h/v1', '  '])
    await runChooseAI(fakeStore({}), doctor({}), empty.ui); expect(empty.rejected).toEqual(['模型名不能空'])
    const nokey = scripted([2, 'https://h/v1', 'm', ''])
    await runChooseAI(fakeStore({}), doctor({}), nokey.ui); expect(nokey.rejected).toEqual(['密钥不能空'])
  })
  it('picking Claude Code then a model from the list', async () => {
    const store = fakeStore({ ai: 'api' })
    const s = scripted([0, 2])                      // Claude Code → 列表第 3 项
    expect(await runChooseAI(store, doctor({ claude: true }), s.ui)).toBe(true)
    const list = modelChoices('claude-code', '', undefined)
    expect(store.get()).toMatchObject({ ai: 'claude-code', claudeModel: list[2].id })
    expect(list[0]).toMatchObject({ id: '', label: '用它自己的缺省模型', picked: true })
    expect(list.at(-1)).toMatchObject({ id: null, label: '自己填模型名…' })
  })
  it('picking the default model clears an earlier choice; typing one in saves it', async () => {
    const store = fakeStore({ codexModel: 'old' })
    await runChooseAI(store, doctor({ codex: true }), scripted([1, 0]).ui)
    expect(store.get()).toMatchObject({ ai: 'codex', codexModel: '' })
    const custom = modelChoices('codex', '', undefined).length - 1
    await runChooseAI(store, doctor({ codex: true }), scripted([1, custom, ' my-own-model ']).ui)
    expect(store.get().codexModel).toBe('my-own-model')
  })
  it('cancelling at the model step keeps everything as it was', async () => {
    const store = fakeStore({ ai: 'api', claudeModel: 'opus' })
    expect(await runChooseAI(store, doctor({ claude: true }), scripted([0, undefined]).ui)).toBe(false)
    expect(store.get()).toMatchObject({ ai: 'api', claudeModel: 'opus' })
  })
  it('a model chosen earlier that is not in the list is still shown as the current one', () => {
    const list = modelChoices('claude-code', 'claude-something-9', undefined)
    expect(list.filter(m => m.picked).map(m => m.id)).toEqual(['claude-something-9'])
  })
  it('codexModels reads the local list and skips hidden or broken entries', () => {
    const cache = JSON.stringify({ models: [{ slug: 'a-1', display_name: 'A One', visibility: 'list' }, { slug: 'hidden', visibility: 'hide' }, { display_name: 'no slug' }, 7] })
    expect(codexModels(cache)).toEqual([{ id: 'a-1', label: 'A One' }])
    expect(codexModels('{oops')).toEqual([]); expect(codexModels(undefined)).toEqual([]); expect(codexModels('{"models": 3}')).toEqual([])
    expect(modelChoices('codex', '', cache).map(m => m.id)).toEqual(['', 'a-1', null])
  })
  it('validateBaseUrl', () => {
    expect(validateBaseUrl('https://api.example.com/v1')).toBeUndefined()
    expect(validateBaseUrl('http://localhost:8080/v1')).toBeUndefined()
    expect(validateBaseUrl('api.example.com')).toBe('地址要以 http:// 或 https:// 开头')
    expect(validateBaseUrl('https://')).toBe('这个地址不完整')
  })
  it('aiLabel says where code goes only for the custom endpoint', () => {
    expect(aiLabel(doctor({ claude: true }), NONE)).toEqual({ label: 'Claude Code', sendsTo: undefined })
    expect(aiLabel(doctor({}), { ...NONE, ai: 'api', baseUrl: 'https://api.example.com/v1', model: 'm' }).sendsTo).toBe('api.example.com')
    expect(aiLabel(doctor({}), NONE)).toEqual({ label: undefined, sendsTo: undefined })
  })
  it('aiLabel names the model when one was chosen', () => {
    expect(aiLabel(doctor({ claude: true }), { ...NONE, claudeModel: 'opus' }).label).toBe('Claude Code（模型 opus）')
    expect(aiLabel(doctor({ claude: true, codex: true }), { ...NONE, ai: 'codex', codexModel: 'x-1' }).label).toBe('Codex（模型 x-1）')
    expect(aiLabel(doctor({ claude: true }), { ...NONE, codexModel: 'x-1' }).label).toBe('Claude Code')
  })
})
