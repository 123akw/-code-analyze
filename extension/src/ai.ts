// 选择用哪个 AI、哪个模型来深查。纯逻辑；设置、钥匙串和弹出的选择框都从外面给。
import type { Doctor } from './types'

export type AiKind = 'claude-code' | 'codex' | 'api'
export interface AiSettings { ai: 'auto' | AiKind; baseUrl: string; model: string; claudeModel: string; codexModel: string }

/** 把 VS Code 的设置和钥匙串隔在外面。 */
export interface AiStore {
  get(): AiSettings
  set(patch: Partial<AiSettings>): Promise<void>
  /** slot 见 keySlot：一个接口地址一把密钥。 */
  getKey(slot: string): Promise<string | undefined>
  setKey(slot: string, key: string): Promise<void>
}

/** 把 VS Code 的选择框和输入框隔在外面。pick 返回选了第几项，取消返回 undefined。 */
export interface AiUi {
  pick(items: { label: string; description: string; picked: boolean }[], title: string): Promise<number | undefined>
  input(o: { prompt: string; placeholder?: string; value?: string; password?: boolean; validate?: (v: string) => string | undefined }): Promise<string | undefined>
}

export interface Choice { id: AiKind; label: string; description: string; picked: boolean }
export interface ModelChoice { id: string | null; label: string; description: string; picked: boolean }      // id 为 null 是「自己填」

const NAMES: Record<AiKind, string> = { 'claude-code': 'Claude Code', codex: 'Codex', api: '自配接口' }
/** Claude Code 自己认的三个别名（见 `claude --help` 的 --model），始终指向各档最新的模型。 */
const CLAUDE_ALIASES = [
  { id: 'fable', label: 'fable' },
  { id: 'opus', label: 'opus' },
  { id: 'sonnet', label: 'sonnet' },
]

function hostOf(baseUrl: string): string | undefined {
  try { return new URL(baseUrl).hostname || undefined } catch { return undefined }
}

/** 确认框里写的「发到哪」。用 http 又不是发给本机的，要说清楚没有加密。 */
function sendsTo(baseUrl: string): string | undefined {
  const host = hostOf(baseUrl)
  if (!host) return undefined
  const local = /^(localhost|127(\.\d+){3}|\[::1\])$/.test(host)
  return /^http:/i.test(baseUrl.trim()) && !local ? `${host}（http 没有加密，代码和密钥在路上能被看到）` : host
}

/** 密钥存在哪个格子里：按接口的协议、主机和端口分。地址换到别家，取不到原来那把，也就不会把它发过去。 */
export function keySlot(baseUrl: string): string {
  try {
    const u = new URL(baseUrl.trim())
    return /^https?:$/.test(u.protocol) && u.host ? `${u.protocol}//${u.host}` : ''
  } catch { return '' }
}

/** 设置是「自动」时，实际会用哪一个：听引擎的。 */
function resolved(doctor: Doctor, s: AiSettings): AiKind | undefined {
  if (s.ai !== 'auto') return s.ai
  const kind = (doctor.selected ?? '').split(':')[0]
  return kind === 'claude-code' || kind === 'codex' || kind === 'api' ? kind : undefined
}

const modelOf = (s: AiSettings, kind: AiKind): string => (kind === 'claude-code' ? s.claudeModel : kind === 'codex' ? s.codexModel : s.model).trim()

export function choices(doctor: Doctor, s: AiSettings): Choice[] {
  const using = resolved(doctor, s)
  const cli = (id: 'claude-code' | 'codex'): Choice => {
    const info = doctor.backends.find(b => b.id === id)
    const model = modelOf(s, id)
    const description = info?.found
      ? ['本机已安装，直接可用', info.version, model ? `模型 ${model}` : ''].filter(Boolean).join('　')
      : '本机没找到'
    return { id, label: NAMES[id], description, picked: using === id }
  }
  const host = hostOf(s.baseUrl)
  return [cli('claude-code'), cli('codex'), {
    id: 'api', label: '自己配置接口…', picked: using === 'api',
    description: host ? `已配置 ${host}　填接口地址、模型名和密钥，兼容 OpenAI 格式的都行` : '填接口地址、模型名和密钥，兼容 OpenAI 格式的都行',
  }]
}

/** 读 Codex 存在本机的模型清单（~/.codex/models_cache.json 的内容）。读不懂就当没有。 */
export function codexModels(cacheJson: string | undefined): { id: string; label: string }[] {
  if (!cacheJson) return []
  try {
    const models = (JSON.parse(cacheJson) as { models?: unknown }).models
    if (!Array.isArray(models)) return []
    return models.flatMap(m => {
      if (!m || typeof m !== 'object') return []
      const { slug, display_name: name, visibility } = m as { slug?: unknown; display_name?: unknown; visibility?: unknown }
      if (typeof slug !== 'string' || !slug || (visibility !== undefined && visibility !== 'list')) return []
      return [{ id: slug, label: typeof name === 'string' && name ? name : slug }]
    })
  } catch {
    return []
  }
}

export function modelChoices(kind: 'claude-code' | 'codex', current: string, codexCache: string | undefined): ModelChoice[] {
  const known = kind === 'claude-code' ? CLAUDE_ALIASES : codexModels(codexCache)
  const now = current.trim()
  const list: ModelChoice[] = [{ id: '', label: '用它自己的缺省模型', description: `${NAMES[kind]} 平时用哪个就用哪个`, picked: now === '' }]
  for (const m of known) list.push({ id: m.id, label: m.label, description: m.id === m.label ? '' : m.id, picked: now === m.id })
  if (now && !known.some(m => m.id === now)) list.push({ id: now, label: now, description: '上次填的', picked: true })
  list.push({ id: null, label: '自己填模型名…', description: '列表里没有的，填它的完整名字', picked: false })
  return list
}

export function validateBaseUrl(v: string): string | undefined {
  const text = v.trim()
  if (!/^https?:\/\//i.test(text)) return '地址要以 http:// 或 https:// 开头'
  return hostOf(text) ? undefined : '这个地址不完整'
}

/** 把设置变成交给引擎的环境变量。密钥只在用自配接口时带。 */
export async function backendEnv(store: AiStore): Promise<Record<string, string>> {
  const s = store.get()
  const env: Record<string, string> = { CODE_ANALYZE_BACKEND: s.ai }
  if (s.ai === 'api') {
    env.CODE_ANALYZE_API_BASE_URL = s.baseUrl.trim()
    env.CODE_ANALYZE_MODEL = s.model.trim()
    const slot = keySlot(s.baseUrl)
    const key = slot ? await store.getKey(slot) : undefined
    if (key) env.CODE_ANALYZE_API_KEY = key
    return env
  }
  if (s.claudeModel.trim()) env.CODE_ANALYZE_CLAUDE_MODEL = s.claudeModel.trim()
  if (s.codexModel.trim()) env.CODE_ANALYZE_CODEX_MODEL = s.codexModel.trim()
  return env
}

/** 确认框里写的「用谁来查」，以及代码会不会发到别处。 */
export function aiLabel(doctor: Doctor, s: AiSettings): { label: string | undefined; sendsTo: string | undefined } {
  const kind = resolved(doctor, s)
  if (!kind) return { label: undefined, sendsTo: undefined }
  if (kind === 'api') return { label: NAMES.api, sendsTo: sendsTo(s.baseUrl) }
  const model = modelOf(s, kind)
  return { label: model ? `${NAMES[kind]}（模型 ${model}）` : NAMES[kind], sendsTo: undefined }
}

async function chooseModel(kind: 'claude-code' | 'codex', store: AiStore, ui: AiUi, codexCache: string | undefined): Promise<boolean> {
  const field = kind === 'claude-code' ? 'claudeModel' : 'codexModel'
  const list = modelChoices(kind, store.get()[field], codexCache)
  const at = await ui.pick(list, `${NAMES[kind]} 用哪个模型来查？`)
  if (at === undefined || !list[at]) return false
  let model = list[at].id
  if (model === null) {
    const typed = await ui.input({ prompt: `${NAMES[kind]} 的模型名`, placeholder: '照它自己认的名字填', validate: v => (v.trim() ? undefined : '模型名不能空') })
    if (typed === undefined) return false
    model = typed.trim()
  }
  await store.set({ ai: kind, [field]: model })
  return true
}

async function chooseApi(store: AiStore, ui: AiUi): Promise<boolean> {
  const now = store.get()
  const baseUrl = await ui.input({ prompt: '接口地址', placeholder: 'https://api.example.com/v1', value: now.baseUrl, validate: validateBaseUrl })
  if (baseUrl === undefined) return false
  const model = await ui.input({ prompt: '模型名', placeholder: '接口提供方给的模型名', value: now.model, validate: v => (v.trim() ? undefined : '模型名不能空') })
  if (model === undefined) return false
  const key = await ui.input({ prompt: '密钥（只存进系统钥匙串，不会写进项目文件；被查的代码会发到你填的地址）', placeholder: '只存进系统钥匙串', password: true, validate: v => (v.trim() ? undefined : '密钥不能空') })
  if (key === undefined) return false
  // 三样都填完才一起存；中途取消什么都不留
  await store.setKey(keySlot(baseUrl), key.trim())
  await store.set({ ai: 'api', baseUrl: baseUrl.trim(), model: model.trim() })
  return true
}

/** 整个选择流程。返回 true 表示改了设置。 */
export async function runChooseAI(store: AiStore, doctor: Doctor, ui: AiUi, codexCache?: string): Promise<boolean> {
  const list = choices(doctor, store.get())
  const at = await ui.pick(list, '用哪个 AI 来深查？本机已经登录的可以直接用，不用填密钥。')
  if (at === undefined || !list[at]) return false
  const kind = list[at].id
  return kind === 'api' ? chooseApi(store, ui) : chooseModel(kind, store, ui, codexCache)
}
