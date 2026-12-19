# 代码体检（code-analyze）实现计划

> **给执行的 agent：** 必须用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 按任务逐个实现。步骤用 `- [ ]` 勾选跟踪。

**目标：** 做出一个通用的代码体检工具：命令行引擎出健康分和热点，对选中的文件用 Claude Code 深查实现、防护、告警三层缺口；VS Code 扩展在侧边栏显示结果；同一份清单生成一个设计阶段用的 Claude Code 技能。

**架构：** 引擎是 Python 程序 `code_analyze`，所有分析和打分都在引擎里，结果写进被检查项目的 `.code-analyze/` 目录。扩展（TypeScript）把引擎源码和依赖库一起打进 `.vsix`，用本机 Python 直接运行它（`python -m code_analyze`），读结果文件、画界面。深查把目标切成块，每块交给一个 AI 后端（Claude Code、Codex 或自配的 OpenAI 兼容接口，都只读），按块缓存。

**技术栈：** Python ≥ 3.9（系统自带的 3.9.6 要能跑）、`lizard` 1.26（跨语言度量，已实测 Python/TypeScript/Go 可用；它和依赖的 `pygments`、`pathspec` 都是纯 Python）、标准库的 `json`/`urllib`、pytest、`uv`（只在开发时用）；TypeScript、VS Code 扩展 API（`engines.vscode` `^1.85.0`）、esbuild、vitest、`@vscode/vsce`。

**设计文档：** `docs/superpowers/specs/2026-12-19-code-analyze-design.md`。界面小样源文件：`docs/superpowers/mockups/2026-12-19-sidebar.dc.html`，界面文字逐字照抄小样。

## Global Constraints

- **只读。** 深查不得改动被检查项目里 `.code-analyze/` 以外的任何文件。后端只开放读文件和搜索工具。
- **仓库公开。** 客户名、单号、样本项目的名字、路径、文件名、函数名、代码，一律不进本仓库。真实事故材料放在 `~/code-analyze-private/`。
- **在样本项目上跑任何命令，一律加 `--state-dir` 指到项目外**，不在样本项目里留下任何文件；取旧代码用 `git archive` 导出到临时目录，不切分支、不动工作区。
- **通用。** 代码和知识库里不出现具体业务名；不写死 Python；样例集必须有 TypeScript。
- **大模型不打分。** 所有分数只由固定规则计算。
- **自动化测试不调真实大模型。** 调真实大模型的脚本都在 `evals/` 下，必须带 `--yes` 才跑；不带时只打印要调多少次然后退出。跑之前先向用户报次数，用户点头再跑。
- **本机只跑和改动相关的测试。** 不启动带界面的 VS Code 做自动化测试，不在本机开浏览器。
- **界面、报告、命令行输出一律中文。**
- **引擎运行时只依赖 `lizard`**（连带 `pygments`、`pathspec`），三个库随扩展一起带。扩展运行时零 npm 依赖。配置、清单、忽略记录、状态一律用 JSON，不引入 YAML 库。
- **兼容 Python 3.9。** 每个模块第一行 `from __future__ import annotations`；不用 `match`、不在运行时求值 `X | Y`。任务 18 用 `/usr/bin/python3` 跑一遍引擎测试。
- **密钥不落盘。** 自配接口的密钥只从环境变量 `CODE_ANALYZE_API_KEY` 读；不写进任何文件，不出现在命令行参数、事件、报错和日志里。
- **三种后端都只读。** 不管哪种，都不给写文件和执行命令的能力。
- **提交只点名本任务的文件。** 推送、合并每次要用户当次同意。
- **真实后端的通过线只对 Claude Code 验证**；Codex 和自配接口只做跑通检查。
- 测试命令：引擎 `uv run pytest tests/<文件> -q`；扩展在 `extension/` 下 `npx vitest run <文件>`。

## Review Focus

设计文档没写、但使用者很可能碰到的五种情况。每条的测试已放进对应任务。

1. **大模型的输出或文件名里带 HTML、脚本、Markdown 链接**（标题里有 `<img onerror=…>` 或 `[点我](command:…)`）→ 侧边栏和悬浮说明都必须当文字显示，不执行、不变成可点的链接。任务 15：`render escapes model text`、`hover escapes markdown and command links`。
2. **目录不是 git 仓库、没装 git、浅克隆** → 体检照常出健康分，「修改次数」为空并说明原因，不报错。任务 3：`test_churn_none_without_git`；任务 11：`test_scan_without_git`。
3. **二进制文件、非 UTF-8 文件、压缩成一行的脚本、空文件** → 跳过或容错，体检不崩。任务 2：`test_skips_binary_minified_and_survives_bad_encoding`。
4. **后端返回的不是 JSON、超时、中途被杀、没装 Claude Code** → 给出明确的中文原因；已查完的块保留；连续两块失败就停，不把整个文件一块块撞到底。任务 7：`test_timeout_keeps_done_chunks`、`test_two_failures_in_a_row_stop`。
5. **目标路径带空格或中文、是符号链接、指到项目外** → 前两种正常处理，后两种拒绝并说明。任务 2：`test_resolve_target_rejects_outside_root`、`test_paths_with_space_and_cjk`。

---

## 文件结构

```
pyproject.toml                     包 code-analyze，命令 code-analyze
src/code_analyze/
  cli.py          命令行入口
  config.py       读 .code-analyze/config.json
  files.py        列源文件、解析目标
  metrics.py      lizard 度量、重复、修改次数
  health.py       健康分、等级、热点
  knowledge.py    读清单和病例
  knowledge/checklist.json   19 条缺口清单
  knowledge/prompt_deep.md   深查提示模板
  backend/__init__.py        后端协议
  backend/claude_code.py     Claude Code 无界面后端
  backend/codex.py           Codex 无界面后端
  backend/api.py             OpenAI 兼容接口后端（自带读文件、搜索两个工具）
  backend/select.py          检测本机有哪些后端、按设置选一个
  __main__.py                让 python -m code_analyze 能跑
  chunks.py       切块、估算
  validate.py     发现校验、指纹、去重
  deep.py         深查编排、缓存、状态
  scoring.py      三层评分、封顶、总分、过期
  ignore.py       忽略记录
  report.py       组装并写结果文件
  skillgen.py     生成设计阶段技能
tests/            与上面一一对应的 test_*.py，外加 fakes.py
samples/<编号>/   bad.py good.py（5 条另有 bad.ts good.ts）
evals/            replay.py run_samples.py run_skill_check.py check_leak.py
extension/        package.json src/{extension,engine,python,ai,viewModel,render,controller,sidebarView,editorLink}.ts test/
extension/engine/ 打包时生成：code_analyze 源码 + vendor/（lizard、pygments、pathspec），不提交
README.md
```

---

## 阶段 A：深查内核和小验证

### Task 1: 工程骨架和缺口清单

**Files:**
- Create: `pyproject.toml`, `src/code_analyze/__init__.py`, `src/code_analyze/__main__.py`, `src/code_analyze/knowledge.py`, `src/code_analyze/knowledge/checklist.json`, `.gitignore`
- Test: `tests/test_knowledge.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Item:
      id: str            # "I1".."I4" "G1".."G8" "A1".."A7"
      layer: str         # "impl" | "guard" | "alert"
      name: str          # 短名，如「批量没有熔断」
      pattern: str       # 一句话模式
      look_for: list[str]       # 怎么认出来
      not_a_problem: list[str]  # 什么情况不算
      severity: str      # 缺省严重程度 "high"|"medium"|"low"
      system_level: bool # 只在目标里有对应代码时才报（A2 A6 A7）
      case: str          # 脱敏病例
  def load_checklist() -> list[Item]
  def checklist_version(items: list[Item]) -> str   # 规范化后 sha1 前 12 位
  LAYER_CN = {"impl": "实现", "guard": "防护", "alert": "告警"}
  ```

- [ ] **Step 1: 写失败测试**

```python
def test_checklist_shape():
    items = load_checklist()
    ids = [i.id for i in items]
    assert len(ids) == 19 == len(set(ids))
    assert [sum(i.id[0] == p for i in items) for p in "IGA"] == [4, 8, 7]
    for i in items:
        assert i.layer == {"I": "impl", "G": "guard", "A": "alert"}[i.id[0]]
        assert i.case and i.look_for and i.not_a_problem
    assert {i.id for i in items if i.system_level} == {"A2", "A6", "A7"}

def test_version_changes_with_content():
    items = load_checklist()
    assert checklist_version(items) == checklist_version(load_checklist())
    assert checklist_version(items[:-1]) != checklist_version(items)
```

- [ ] **Step 2: 跑测试确认失败** — `uv run pytest tests/test_knowledge.py -q`，预期 `ModuleNotFoundError`。
- [ ] **Step 3: 写 `pyproject.toml`**（`requires-python = ">=3.9"`，依赖只有 `lizard>=1.26`，`[project.scripts] code-analyze = "code_analyze.cli:main"`，`knowledge/` 作为包数据）和 `knowledge.py`。`load_checklist` 用相对包目录的路径读文件，这样不安装、直接用 `PYTHONPATH` 运行时也找得到。
- [ ] **Step 4: 写 `checklist.json`。** 19 条的编号、模式、病例照设计文档 6.2 的三张表逐条抄；每条补 2–4 条 `look_for` 和 1–3 条 `not_a_problem`。严重程度缺省值：G2 G3 G4 G5 A2 为 high；I1 I2 I4 G1 G6 G8 A1 A3 A4 A7 为 medium；I3 G7 A5 A6 为 low。
- [ ] **Step 5: 跑测试确认通过。**
- [ ] **Step 6: 提交** — `git add pyproject.toml .gitignore src/code_analyze/__init__.py src/code_analyze/__main__.py src/code_analyze/knowledge.py src/code_analyze/knowledge/checklist.json tests/test_knowledge.py`

### Task 2: 配置和文件清单

**Files:**
- Create: `src/code_analyze/config.py`, `src/code_analyze/files.py`
- Test: `tests/test_config.py`, `tests/test_files.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass
  class Config:
      exclude: list[str]            # 缺省 ["**/node_modules/**","**/.venv/**","**/dist/**","**/build/**","**/vendor/**","**/*.min.js"]
      max_file_bytes: int = 1_000_000
      max_line_chars: int = 5000    # 有一行超过它就当成生成文件，跳过
      churn_days: int = 90
      chunk_max_lines: int = 1200
      deep_timeout_s: int = 600
      alert_entrypoints: list[str] = field(default_factory=list)
      guard_helpers: list[str] = field(default_factory=list)
      health: dict = ...            # 阈值表，见任务 9
  class ConfigError(Exception): ...
  def load_config(state_dir: Path) -> Config     # 读 config.json；没有文件 → 缺省；有不认识的键、不是合法 JSON → ConfigError，信息里带键名或位置
  # 用哪个 AI 是每个人自己的设置，不放在这里（见任务 4D）

  @dataclass(frozen=True)
  class SourceFile:
      path: str      # 相对项目根，正斜杠
      abs: Path
      language: str  # lizard 的语言名
      lines: int
      digest: str    # 整个文件内容的 sha256
  class TargetError(Exception): ...
  def list_source_files(root: Path, cfg: Config) -> list[SourceFile]            # 按 path 排序
  def resolve_target(root: Path, target: str, cfg: Config) -> list[SourceFile]  # 文件或目录
  ```
- 规则：是 git 仓库时用 `git ls-files -co --exclude-standard`，否则遍历目录并跳过以点开头的目录；只留 lizard 认得扩展名的文件；跳过符号链接、前 8KB 含 NUL 的、超过 `max_file_bytes` 的、有超长行的；读文本用 `errors="replace"`。

- [ ] **Step 1: 写失败测试**

```python
def test_skips_binary_minified_and_survives_bad_encoding(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "bin.py").write_bytes(b"\x00\x01\x02")
    (tmp_path / "min.js").write_text("a=1;" * 3000)
    (tmp_path / "latin.py").write_bytes("s = 'caf\xe9'\n".encode("latin-1"))
    (tmp_path / "empty.py").write_text("")
    paths = [f.path for f in list_source_files(tmp_path, Config())]
    assert paths == ["a.py", "empty.py", "latin.py"]

def test_paths_with_space_and_cjk(tmp_path):
    d = tmp_path / "我的 模块"; d.mkdir(); (d / "b.py").write_text("y = 2\n")
    assert [f.path for f in resolve_target(tmp_path, "我的 模块", Config())] == ["我的 模块/b.py"]

def test_resolve_target_rejects_outside_root(tmp_path):
    with pytest.raises(TargetError): resolve_target(tmp_path, "../x.py", Config())
    with pytest.raises(TargetError): resolve_target(tmp_path, "nope.py", Config())

def test_unknown_config_key(tmp_path):
    (tmp_path / "config.json").write_text('{"chunk_max_line": 9}')
    with pytest.raises(ConfigError, match="chunk_max_line"): load_config(tmp_path)
```

- [ ] **Step 2: 跑测试确认失败。**
- [ ] **Step 3: 实现 `config.py`、`files.py`。**
- [ ] **Step 4: 跑测试确认通过。**
- [ ] **Step 5: 提交。**

### Task 3: 度量（复杂度、重复、修改次数）

**Files:**
- Create: `src/code_analyze/metrics.py`
- Test: `tests/test_metrics.py`

**Interfaces:**
- Consumes: `SourceFile`、`Config`
- Produces:
  ```python
  @dataclass(frozen=True)
  class Func: name: str; start: int; end: int; ccn: int; nloc: int; nesting: int
  @dataclass(frozen=True)
  class FileMetrics:
      path: str; lines: int; funcs: tuple[Func, ...]
      max_ccn: int; max_func_lines: int; max_nesting: int
      dup_ratio: float          # 0..1
      churn: int | None         # 没有 git 时为 None
  def measure_file(sf: SourceFile) -> tuple[Func, ...]
  def duplicate_ratios(files: list[SourceFile], window: int = 6) -> dict[str, float]
  def churn_counts(root: Path, days: int) -> dict[str, int] | None
  def measure_repo(root: Path, files: list[SourceFile], cfg: Config, cache_file: Path | None = None) -> list[FileMetrics]
  ```
- `measure_file`：`lizard.analyze_file.analyze_source_code(path, text)`，加载 `ns` 扩展取嵌套深度（`max_nested_structures`）。
- `duplicate_ratios`：每个文件去掉空行和不足 3 个非空白字符的行，行内空白归一；取连续 `window` 行算哈希；某个哈希在全仓出现两次以上，这个窗口里的行算重复行；比例 = 重复行数 ÷ 有效行数。
- `churn_counts`：`git log --since=<days>.days --name-only --format=`，数每个文件出现的次数；不是 git 仓库或没有 git 命令返回 `None`。
- `measure_repo`：`cache_file` 按 `digest` 缓存每个文件的 `funcs`，没改过的文件不重算。

- [ ] **Step 1: 写失败测试**

```python
PY = '''import requests
def fetch(order, retries=3):
    for i in range(retries):
        try:
            if order.ok:
                if order.route:
                    for leg in order.legs:
                        if leg.active:
                            return requests.get(leg.url).json()
        except Exception:
            pass
    return None
'''
TS = '''export function shouldPush(kind: string, n: number): boolean {
  if (kind === "A" || kind === "B") {
    for (let i = 0; i < n; i++) { if (i % 2) { return false; } }
  }
  return true;
}
'''
def test_python_and_typescript(tmp_path):
    f = measure_file(make_sf(tmp_path, "a.py", PY))[0]
    assert (f.name, f.start, f.end, f.ccn, f.nesting) == ("fetch", 2, 12, 7, 6)
    g = measure_file(make_sf(tmp_path, "b.ts", TS))[0]
    assert (g.name, g.ccn) == ("shouldPush", 5)

def test_duplicates_are_symmetric_and_deterministic(tmp_path):
    block = "".join(f"total_{i} = compute(i, {i})\n" for i in range(8))
    a = make_sf(tmp_path, "a.py", block + "x = 1\n"); b = make_sf(tmp_path, "b.py", "y = 2\n" + block)
    c = make_sf(tmp_path, "c.py", "z = 3\nw = 4\n")
    r = duplicate_ratios([a, b, c])
    assert r["a.py"] > 0.8 and r["b.py"] > 0.8 and r["c.py"] == 0
    assert r == duplicate_ratios([c, b, a])

def test_churn_counts_commits(git_repo):          # fixture：a.py 提交 3 次，b.py 1 次
    assert churn_counts(git_repo, 90) == {"a.py": 3, "b.py": 1}

def test_churn_none_without_git(tmp_path):
    assert churn_counts(tmp_path, 90) is None
```

- [ ] **Step 2: 跑测试确认失败。**
- [ ] **Step 3: 实现 `metrics.py`。**
- [ ] **Step 4: 跑测试确认通过。**
- [ ] **Step 5: 提交。**

### Task 4: 后端协议和 Claude Code 后端（只读）

**Files:**
- Create: `src/code_analyze/backend/__init__.py`, `src/code_analyze/backend/claude_code.py`, `tests/fakes.py`, `tests/fixtures/claude_envelope.json`
- Test: `tests/test_backend.py`

**Interfaces:**
- Produces:
  ```python
  class BackendError(Exception):
      kind: str   # "not_found" | "timeout" | "bad_output" | "failed"
  class Backend(Protocol):
      id: str     # 如 "claude-code:<型号或 default>"，进缓存键
      def available(self) -> bool
      def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict
  class ClaudeCodeBackend:
      def __init__(self, binary: str = "claude", model: str | None = None)
      def build_argv(self, schema: dict) -> list[str]
      @staticmethod
      def parse_envelope(stdout: str) -> dict    # 取出符合 schema 的那部分
  # tests/fakes.py
  class FakeBackend:  # replies: list[dict | BackendError]，按调用顺序返回；calls 记录每次的 prompt
  ```
- 提示词从标准输入传，不放进命令行参数。
- `build_argv` 必须含 `-p`、`--output-format json`、`--json-schema <schema>`、`--tools` 且只列 `Read` `Grep` `Glob`、`--strict-mcp-config`、`--no-session-persistence`；有型号时加 `--model`。

- [ ] **Step 1: 写失败测试**

```python
def test_argv_is_read_only():
    argv = ClaudeCodeBackend().build_argv({"type": "object"})
    tools = argv[argv.index("--tools") + 1 :][:3]
    assert sorted(tools) == ["Glob", "Grep", "Read"]
    assert not {"Bash", "Edit", "Write"} & set(argv)
    assert "--no-session-persistence" in argv and "--strict-mcp-config" in argv

def test_not_found():
    b = ClaudeCodeBackend(binary="definitely-not-a-binary")
    assert b.available() is False
    with pytest.raises(BackendError) as e:
        b.analyze(prompt="x", schema={}, cwd=Path("."), timeout_s=5)
    assert e.value.kind == "not_found"

def test_timeout_and_bad_output(tmp_path):
    slow = script(tmp_path, "sleep 5"); junk = script(tmp_path, "echo not-json")
    assert kind_of(ClaudeCodeBackend(binary=slow), timeout_s=1) == "timeout"
    assert kind_of(ClaudeCodeBackend(binary=junk), timeout_s=5) == "bad_output"

def test_parse_real_envelope():
    out = ClaudeCodeBackend.parse_envelope(Path("tests/fixtures/claude_envelope.json").read_text())
    assert out == {"findings": []}
```

- [ ] **Step 2: 跑测试确认失败。**
- [ ] **Step 3: 实测一次真实调用（▲ 先报账：Claude Code 和 Codex 各 1 次，目标是一个 10 行的临时文件，用量极小；Codex 那次归任务 4B 用）。** 在临时目录里用 `build_argv` 的参数跑一次 `claude -p`，确认三件事并记进提交说明：① 输出信封里结构化结果在哪个字段；② 只读工具限制生效（让它尝试写文件，应当失败）；③ `--setting-sources` 能不能让使用者的插件、钩子和项目的 `CLAUDE.md` 不参与，能就加进 `build_argv`，不能就在 README 记为已知局限。把信封去掉会话编号后存成 `tests/fixtures/claude_envelope.json`。
- [ ] **Step 4: 实现后端和 `parse_envelope`。**
- [ ] **Step 5: 跑测试确认通过。**
- [ ] **Step 6: 提交。**

### Task 4B: Codex 后端（只读）

**Files:**
- Create: `src/code_analyze/backend/codex.py`, `tests/fixtures/codex_last_message.json`
- Test: `tests/test_backend_codex.py`

**Interfaces:**
- Consumes: `Backend`、`BackendError`
- Produces:
  ```python
  class CodexBackend:
      id: str                                   # "codex:<型号或 default>"
      def __init__(self, binary: str = "codex", model: str | None = None)
      def build_argv(self, schema_file: Path, out_file: Path, cwd: Path) -> list[str]
      def available(self) -> bool
      def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict
  ```
- `build_argv` 必须含 `exec`、`--sandbox read-only`、`--output-schema <schema_file>`、`--output-last-message <out_file>`、`--cd <cwd>`、`--skip-git-repo-check`、`--ephemeral`；有型号时加 `--model`。提示词从标准输入传。schema 和输出文件放在系统临时目录，用完删掉，不放在被检查的项目里。

- [ ] **Step 1: 写失败测试**

```python
def test_argv_is_read_only(tmp_path):
    argv = CodexBackend().build_argv(tmp_path / "s.json", tmp_path / "o.json", tmp_path)
    assert argv[argv.index("--sandbox") + 1] == "read-only"
    assert "--ephemeral" in argv and "--skip-git-repo-check" in argv
    assert not {"workspace-write", "danger-full-access", "--full-auto"} & set(argv)

def test_not_found_timeout_bad_output(tmp_path):
    assert CodexBackend(binary="definitely-not-a-binary").available() is False
    assert kind_of(CodexBackend(binary=script(tmp_path, "sleep 5")), timeout_s=1) == "timeout"
    assert kind_of(CodexBackend(binary=script(tmp_path, "true")), timeout_s=5) == "bad_output"     # 没写输出文件

def test_reads_last_message(tmp_path):
    fake = script(tmp_path, 'cp tests/fixtures/codex_last_message.json "$OUT"')      # 假命令把固定结果写到 -o 指的文件
    assert CodexBackend(binary=fake).analyze(prompt="x", schema={}, cwd=tmp_path, timeout_s=5) == {"findings": []}

def test_temp_files_are_not_left_in_project(tmp_path):
    before = snapshot(tmp_path); run_fake_codex(cwd=tmp_path); assert snapshot(tmp_path) == before
```

- [ ] **Step 2: 确认失败。**
- [ ] **Step 3: 用任务 4 Step 3 报过账的那 1 次 Codex 调用实测**：确认只读沙箱生效（让它尝试写文件应当失败）、`--output-schema` 的结果确实写到 `-o` 指的文件里，把结果存成 `tests/fixtures/codex_last_message.json`。
- [ ] **Step 4–6: 实现 → 确认通过 → 提交。**

### Task 4C: 自配接口后端（OpenAI 兼容格式，自带只读工具）

**Files:**
- Create: `src/code_analyze/backend/api.py`
- Test: `tests/test_backend_api.py`

**Interfaces:**
- Consumes: `Backend`、`BackendError`
- Produces:
  ```python
  class ApiBackend:
      id: str                         # "api:<主机名>:<型号>"，不含密钥
      def __init__(self, base_url: str, model: str, api_key: str, max_turns: int = 12)
      def available(self) -> bool     # base_url、model、api_key 都非空
      def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict
  def tool_read_file(root: Path, path: str, start: int = 1, end: int | None = None) -> str   # 最多返回 400 行
  def tool_search(root: Path, pattern: str, glob: str = "**/*") -> str                        # 正则，最多 50 条 "路径:行号:内容"
  def extract_json(text: str) -> dict                                                          # 从回答里取出第一个完整的 JSON 对象
  ```
- 用标准库 `urllib` 调 `POST {base_url}/chat/completions`，请求头 `Authorization: Bearer <key>`。带 `tools`（`read_file`、`search`）循环：模型要调工具就在本地执行、把结果回给它，直到它给出最终回答或到 `max_turns`。最终回答用 `extract_json` 取出，再交给上层校验。
- 两个工具只能读项目内的文件：路径解析后不在 `root` 下的、是符号链接指到外面的，一律返回「不允许读项目外的文件」这句话，不抛异常。
- 报错信息里的地址只保留主机名；任何地方都不出现密钥。HTTP 401/403 → `BackendError("failed")`，信息「接口拒绝了密钥」；超时 → `timeout`；回答里取不出 JSON 或到了 `max_turns` → `bad_output`。

- [ ] **Step 1: 写失败测试**（用标准库 `http.server` 起一个本机假接口）

```python
def test_tool_loop_then_answer(fake_api, project_root):
    fake_api.script([tool_call("read_file", path="a.py"), answer('{"findings": []}')])
    be = ApiBackend(fake_api.url, "m", "sk-secret")
    assert be.analyze(prompt="x", schema={}, cwd=project_root, timeout_s=5) == {"findings": []}
    assert "x = 1" in fake_api.requests[1]["messages"][-1]["content"]          # 工具结果回给了模型
    assert fake_api.requests[0]["headers"]["authorization"] == "Bearer sk-secret"

def test_tools_refuse_outside_root(tmp_path):
    (tmp_path / "p").mkdir(); (tmp_path / "secret.txt").write_text("k")
    (tmp_path / "p" / "link").symlink_to(tmp_path / "secret.txt")
    for path in ("../secret.txt", "/etc/passwd", "link"):
        assert "不允许" in tool_read_file(tmp_path / "p", path)

def test_key_never_leaks(fake_api, project_root, capsys):
    fake_api.script([status(401)])
    be = ApiBackend(fake_api.url, "m", "sk-secret")
    with pytest.raises(BackendError) as e: be.analyze(prompt="x", schema={}, cwd=project_root, timeout_s=5)
    assert "sk-secret" not in str(e.value) + be.id + capsys.readouterr().out + capsys.readouterr().err

def test_max_turns_and_garbage(fake_api, project_root):
    fake_api.script([tool_call("search", pattern="x")] * 20)
    assert kind_of(ApiBackend(fake_api.url, "m", "k", max_turns=3), cwd=project_root) == "bad_output"
    fake_api.script([answer("我觉得没问题")]); assert kind_of(ApiBackend(fake_api.url, "m", "k"), cwd=project_root) == "bad_output"

def test_extract_json_from_fenced_answer():
    assert extract_json('好的：\n```json\n{"findings": []}\n```') == {"findings": []}
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 4D: 检测本机后端并选一个

**Files:**
- Create: `src/code_analyze/backend/select.py`
- Test: `tests/test_backend_select.py`

**Interfaces:**
- Consumes: 三个后端
- Produces:
  ```python
  @dataclass(frozen=True)
  class BackendInfo: id: str; found: bool; version: str     # id: "claude-code" | "codex" | "api"；api 的 found 表示三项都配了
  def detect(env: dict[str, str]) -> list[BackendInfo]       # 固定顺序 claude-code、codex、api
  def pick(choice: str, env: dict[str, str]) -> Backend      # choice: "auto" | "claude-code" | "codex" | "api"
  class NoBackend(Exception): ...                            # 信息是给人看的中文
  ```
- 环境变量：`CODE_ANALYZE_BACKEND`（缺省 `auto`）、`CODE_ANALYZE_MODEL`、`CODE_ANALYZE_API_BASE_URL`、`CODE_ANALYZE_API_KEY`、`CODE_ANALYZE_CLAUDE_BIN`、`CODE_ANALYZE_CODEX_BIN`。
- 检测只做两件事：命令在不在 `PATH` 上、`--version` 能不能跑出来（各限 5 秒）。不读、不改这两个工具的登录信息和配置。
- `auto` 的顺序：Claude Code → Codex → 自配接口。指名的那个不可用时抛 `NoBackend`，不悄悄换成别的。

- [ ] **Step 1: 写失败测试**

```python
def test_detect_order_and_versions(fake_bins):                 # fake_bins：PATH 上放假的 claude、codex
    infos = detect(fake_bins.env)
    assert [(i.id, i.found) for i in infos] == [("claude-code", True), ("codex", True), ("api", False)]

def test_auto_prefers_claude_then_codex_then_api(fake_bins):
    assert pick("auto", fake_bins.env).id.startswith("claude-code")
    assert pick("auto", fake_bins.without("claude")).id.startswith("codex")
    env = {**fake_bins.without("claude", "codex"), "CODE_ANALYZE_API_BASE_URL": "http://h/v1", "CODE_ANALYZE_MODEL": "m", "CODE_ANALYZE_API_KEY": "k"}
    assert pick("auto", env).id == "api:h:m"

def test_named_choice_never_falls_back(fake_bins):
    with pytest.raises(NoBackend, match="Codex"): pick("codex", fake_bins.without("codex"))

def test_nothing_available(fake_bins):
    with pytest.raises(NoBackend): pick("auto", fake_bins.without("claude", "codex"))

def test_hanging_version_check_is_cut_off(tmp_path):
    env = {"PATH": str(bin_dir(tmp_path, claude="sleep 60"))}
    assert detect(env)[0].found is False                       # 5 秒内返回，测试里把上限调成 1 秒
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 5: 切块和估算

**Files:**
- Create: `src/code_analyze/chunks.py`
- Test: `tests/test_chunks.py`

**Interfaces:**
- Consumes: `SourceFile`、`Func`
- Produces:
  ```python
  @dataclass(frozen=True)
  class Chunk: file: str; start: int; end: int; digest: str   # digest = 这一段文本的 sha256
  def make_chunks(sf: SourceFile, funcs: tuple[Func, ...], max_lines: int) -> list[Chunk]
  def estimate(chunks: list[Chunk], cached: set[str]) -> dict
      # {"lines": 总行数, "chunks": 块数, "cached_chunks": 已缓存块数, "minutes": 向上取整(未缓存行数 / 600)}
  ```
- 规则：文件不超过 `max_lines` 就是一块；超过时在函数边界上贪心切，不从函数中间切；单个函数自己就超过 `max_lines` 时，按 `max_lines` 硬切。所有块首尾相接，正好覆盖第 1 行到最后一行。

- [ ] **Step 1: 写失败测试**

```python
def test_small_file_is_one_chunk():
    assert [(c.start, c.end) for c in make_chunks(sf(lines=300), (), 1200)] == [(1, 300)]

def test_cuts_on_function_boundaries():
    funcs = tuple(Func(f"f{i}", i * 500 + 1, i * 500 + 500, 1, 500, 0) for i in range(6))   # 3000 行
    cs = make_chunks(sf(lines=3000), funcs, 1200)
    assert [(c.start, c.end) for c in cs] == [(1, 1000), (1001, 2000), (2001, 3000)]

def test_huge_function_is_hard_cut_and_everything_is_covered():
    cs = make_chunks(sf(lines=2600), (Func("big", 1, 2600, 1, 2600, 0),), 1200)
    assert cs[0].start == 1 and cs[-1].end == 2600
    assert all(a.end + 1 == b.start for a, b in zip(cs, cs[1:]))
    assert max(c.end - c.start + 1 for c in cs) <= 1200

def test_estimate():
    cs = make_chunks(sf(lines=3000), (), 1200)
    assert estimate(cs, {cs[0].digest}) == {"lines": 3000, "chunks": 3, "cached_chunks": 1, "minutes": 3}
    assert estimate(cs, {c.digest for c in cs})["minutes"] == 0
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 6: 发现的校验、指纹、去重

**Files:**
- Create: `src/code_analyze/validate.py`
- Test: `tests/test_validate.py`

**Interfaces:**
- Consumes: `Item`、`Chunk`、`Func`
- Produces:
  ```python
  @dataclass
  class Finding:
      fingerprint: str; item: str; layer: str; severity: str
      file: str; line: int; function: str; quote: str
      title: str; how: str; first_seen_by: str; fix: str; case: str
      status: str = "active"     # "active" | "stale" | "recheck"
  FINDINGS_SCHEMA: dict   # {"findings":[{item,severity,file,line,quote,title,how,first_seen_by,fix}]}，全部必填
  def locate_quote(lines: list[str], quote: str, near: int, lo: int, hi: int) -> int | None
  def fingerprint(item: str, file: str, function: str) -> str     # sha1(f"{item}|{file}|{function}") 前 12 位
  def validate(raw: list[dict], chunk: Chunk, lines: list[str], funcs: tuple[Func, ...], items: dict[str, Item]) -> tuple[list[Finding], int]
  def dedupe(findings: list[Finding]) -> list[Finding]
  ```
- `locate_quote`：空白归一后，用引用的第一行非空文字去比；`near` 前后 5 行内有就返回那一行；否则在 `[lo, hi]` 里恰好出现一次也算；其余返回 `None`。
- `validate` 丢弃：清单里没有的编号、`severity` 不是 high/medium/low、`first_seen_by` 不是 system/internal/customer、`file` 不是这一块的文件、引用为空或定位不到、定位到的行不在块的范围里。返回（留下的，丢弃的条数）。`function` 取包住那一行的函数名，没有就是 `<module>`；`layer`、`case` 从清单条目取。
- `dedupe`：指纹相同的只留一条，优先严重程度高的，其次行号小的。

- [ ] **Step 1: 写失败测试**

```python
LINES = ["for order in orders:", "    try:", "        charge(order)", "    except ChargeError as e:",
         "        order.mark_failed(str(e))", "        continue"]
RAW = dict(item="G3", severity="high", file="b.py", line=5, quote="order.mark_failed(str(e))",
           title="t", how="h", first_seen_by="customer", fix="f")

def test_keeps_valid_and_fills_from_checklist():
    kept, dropped = validate([RAW], chunk("b.py", 1, 6), LINES, (Func("run", 1, 6, 3, 6, 2),), ITEMS)
    assert dropped == 0 and (kept[0].layer, kept[0].function, kept[0].line) == ("guard", "run", 5)
    assert kept[0].case == ITEMS["G3"].case and kept[0].fingerprint == fingerprint("G3", "b.py", "run")

def test_wrong_line_is_relocated_when_quote_is_unique():
    kept, _ = validate([{**RAW, "line": 1}], chunk("b.py", 1, 6), LINES, (), ITEMS)
    assert kept[0].line == 5

@pytest.mark.parametrize("patch", [{"quote": "does_not_exist()"}, {"item": "Z9"}, {"severity": "critical"},
                                   {"first_seen_by": "nobody"}, {"file": "other.py"}, {"quote": ""}])
def test_drops_invalid(patch):
    assert validate([{**RAW, **patch}], chunk("b.py", 1, 6), LINES, (), ITEMS) == ([], 1)

def test_fingerprint_survives_line_shift():
    a, _ = validate([RAW], chunk("b.py", 1, 6), LINES, (Func("run", 1, 6, 3, 6, 2),), ITEMS)
    b, _ = validate([{**RAW, "line": 8}], chunk("b.py", 1, 9), ["", "", ""] + LINES, (Func("run", 4, 9, 3, 6, 2),), ITEMS)
    assert a[0].fingerprint == b[0].fingerprint

def test_dedupe_keeps_highest_severity():
    lo, hi = finding(severity="low", line=3), finding(severity="high", line=9)
    assert dedupe([lo, hi]) == [hi]
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 7: 深查编排（提示、缓存、进度、停止）

**Files:**
- Create: `src/code_analyze/deep.py`, `src/code_analyze/knowledge/prompt_deep.md`
- Test: `tests/test_deep.py`

**Interfaces:**
- Consumes: 任务 1–6 的全部
- Produces:
  ```python
  @dataclass
  class FileDeep:
      path: str; status: str          # "checked" | "partial"
      digest: str; commit: str | None; checked_at: str
      backend: str                    # 是哪个后端查的，如 "claude-code:default"
      covered: list[tuple[int, int]]; uncovered: list[tuple[int, int]]
      findings: list[Finding]; dropped: int
  class DeepStore:
      def __init__(self, state_dir: Path)      # 块缓存在 cache/chunks/<key>.json，文件状态在 state.json
      def chunk_key(self, chunk: Chunk, checklist_ver: str, backend_id: str, declarations: list[str]) -> str
      def cached_digests(self, chunks, checklist_ver, backend_id, declarations) -> set[str]
      def load_state(self) -> dict[str, FileDeep]
      def save_file(self, fd: FileDeep) -> None
  def build_prompt(items: list[Item], chunk: Chunk, cfg: Config) -> str
  def run_deep(root: Path, targets: list[SourceFile], *, backend: Backend, items: list[Item], cfg: Config,
               store: DeepStore, force: bool = False, on_event=None, should_stop=None) -> list[FileDeep]
  ```
- 事件（字典）：`{"event":"start","chunks":N,"cached":k}`、`{"event":"chunk","file":p,"done":i,"total":N,"findings":n,"cached":bool}`、`{"event":"error","kind":k,"message":中文}`、`{"event":"file","path":p,"status":s}`。
- 行为：块命中缓存且没有 `force` 就不调后端；每块之间问一次 `should_stop()`，为真就把剩下的块记为没查；某块 `timeout` 或 `bad_output` → 这块记为没查、发 `error` 事件、接着查下一块；连续两块失败 → 停下，剩下的记为没查；`not_found` → 直接抛出。有没查的范围，文件状态就是 `partial`。
- 提示模板必须写明：只对 `<file>` 第 `<start>`–`<end>` 行出发现；可以读项目别处来判断；每条必须引用原文；系统层面的条目只在范围里有对应代码时才报；`not_a_problem` 列的情况不报；把配置里的 `alert_entrypoints`、`guard_helpers` 告诉它。

- [ ] **Step 1: 写失败测试**

```python
def test_cache_hit_makes_no_call(project):
    be = FakeBackend([{"findings": [RAW]}])
    run_deep(**project, backend=be); run_deep(**project, backend=be)
    assert len(be.calls) == 1

def test_force_calls_again(project):
    be = FakeBackend([{"findings": []}, {"findings": []}])
    run_deep(**project, backend=be); run_deep(**project, backend=be, force=True)
    assert len(be.calls) == 2

def test_stop_between_chunks_gives_partial(big_project):          # 3 块
    be = FakeBackend([{"findings": []}] * 3); n = iter([False, True])
    fd, = run_deep(**big_project, backend=be, should_stop=lambda: next(n, True))
    assert fd.status == "partial" and fd.covered == [(1, 1000)] and fd.uncovered == [(1001, 3000)]

def test_timeout_keeps_done_chunks(big_project):
    be = FakeBackend([{"findings": [RAW_IN_CHUNK1]}, BackendError("timeout"), {"findings": []}])
    fd, = run_deep(**big_project, backend=be)
    assert fd.status == "partial" and fd.uncovered == [(1001, 2000)] and len(fd.findings) == 1

def test_two_failures_in_a_row_stop(big_project):
    be = FakeBackend([BackendError("timeout"), BackendError("bad_output"), {"findings": []}])
    fd, = run_deep(**big_project, backend=be)
    assert len(be.calls) == 2 and fd.uncovered == [(1, 3000)]

def test_not_found_raises(project):
    with pytest.raises(BackendError): run_deep(**project, backend=FakeBackend([BackendError("not_found")]))

def test_project_untouched_outside_state_dir(project):
    before = snapshot(project["root"])
    run_deep(**project, backend=FakeBackend([{"findings": [RAW]}]))
    assert snapshot(project["root"], skip=".code-analyze") == before

def test_prompt_names_range_and_declarations(project):
    p = build_prompt(ITEM_LIST, chunk("b.py", 1, 6), Config(alert_entrypoints=["notify.push"]))
    assert "b.py" in p and "第 1" in p and "notify.push" in p and "G3" in p
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 8: 历史回放工具和小验证闸门 ▲

**Files:**
- Create: `evals/replay.py`, `evals/check_leak.py`
- Test: `tests/test_replay.py`

**Interfaces:**
- Consumes: `run_deep`、`resolve_target`
- Produces：`evals/replay.py --incidents <yaml> [--only ID] [--runs 3] [--yes]`。事故文件在仓库外，每条：`id`、`repo`（本机路径）、`pre`（修复前提交）、`post`（修复提交）、`target`（模块目录或文件）、`item`（应对上的清单编号）、`changed_files`（修复提交改过的文件）。
  ```python
  def is_hit(findings: list[Finding], item: str, changed_files: list[str]) -> bool
  def passes(results: list[bool]) -> bool          # 最多 3 次里 2 次为真
  def export_commit(repo: Path, commit: str, dest: Path) -> None     # git archive | tar -x，不碰工作区
  def planned_calls(incidents, runs) -> int
  ```
- 输出只有一张表：事故编号、修复前点到没有、修复后还报不报。不打印任何代码和文件名。
- `evals/check_leak.py --terms <仓库外的词表文件>`：在 `src/`、`samples/`、`docs/`、`README.md` 里搜这些词，搜到就列出位置并以非零退出。

- [ ] **Step 1: 写失败测试**（用临时 git 仓库和 `FakeBackend`）

```python
def test_is_hit_needs_same_item_in_changed_file():
    f = finding(item="G3", file="pkg/batch.py")
    assert is_hit([f], "G3", ["pkg/batch.py"])
    assert not is_hit([f], "G2", ["pkg/batch.py"]) and not is_hit([f], "G3", ["pkg/other.py"])

def test_passes_two_of_three():
    assert passes([True, False, True]) and not passes([True, False, False])

def test_export_leaves_worktree_alone(git_repo, tmp_path):
    head = git_head(git_repo); status = git_status(git_repo)
    export_commit(git_repo, first_commit(git_repo), tmp_path / "out")
    assert (tmp_path / "out" / "a.py").exists() and git_head(git_repo) == head and git_status(git_repo) == status

def test_refuses_without_yes(capsys, incidents_file):
    assert main(["--incidents", str(incidents_file)]) == 0
    assert "6 次" in capsys.readouterr().out      # 1 起 × 修复前后 × 最多 3 次
```

- [ ] **Step 2–4: 确认失败 → 实现 → 确认通过。**
- [ ] **Step 5: 准备 3 起事故材料。** 只读翻两个样本项目的 git 历史（`git log`、`git show --stat`），为设计文档第 1 节表里的事故各找出修复提交，写成 `~/code-analyze-private/incidents.yaml`；同时把样本项目的名字、客户名、关键文件名写进 `~/code-analyze-private/terms.txt`。
- [ ] **Step 6: ▲ 报账。** 跑 `evals/replay.py --incidents … --only <3 个编号>` 不带 `--yes`，把它打印的调用次数和每个目标的行数、预计分钟数报给用户，等用户点头。
- [ ] **Step 7: 跑小验证。** 用 Claude Code 后端，带 `--yes --state-dir <临时目录>` 跑。通过线：3 起里修复前点到至少 2 起。
- [ ] **Step 8: ▲ 把结果表给用户。** 没过线就停在这里，回到设计，不做后面的任务。过线就继续。
- [ ] **Step 9: 提交**（只提交 `evals/replay.py`、`evals/check_leak.py`、`tests/test_replay.py`）。

---

## 阶段 B：整仓体检和结果文件

### Task 9: 健康分和热点

**Files:**
- Create: `src/code_analyze/health.py`
- Test: `tests/test_health.py`

**Interfaces:**
- Consumes: `FileMetrics`、`Config.health`
- Produces:
  ```python
  @dataclass(frozen=True)
  class Deduction: metric: str; value: float; threshold: float; points: int; where: str   # where：函数名或 ""
  def file_health(m: FileMetrics, th: dict) -> tuple[int, list[Deduction]]
  def grade(score: int) -> str                         # ≥80 清爽 / ≥60 还行 / ≥40 发臭 / 其余 屎山
  def repo_health(pairs: list[tuple[int, int]]) -> int # [(health, lines)]，按行数加权，四舍五入
  def hotspots(ms: list[FileMetrics], healths: dict[str, int], top: int = 10) -> list[str]
  ```
- 缺省阈值（每个指标只取命中的最高一档，文件分 = 100 − 各项扣分，最低 0）：

  | 指标 | 第一档 | 第二档 | 第三档 | 第四档 |
  |---|---|---|---|---|
  | 文件行数 | >500 扣 5 | >1000 扣 10 | >2000 扣 20 | >4000 扣 30 |
  | 最长函数行数 | >60 扣 5 | >120 扣 10 | >250 扣 20 | — |
  | 最高圈复杂度 | >10 扣 5 | >20 扣 10 | >40 扣 20 | — |
  | 最大嵌套 | >4 扣 5 | >6 扣 10 | — | — |
  | 重复比例 | >5% 扣 5 | >15% 扣 10 | >30% 扣 20 | — |
  | 又乱又常改 | 近 90 天改 >10 次，且（圈复杂度 >20 或行数 >1000）扣 10 | 改 >30 次且同样条件扣 20 | — | — |

- 热点排序值 = (100 − 健康分) × log2(1 + 修改次数)；没有 git 时用 100 − 健康分；并列按路径排。

- [ ] **Step 1: 写失败测试**

```python
def test_clean_file_is_100():
    assert file_health(fm(lines=120, max_func_lines=30, max_ccn=4, max_nesting=2, dup_ratio=0, churn=1), TH) == (100, [])

def test_worst_case_adds_up():
    score, ds = file_health(fm(lines=4820, max_func_lines=300, max_ccn=45, max_nesting=7, dup_ratio=0.2, churn=47), TH)
    assert score == 0          # 100 − 30 − 20 − 20 − 10 − 10 − 20 小于 0，取下限 0
    assert {d.metric for d in ds} == {"lines", "func_lines", "ccn", "nesting", "dup", "churn"}

def test_churn_none_skips_churn_rule():
    _, ds = file_health(fm(lines=1500, max_ccn=25, churn=None), TH)
    assert "churn" not in {d.metric for d in ds}

def test_grade_boundaries():
    assert [grade(v) for v in (80, 79, 60, 59, 40, 39)] == ["清爽", "还行", "还行", "发臭", "发臭", "屎山"]

def test_hotspots_rank_messy_and_busy_first():
    ms = [fm(path="calm.py", churn=0), fm(path="busy.py", churn=40), fm(path="mid.py", churn=5)]
    assert hotspots(ms, {"calm.py": 20, "busy.py": 30, "mid.py": 30})[:2] == ["busy.py", "mid.py"]
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 10: 三层评分、高危封顶、过期、忽略

**Files:**
- Create: `src/code_analyze/scoring.py`, `src/code_analyze/ignore.py`
- Test: `tests/test_scoring.py`, `tests/test_ignore.py`

**Interfaces:**
- Consumes: `Finding`、`FileDeep`
- Produces:
  ```python
  DEDUCT = {"high": 30, "medium": 12, "low": 4}; CAP = 59
  WEIGHTS = {"health": 0.4, "impl": 0.2, "guard": 0.2, "alert": 0.2}
  def file_layer_scores(findings: list[Finding]) -> dict[str, int]     # {"impl","guard","alert"}
  def repo_layer_scores(checked: list[tuple[int, list[Finding]]], total_lines: int) -> dict
      # checked：[(文件行数, 未忽略的发现)]；没有已查文件时三项为 None
      # 返回 {"impl","guard","alert","capped": [层名], "coverage": 0..1}
  def total_score(health: int, layers: dict) -> int | None
  def refresh(fd: FileDeep, text: str | None) -> FileDeep | None
      # 文件没了 → None；内容没变 → 原样；变了 → status="stale"，发现标 "stale"，引用在新内容里找不到的标 "recheck"
  # ignore.py —— <state_dir>/ignore.json，每条 {fingerprint, reason, item, file, at}；写的时候按 fingerprint 排序、缩进 2 格，方便看提交差异
  def load_ignores(state_dir: Path) -> dict[str, dict]
  def add_ignore(state_dir: Path, fingerprint: str, reason: str, item: str, file: str) -> None   # reason 去空白后为空 → ValueError
  def remove_ignore(state_dir: Path, fingerprint: str) -> bool
  ```

- [ ] **Step 1: 写失败测试**（数字与小样一致）

```python
BATCH = (1310, [f("G3", "high"), f("A1", "medium"), f("I1", "medium")])
SYNC  = (960,  [f("G2", "high"), f("G1", "medium"), f("G7", "low")])
ALERT = (410,  [f("A2", "high"), f("A5", "low")])

def test_matches_mockup_numbers():
    s = repo_layer_scores([BATCH, SYNC, ALERT], total_lines=14900)
    assert (s["impl"], s["guard"], s["alert"]) == (94, 59, 59)
    assert sorted(s["capped"]) == ["alert", "guard"] and round(s["coverage"], 2) == 0.18
    assert total_score(41, s) == 59

def test_no_cap_without_high():
    s = repo_layer_scores([(1000, [f("G1", "medium")])], 1000)
    assert s["guard"] == 88 and s["capped"] == []

def test_nothing_checked():
    s = repo_layer_scores([], 5000)
    assert s["impl"] is None and s["coverage"] == 0 and total_score(41, s) is None

def test_file_floor_is_zero():
    assert file_layer_scores([f("G3", "high")] * 5)["guard"] == 0

def test_refresh_marks_stale_and_recheck():
    fd = file_deep(text="a = 1\ncharge(order)\n", quotes=["charge(order)", "a = 1"])
    out = refresh(fd, "a = 1\n# changed\n")
    assert out.status == "stale" and [x.status for x in out.findings] == ["recheck", "stale"]
    assert refresh(fd, None) is None and refresh(fd, "a = 1\ncharge(order)\n") is fd

def test_ignore_needs_reason_and_round_trips(tmp_path):
    with pytest.raises(ValueError): add_ignore(tmp_path, "abc", "  ", "G3", "b.py")
    add_ignore(tmp_path, "abc", "上一层统一重试了", "G3", "b.py")
    assert load_ignores(tmp_path)["abc"]["reason"] == "上一层统一重试了"
    assert remove_ignore(tmp_path, "abc") and load_ignores(tmp_path) == {}
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 11: 结果文件和命令行

**Files:**
- Create: `src/code_analyze/report.py`, `src/code_analyze/cli.py`
- Test: `tests/test_report.py`, `tests/test_cli.py`

**Interfaces:**
- Consumes: 任务 1–10
- Produces：
  ```python
  SCHEMA = 1
  def build_report(root: Path, cfg, metrics, state: dict[str, FileDeep], ignores: dict) -> dict
  def write_report(state_dir: Path, report: dict) -> Path      # <state_dir>/report.json
  def main(argv: list[str] | None = None) -> int
  ```
- 结果文件的字段（扩展按这个读）：
  ```
  schema, engine_version, root, commit, generated_at, has_git
  totals {files, lines}
  scores {health, health_grade, impl, guard, alert, total, capped[], coverage}     # 没查的为 null
  files[] {path, language, lines, churn, health, grade, deductions[], deep: null | {status, backend, commit, checked_at, covered[], uncovered[], impl, guard, alert}}
  hotspots[]   路径，最多 10 个
  findings[] {fingerprint, item, item_name, layer, severity, file, line, function, quote, title, how, first_seen_by, fix, case, status}   # 已忽略的不在里面
  ignored_count, dropped
  gaps[] {layer, count, names[]}      # 按层汇总未忽略的发现，names 取清单条目的短名
  ```
- 命令（所有命令都接受 `--root PATH`（缺省当前目录）和 `--state-dir PATH`（缺省 `<root>/.code-analyze`））：
  - `scan`：度量 → 健康分 → 用现有深查状态刷新过期 → 写结果文件，打印一行中文摘要。退出码 0。
  - `deep TARGET… [--force] [--estimate] [--json-events]`：后端由任务 4D 的 `pick(环境变量 CODE_ANALYZE_BACKEND)` 决定。`--estimate` 只打印估算的 JSON（外加 `"backend"`：会用哪个后端的 id，都不可用时为 `null`）；否则跑深查，`--json-events` 时每个事件一行 JSON；收到 SIGINT/SIGTERM 就在当前块结束后停；结束后重写结果文件。退出码：0 全查完，4 有没查完的，3 没有可用的后端，2 目标不对。
  - `ignore FINGERPRINT --reason TEXT`、`unignore FINGERPRINT`：改忽略记录并重写结果文件。
  - `doctor --json`：`{"engine": 版本, "python": 版本, "git": bool, "backends": [{"id", "found", "version"}…], "selected": 会用哪个后端的 id 或 null}`。
  - `install-skill`：任务 12 加。
- 首次创建 `<state_dir>` 时在里面写一个 `.gitignore`，内容是 `cache/` 和 `report.json` 两行。`state.json`、`ignore.json`、`config.json` 可以提交，同事拉代码后不用自己深查也能看到结果。

- [ ] **Step 1: 写失败测试**

```python
def test_scan_is_deterministic(sample_repo, tmp_path):
    a = run_cli("scan", root=sample_repo, state=tmp_path / "s1"); b = run_cli("scan", root=sample_repo, state=tmp_path / "s2")
    assert strip_time(a.report) == strip_time(b.report) and a.report["schema"] == 1

def test_scan_without_git(tmp_path):
    (tmp_path / "p").mkdir(); (tmp_path / "p" / "a.py").write_text("x = 1\n")
    r = run_cli("scan", root=tmp_path / "p", state=tmp_path / "s").report
    assert r["has_git"] is False and r["files"][0]["churn"] is None and r["scores"]["health"] == 100
    assert r["scores"]["total"] is None and r["scores"]["guard"] is None

def test_state_dir_keeps_project_clean(sample_repo, tmp_path):
    before = snapshot(sample_repo); run_cli("scan", root=sample_repo, state=tmp_path / "s")
    assert snapshot(sample_repo) == before

def test_ignored_finding_leaves_report_and_score(deep_done, tmp_path):
    fp = deep_done.report["findings"][0]["fingerprint"]
    r = run_cli("ignore", fp, "--reason", "有意为之", root=deep_done.root, state=deep_done.state).report
    assert fp not in [x["fingerprint"] for x in r["findings"]] and r["ignored_count"] == 1

def test_deep_exit_codes(sample_repo, tmp_path, monkeypatch):
    assert run_cli("deep", "../x.py", root=sample_repo, state=tmp_path).code == 2
    assert run_cli("deep", "a.py", root=sample_repo, state=tmp_path, env={"PATH": "", "CODE_ANALYZE_BACKEND": "auto"}).code == 3

def test_estimate_prints_json(sample_repo, tmp_path):
    out = json.loads(run_cli("deep", "a.py", "--estimate", root=sample_repo, state=tmp_path).stdout)
    assert set(out) == {"lines", "chunks", "cached_chunks", "minutes", "backend"}

def test_key_not_in_any_output(sample_repo, tmp_path):
    env = {"PATH": "", "CODE_ANALYZE_BACKEND": "api", "CODE_ANALYZE_API_BASE_URL": "http://127.0.0.1:9/v1", "CODE_ANALYZE_MODEL": "m", "CODE_ANALYZE_API_KEY": "sk-secret"}
    r = run_cli("deep", "a.py", "--json-events", root=sample_repo, state=tmp_path, env=env)
    assert "sk-secret" not in r.stdout + r.stderr + all_text_under(tmp_path)

def test_gitignore_written(sample_repo, tmp_path):
    run_cli("scan", root=sample_repo, state=tmp_path / "s")
    assert (tmp_path / "s" / ".gitignore").read_text().split() == ["cache/", "report.json"]
```

- [ ] **Step 2–4: 确认失败 → 实现 → 确认通过。**
- [ ] **Step 5: 在两个样本项目上实测体检。** `code-analyze scan --root <样本项目> --state-dir <临时目录>` 各跑两次：两次分数一致；记录首次和第二次的耗时；人工看热点榜前 10 是否合理。把耗时和观察写进给用户的汇报，不写进仓库。
- [ ] **Step 6: 提交。**

---

## 阶段 C：设计阶段技能和验证

### Task 12: 生成设计阶段技能

**Files:**
- Create: `src/code_analyze/skillgen.py`
- Modify: `src/code_analyze/cli.py`（加 `install-skill`）
- Test: `tests/test_skillgen.py`

**Interfaces:**
- Produces:
  ```python
  MARKER = "<!-- generated by code-analyze; 重新生成会覆盖 -->"
  def render_skill(items: list[Item]) -> str
  def install_skill(dest_dir: Path, items: list[Item], force: bool = False) -> Path   # 写 <dest_dir>/design-gap-check/SKILL.md
  ```
- 命令 `install-skill [--project] [--force]`：缺省 `dest_dir` 是 `~/.claude/skills`；`--project` 是 `<root>/.claude/skills`。目标文件已存在且没有 `MARKER` 时，不带 `--force` 就拒绝并说明。
- 技能正文必须有：前言 `name: design-gap-check`；`description` 写明在给新功能写方案、设计文档时用；按层列出 19 条（编号、短名、怎么认）；产出的表头 `| 环节 | 会出什么错 | 防护做法 | 告警做法 | 不做的理由 |`；告警做法要写「推给谁、什么情况推、多久推一次」；规则「和清单无关的活（只改界面文字、只改文档）只写一句『不涉及防护和告警』，不出表」。

- [ ] **Step 1: 写失败测试**

```python
def test_skill_content():
    s = render_skill(load_checklist())
    assert s.startswith("---\nname: design-gap-check\n") and MARKER in s
    assert all(i.id in s and i.name in s for i in load_checklist())
    assert "| 环节 | 会出什么错 | 防护做法 | 告警做法 | 不做的理由 |" in s and "不涉及防护和告警" in s

def test_wont_overwrite_foreign_file(tmp_path):
    p = tmp_path / "design-gap-check" / "SKILL.md"; p.parent.mkdir(); p.write_text("我自己写的")
    with pytest.raises(FileExistsError): install_skill(tmp_path, load_checklist())
    assert install_skill(tmp_path, load_checklist(), force=True).read_text() != "我自己写的"

def test_regenerate_overwrites_own_file(tmp_path):
    install_skill(tmp_path, load_checklist()); install_skill(tmp_path, load_checklist())
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 13: 样例集、评测和正式验证 ▲

**Files:**
- Create: `samples/<编号>/bad.py`、`samples/<编号>/good.py`（19 条都有）；`samples/{G1,G2,G3,A1,A2}/bad.ts`、`good.ts`；`evals/run_samples.py`、`evals/run_skill_check.py`
- Test: `tests/test_samples.py`

**Interfaces:**
- Produces:
  ```python
  def sample_pairs(root: Path) -> list[tuple[str, str, Path, Path]]   # (编号, 语言, bad, good)
  def sample_passes(runs: list[bool]) -> bool                         # 最多 3 次里 2 次符合
  def rates(results: dict) -> tuple[float, float]                     # (坏例检出率, 好例误报率)
  ```
- 样例要求：每个文件不超过 80 行，手写，通用业务（订单、支付、通知这类），不出自任何真实项目。坏例只犯这一条；好例是同一段逻辑补上了对应的防护或告警。
- `evals/run_samples.py [--only 编号] [--runs 3] [--yes]`：坏例「符合」= 发现里有这个编号；好例「符合」= 没有这个编号。通过线：检出率 ≥ 85%，误报率 ≤ 15%。
- `evals/run_skill_check.py [--yes]`：把技能装到临时目录，用三个固定需求各跑一次 `claude -p`：「批量把订单写到外部系统」→ 输出的表里要有防重复、熔断、失败通知；「每小时拉一次对账单的定时任务」→ 要有超时、卡住告警；「把按钮文字从『提交』改成『保存』」→ 要有「不涉及防护和告警」且没有表。

- [ ] **Step 1: 写失败测试**

```python
def test_every_item_has_a_python_pair_and_five_have_typescript():
    pairs = sample_pairs(Path("samples"))
    assert {p[0] for p in pairs if p[1] == "py"} == {i.id for i in load_checklist()}
    assert {p[0] for p in pairs if p[1] == "ts"} == {"G1", "G2", "G3", "A1", "A2"}
    assert all(len(f.read_text().splitlines()) <= 80 for p in pairs for f in p[2:])

def test_pass_rule_and_rates():
    assert sample_passes([False, True, True]) and not sample_passes([True, False, False])
    assert rates({"bad": [True] * 17 + [False] * 3, "good": [True] * 20}) == (0.85, 0.0)

def test_refuses_without_yes(capsys):
    assert run_samples_main([]) == 0 and "次" in capsys.readouterr().out
```

- [ ] **Step 2–4: 确认失败 → 写样例和脚本 → 确认通过。**
- [ ] **Step 5: 补齐事故材料到 5 起**（写进仓库外的 `incidents.yaml`），跑 `evals/check_leak.py --terms ~/code-analyze-private/terms.txt`，必须零命中。
- [ ] **Step 6: ▲ 报账。** 三个脚本各自不带 `--yes` 跑一遍，把调用次数汇总报给用户（上限约：样例 24 对 × 2 × 3 = 144 次小调用，回放 5 起 × 2 × 3 = 30 次，技能 3 次），等用户点头。
- [ ] **Step 7: 跑三项验证并把结果表给用户。** 通过线：样例检出 ≥ 85%、误报 ≤ 15%；回放修复前 5 起点到至少 4 起、修复后至多 1 起还报；技能三个需求全部符合。哪项没过，改清单的 `look_for` / `not_a_problem` 或提示模板，只重跑受影响的条目。
- [ ] **Step 8: ▲ 另外两种后端的跑通检查。** 先报账：Codex 用样例 G1 G2 G3 A1 A2 的坏例各跑 1 次，共 5 次；自配接口同样 5 次，需要用户给一个可用的接口地址、模型名和密钥（用户不给就跳过这一项，并在汇报里写明没验）。只看两件事：返回的结果结构正确、能通过校验；只读限制生效。检出率照实记录，不设通过线。
- [ ] **Step 9: 提交**（样例、脚本、测试）。

---

## 阶段 D：VS Code 扩展

### Task 14: 扩展骨架和引擎调用层

**Files:**
- Create: `extension/package.json`, `extension/tsconfig.json`, `extension/esbuild.mjs`, `extension/src/engine.ts`, `extension/src/python.ts`, `extension/src/types.ts`, `extension/test/fake-engine.mjs`, `extension/media/icon.svg`
- Test: `extension/test/engine.test.ts`, `extension/test/python.test.ts`

**Interfaces:**
- Produces（`types.ts` 的 `Report` 与任务 11 的字段一一对应）：
  ```ts
  export class PythonMissing extends Error {}      // 没找到 3.9 以上的 Python
  export class EngineMissing extends Error {}      // 找到了 Python 但引擎起不来
  export class ReportUnreadable extends Error {}
  // python.ts
  export function findPython(candidates: string[], run: (bin: string) => Promise<string | null>): Promise<{ bin: string; version: string }>
      // 依次试每个候选，run 返回 "3.12.1" 这样的版本号或 null；第一个 ≥ 3.9 的胜出；都不行 → PythonMissing
  export interface Launch { command: string; args: string[]; env: Record<string, string> }
  export function bundledLaunch(python: string, extensionDir: string): Launch
      // command=python, args=["-m","code_analyze"], env.PYTHONPATH = <extensionDir>/engine + 分隔符 + <extensionDir>/engine/vendor
  export interface Doctor { engine: string; python: string; git: boolean; backends: { id: string; found: boolean; version: string }[]; selected: string | null }
  export interface Estimate { lines: number; chunks: number; cached_chunks: number; minutes: number; backend: string | null }
  export type DeepEvent = { event: 'start' | 'chunk' | 'error' | 'file'; [k: string]: unknown }
  export class Engine {
    constructor(launch: Launch, root: string, backendEnv: () => Promise<Record<string, string>>)   // backendEnv 每次调用前现取，见任务 16B
    doctor(): Promise<Doctor>                                              // 起不来 → EngineMissing
    scan(): Promise<Report>
    estimate(target: string): Promise<Estimate>
    deep(target: string, onEvent: (e: DeepEvent) => void): { done: Promise<number>; stop(): void }   // done 给退出码；stop 发 SIGTERM
    ignore(fingerprint: string, reason: string): Promise<Report>
    unignore(fingerprint: string): Promise<Report>
    readReport(): Promise<Report | null>     // 没有文件 → null；不是 JSON 或 schema 不是 1 → ReportUnreadable
  }
  ```
- `package.json`：`name: code-analyze`，`displayName: 代码体检`，活动栏容器 `codeAnalyze`，侧边栏视图 `codeAnalyze.sidebar`（`type: webview`），命令 `codeAnalyze.ignore`、`codeAnalyze.unignore`，命令 `codeAnalyze.scan`、`codeAnalyze.deep`（资源管理器右键「深查这个文件」）、`codeAnalyze.stopDeep`，命令 `codeAnalyze.chooseAI`（「代码体检：选择用哪个 AI」）；设置项 `codeAnalyze.pythonPath`（缺省空 = 自动找）、`codeAnalyze.enginePath`（缺省空 = 用随扩展带的引擎；填了就改用这个命令）、`codeAnalyze.ai`（`auto` | `claude-code` | `codex` | `api`，缺省 `auto`）、`codeAnalyze.api.baseUrl`、`codeAnalyze.api.model`。密钥不是设置项。
- Python 候选顺序：`codeAnalyze.pythonPath`（填了的话）→ `python3` → `python` →（Windows）`py -3`。
- 参数一律用数组传给 `spawn`，不拼接成一条命令字符串。

- [ ] **Step 1: 写失败测试**（`fake-engine.mjs` 按第一个参数模拟各命令）

```ts
it('findPython takes the first candidate that is 3.9 or newer', async () => {
  const run = async (b: string) => ({ python3: '3.8.10', python: '3.12.1' } as Record<string, string>)[b] ?? null
  expect(await findPython(['python3', 'python'], run)).toEqual({ bin: 'python', version: '3.12.1' })
  await expect(findPython(['python3'], run)).rejects.toBeInstanceOf(PythonMissing)
  await expect(findPython(['nope'], run)).rejects.toBeInstanceOf(PythonMissing)
})
it('bundledLaunch points PYTHONPATH at the shipped engine and its vendor dir', () => {
  const l = bundledLaunch('/usr/bin/python3', '/ext')
  expect(l.args).toEqual(['-m', 'code_analyze'])
  expect(l.env.PYTHONPATH.split(path.delimiter)).toEqual(['/ext/engine', '/ext/engine/vendor'])
})
it('engine that cannot start → EngineMissing', async () => {
  await expect(new Engine({ command: 'no-such-engine', args: [], env: {} }, tmp, noEnv).doctor()).rejects.toBeInstanceOf(EngineMissing)
})
it('backend env is fetched fresh for every deep and never passed as an argument', async () => {
  let key = 'sk-1'; const e = new Engine(fakeLaunch, tmp, async () => ({ CODE_ANALYZE_API_KEY: key }))
  await e.deep('a.py', () => {}).done; key = 'sk-2'; await e.deep('a.py', () => {}).done
  expect(seenEnvKeys()).toEqual(['sk-1', 'sk-2']); expect(allArgv().join(' ')).not.toContain('sk-')
})
it('readReport: null when absent, throws when corrupt or wrong schema', async () => {
  expect(await engine.readReport()).toBeNull()
  write('.code-analyze/report.json', '{oops'); await expect(engine.readReport()).rejects.toBeInstanceOf(ReportUnreadable)
  write('.code-analyze/report.json', '{"schema": 99}'); await expect(engine.readReport()).rejects.toBeInstanceOf(ReportUnreadable)
})
it('deep streams events and reports exit code', async () => {
  const seen: string[] = []
  expect(await engine.deep('a.py', e => seen.push(e.event)).done).toBe(0)
  expect(seen).toEqual(['start', 'chunk', 'file'])
})
it('stop ends a running deep with code 4', async () => {
  const run = slowEngine.deep('a.py', () => {}); run.stop(); expect(await run.done).toBe(4)
})
it('ignore passes the reason as one argument even with spaces and quotes', async () => {
  await engine.ignore('abc', '有意为之 "见 #12"'); expect(lastArgv()).toContain('有意为之 "见 #12"')
})
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 15: 视图模型和渲染（纯函数）

**Files:**
- Create: `extension/src/viewModel.ts`, `extension/src/render.ts`, `extension/media/sidebar.css`, `extension/test/fixtures/report-mock.json`
- Test: `extension/test/viewModel.test.ts`, `extension/test/render.test.ts`

**Interfaces:**
- Consumes: `Report`
- Produces:
  ```ts
  export type View = 'empty' | 'scanning' | 'result' | 'confirm' | 'deep' | 'nopython' | 'noengine' | 'noai' | 'broken' | 'unreadable'
  export interface UiState { view: View; selected?: string; deepTarget?: string; estimate?: Estimate; aiLabel?: string; aiSendsTo?: string; progress?: { done: number; total: number; findings: number }; note?: 'done' | 'clean' | 'stopped' | 'ignored'; collapsed: Record<string, boolean> }
  export function buildSidebar(report: Report | null, ui: UiState): SidebarModel
  export function esc(s: string): string
  export function renderSidebar(m: SidebarModel): string    // 只产出 <body> 里的片段
  export function mdEsc(s: string): string                  // 转义 Markdown 和 HTML 的特殊字符
  export function hoverMarkdown(f: Finding): string         // 悬浮说明的 Markdown 文本，见任务 17
  export function whoText(v: 'system' | 'internal' | 'customer'): string   // 系统自动告警 / 内部人员碰巧看到 / 客户或下游
  ```
- `report-mock.json` 的数字照小样：健康 41、实现 94、防护 59、告警 59、总分 59、已查 18%、8 条发现（高 3 中 3 低 2）、3 条 `first_seen_by: "customer"`。
- 文字、栏目顺序、各状态的说明和按钮名，逐字照 `docs/superpowers/mockups/2026-12-19-sidebar.dc.html`。小样里的「演示状态」只是小样页面自己的调节项，用来切换着看各种状态，产品里没有任何对应的东西。
- 颜色只用 VS Code 主题变量（`--vscode-sideBar-background`、`--vscode-foreground`、`--vscode-descriptionForeground`、`--vscode-errorForeground`、`--vscode-editorWarning-foreground`、`--vscode-button-background` 等），不写死颜色。
- 每个可点元素是 `<button data-action="…" data-arg="…">`，不内联脚本。

- [ ] **Step 1: 写失败测试**

```ts
it('mock numbers', () => {
  const m = buildSidebar(mock, { view: 'result', collapsed: {} })
  expect(m.total).toBe('59'); expect(m.cover).toBe('18%')
  expect(m.scores.map(s => [s.label, s.value, s.tag])).toEqual([['健康', '41', '发臭'], ['实现', '94', ''], ['防护', '59', '有高危'], ['告警', '59', '有高危']])
  expect(m.first.length).toBe(3); expect(m.findSummary).toBe('高 3　中 3　低 2')
  expect(m.findings.map(f => f.sev)).toEqual(['高', '高', '高', '中', '中', '中', '低', '低'])
})
it('scan only: no total, three 未查', () => {
  const m = buildSidebar(scanOnly, { view: 'result', collapsed: {} })
  expect(m.total).toBeNull(); expect(m.scores.slice(1).map(s => s.value)).toEqual(['未查', '未查', '未查'])
  expect(m.findEmpty).toBe('unchecked')
})
it('hotspot status and button', () => {
  const m = buildSidebar(mock, { view: 'result', collapsed: {} })
  expect(m.hot.map(h => [h.status, h.button])).toContainEqual(['', '深查'])
  expect(m.hot.map(h => [h.status, h.button])).toContainEqual(['已过期', '重查'])
  expect(buildSidebar(partial, ui).hot[0]).toMatchObject({ status: '没查完', button: '接着查' })
})
it('null report → empty view; unreadable keeps a rescan button', () => {
  expect(renderSidebar(buildSidebar(null, { view: 'empty', collapsed: {} }))).toContain('开始体检')
  expect(renderSidebar(buildSidebar(null, { view: 'unreadable', collapsed: {} }))).toContain('重新体检')
})
it('render escapes model text', () => {
  const evil = withFinding(mock, { title: '<img src=x onerror=alert(1)>', file: 'a"><script>.py' })
  const html = renderSidebar(buildSidebar(evil, { view: 'result', collapsed: {} }))
  expect(html).not.toContain('<img'); expect(html).not.toContain('<script>'); expect(html).toContain('&lt;img')
})
it('confirm names the AI and warns where code goes for a custom endpoint', () => {
  const base = { view: 'confirm' as const, deepTarget: 'a.py', estimate: { lines: 100, chunks: 1, cached_chunks: 0, minutes: 1, backend: 'claude-code:default' }, collapsed: {} }
  expect(renderSidebar(buildSidebar(mock, { ...base, aiLabel: 'Claude Code' }))).toContain('用 Claude Code 来查')
  const html = renderSidebar(buildSidebar(mock, { ...base, aiLabel: '自配接口', aiSendsTo: 'api.example.com' }))
  expect(html).toContain('被查的代码会发到 api.example.com')
})
it('deep status names which AI checked the file', () => {
  expect(buildSidebar(mock, { view: 'result', collapsed: {} }).hot.find(h => h.status === '已查')!.by).toBe('Claude Code')
})
it('hover says how it fails, who finds it first, the fix and the case, in that order', () => {
  const md = hoverMarkdown(customerFinding)
  const at = ['会怎么出事', '谁会先发现', '建议怎么改', '真实病例'].map(k => md.indexOf(k))
  expect(at.every(i => i >= 0)).toBe(true); expect([...at].sort((a, b) => a - b)).toEqual(at)
  expect(md).toContain('客户或下游'); expect(md).toContain('这条不算问题，忽略它')
})
it('hover escapes markdown and command links', () => {
  const md = hoverMarkdown({ ...customerFinding, title: '[点我](command:workbench.action.terminal.new) <b>x</b>', how: '`rm` *x*' })
  expect(md).not.toContain('](command:workbench'); expect(md).not.toContain('<b>')
  expect((md.match(/\]\(command:/g) ?? []).length).toBe(1)          // 只有我们自己那条「忽略」链接
})
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 16: 侧边栏视图

**Files:**
- Create: `extension/src/extension.ts`, `extension/src/sidebarView.ts`, `extension/src/controller.ts`, `extension/media/sidebar.js`
- Test: `extension/test/controller.test.ts`

**Interfaces:**
- Consumes: `Engine`、`buildSidebar`、`renderSidebar`
- Produces:
  ```ts
  export interface Host {            // 把 VS Code 相关的事隔在外面，测试里用假的
    post(html: string): void; openAt(file: string, line: number): Promise<boolean>; showHover(): void; setFindings(findings: Finding[]): void; info(msg: string): void; openSettings(): void; chooseAI(): Promise<void>
  }
  export class Controller {
    constructor(engine: Engine, host: Host)
    init(): Promise<void>                      // doctor → 读已有结果 → 决定首屏
    handle(action: string, arg?: string): Promise<void>
    readonly ui: UiState
  }
  ```
- 动作：`scan`、`askDeep`（先 `estimate` 再进确认）、`confirmDeep`、`stopDeep`、`cancelDeep`、`pick`、`toggle`、`clearNote`、`recheck`、`openSettings`、`chooseAI`。
- 首屏：没找到 Python → `nopython`；引擎起不来 → `noengine`；有结果文件 → `result`；没有 → `empty`；结果文件读不了 → `unreadable`。
- `askDeep` 时 `doctor().selected` 为 `null` → `noai`，不调估算。
- 联动：`pick` 调 `host.openAt(file, line)`，它在主编辑区打开真实文件（已打开就切过去）、把光标放到那一行并滚到中间；成功后调 `host.showHover()`，让说明自动浮出来。`openAt` 失败（文件没了、行号超出）时调 `host.info('这个位置已经找不到了，重新体检后再看')`，不抛异常，也不调 `showHover`。
- 每次拿到新的结果文件，调一次 `host.setFindings(report.findings)`，由任务 17 把它们变成波浪线。
- 深查的退出码：0 → `result` 且 `note` 为 `done`（这个文件有发现）或 `clean`（没有）；4 且是用户点的停止 → `note: 'stopped'`；4 不是用户停的 → `broken`；3 → `noai`。
- Webview 要设内容安全策略：`default-src 'none'`，样式和脚本只允许扩展自己的资源并带 nonce。`sidebar.js` 只做一件事：把点击的 `data-action`、`data-arg` 用 `postMessage` 发回去。

- [ ] **Step 1: 写失败测试**（假 `Engine`、假 `Host`）

```ts
it('first screen', async () => {
  expect((await boot({ python: 'missing' })).ui.view).toBe('nopython')
  expect((await boot({ doctor: 'missing' })).ui.view).toBe('noengine')
  expect((await boot({ report: null })).ui.view).toBe('empty')
  expect((await boot({ report: mock })).ui.view).toBe('result')
  expect((await boot({ report: 'corrupt' })).ui.view).toBe('unreadable')
})
it('askDeep with no usable AI never estimates', async () => {
  const c = await boot({ report: mock, selected: null }); await c.handle('askDeep', 'web/server.py')
  expect(c.ui.view).toBe('noai'); expect(fake.estimateCalls).toBe(0)
})
it('pick on a vanished location tells the user and pops no hover', async () => {
  host.openAtResult = false; const c = await boot({ report: mock }); await c.handle('pick', fp1)
  expect(host.infos).toEqual(['这个位置已经找不到了，重新体检后再看']); expect(host.calls.map(x => x[0])).not.toContain('showHover')
})
it('deep: confirm → running → done note', async () => {
  const c = await boot({ report: mock }); await c.handle('askDeep', 'web/server.py')
  expect(c.ui).toMatchObject({ view: 'confirm', estimate: { lines: 4820 } })
  await c.handle('confirmDeep'); await fake.finishDeep(0, withServerFindings)
  expect(c.ui).toMatchObject({ view: 'result', note: 'done' })
})
it('stop → stopped note; unexpected exit 4 → broken', async () => {
  const a = await running(); await a.handle('stopDeep'); await fake.finishDeep(4); expect(a.ui.note).toBe('stopped')
  const b = await running(); await fake.finishDeep(4); expect(b.ui.view).toBe('broken')
})
it('pick opens the real file at the line, then pops the hover', async () => {
  const c = await boot({ report: mock }); await c.handle('pick', fp1)
  expect(host.calls).toEqual([['openAt', 'billing/batch.py', 212], ['showHover']])
})
it('every new report refreshes the squiggles', async () => {
  const c = await boot({ report: mock }); expect(host.findingsSet.at(-1)!.length).toBe(8)
  await c.handle('scan'); expect(host.findingsSet.length).toBe(2)
})
it('unknown action is ignored', async () => { await (await boot({ report: mock })).handle('rm -rf', 'x') })
```

- [ ] **Step 2–4: 确认失败 → 实现 `controller.ts`，再写薄薄一层 `sidebarView.ts`、`extension.ts` 把它接到 VS Code → 确认通过。**
- [ ] **Step 5: 提交。**

### Task 16B: 选择用哪个 AI

**Files:**
- Create: `extension/src/ai.ts`
- Modify: `extension/src/extension.ts`、`extension/src/controller.ts`
- Test: `extension/test/ai.test.ts`

**Interfaces:**
- Consumes: `Doctor`
- Produces:
  ```ts
  export interface AiSettings { ai: 'auto' | 'claude-code' | 'codex' | 'api'; baseUrl: string; model: string }
  export interface AiStore {                 // 把 VS Code 的设置和钥匙串隔在外面
    get(): AiSettings; set(patch: Partial<AiSettings>): Promise<void>
    getKey(): Promise<string | undefined>; setKey(key: string): Promise<void>
  }
  export interface Choice { id: 'claude-code' | 'codex' | 'api'; label: string; description: string; picked: boolean }
  export function choices(doctor: Doctor, s: AiSettings): Choice[]
  export function backendEnv(store: AiStore): Promise<Record<string, string>>
  export function aiLabel(doctor: Doctor, s: AiSettings): { label: string | undefined; sendsTo: string | undefined }
  export function validateBaseUrl(v: string): string | undefined    // 返回错误提示或 undefined
  ```
- `choices` 的文字：找到的命令行写「本机已安装，直接可用」加版本号；没找到的写「本机没找到」且仍然列出；自配接口写「填接口地址、模型名和密钥，兼容 OpenAI 格式的都行」，配过的话带上主机名。
- 选了「自己配置接口」后依次弹三个输入框：接口地址（用 `validateBaseUrl` 校验，必须是 `http://` 或 `https://` 开头）、模型名（不能空）、密钥（输入时隐藏、不能空）。任何一步按了取消，就什么都不保存。
- 密钥用 `context.secrets` 存（系统钥匙串）；`backendEnv` 现取现用，把设置变成任务 4D 的环境变量；`ai` 不是 `api` 时不带密钥。
- `aiLabel`：`sendsTo` 只在会用自配接口时给，值是主机名。

- [ ] **Step 1: 写失败测试**

```ts
it('lists all three, marks what is found and what is picked', () => {
  const cs = choices(doctor({ claude: true, codex: false }), { ai: 'auto', baseUrl: '', model: '' })
  expect(cs.map(c => [c.id, c.picked])).toEqual([['claude-code', true], ['codex', false], ['api', false]])
  expect(cs[1].description).toContain('本机没找到')
})
it('backendEnv carries the key only for the custom endpoint', async () => {
  const store = fakeStore({ ai: 'claude-code', baseUrl: 'https://h/v1', model: 'm' }, 'sk-1')
  expect(await backendEnv(store)).toEqual({ CODE_ANALYZE_BACKEND: 'claude-code' })
  await store.set({ ai: 'api' })
  expect(await backendEnv(store)).toEqual({ CODE_ANALYZE_BACKEND: 'api', CODE_ANALYZE_API_BASE_URL: 'https://h/v1', CODE_ANALYZE_MODEL: 'm', CODE_ANALYZE_API_KEY: 'sk-1' })
})
it('cancelling any of the three inputs saves nothing', async () => {
  const store = fakeStore({ ai: 'auto', baseUrl: '', model: '' })
  await runChooseApi(store, ['https://h/v1', 'm', undefined])        // 第三步取消
  expect(store.get()).toEqual({ ai: 'auto', baseUrl: '', model: '' }); expect(await store.getKey()).toBeUndefined()
})
it('validateBaseUrl', () => {
  expect(validateBaseUrl('https://api.example.com/v1')).toBeUndefined()
  expect(validateBaseUrl('api.example.com')).toBe('地址要以 http:// 或 https:// 开头')
})
it('aiLabel says where code goes only for the custom endpoint', () => {
  expect(aiLabel(doctor({ claude: true }), { ai: 'auto', baseUrl: '', model: '' })).toEqual({ label: 'Claude Code', sendsTo: undefined })
  expect(aiLabel(doctor({}), { ai: 'api', baseUrl: 'https://api.example.com/v1', model: 'm' }).sendsTo).toBe('api.example.com')
})
```

- [ ] **Step 2–4: 确认失败 → 实现 `ai.ts`，在 `extension.ts` 里用 `showQuickPick`、`showInputBox`（密钥那一步 `password: true`）接上，`Controller` 的 `chooseAI` 动作调它并在选完后刷新确认框 → 确认通过。**
- [ ] **Step 5: 提交。**

### Task 17: 代码上的波浪线、悬浮说明、忽略

**Files:**
- Create: `extension/src/editorLink.ts`
- Modify: `extension/src/controller.ts`、`extension/src/extension.ts`
- Test: `extension/test/editorLink.test.ts`, `extension/test/controller.ignore.test.ts`

**Interfaces:**
- Consumes: `Finding`、`hoverMarkdown`、`Engine.ignore/unignore`
- Produces:
  ```ts
  // editorLink.ts —— 纯函数部分
  export interface DiagSpec { line: number; message: string; severity: 'error' | 'warning' | 'info'; code: string; fingerprint: string }
  export function toDiagnostics(findings: Finding[]): Map<string, DiagSpec[]>     // 键是相对路径
  export function findingAt(findings: Finding[], file: string, line: number): Finding | undefined
  // Controller 新增
  handle('ignore', fingerprint)      // 弹输入框问原因 → 调引擎
  handle('undoIgnore')
  // Host 新增
  askReason(): Promise<string | undefined>       // 编辑器自带的输入框；取消 → undefined
  ```
- 不做单独的详情页面。用编辑器自带的三样东西：
  - **波浪线**：一个诊断集合，名字「代码体检」。高 → `error`，中 → `warning`，低 → `info`；`message` 是发现的标题；`code` 是清单编号；`source` 是「代码体检」。状态是 `stale`、`recheck` 的发现照样标，`message` 前面加「（已过期）」「（待重查）」。
  - **悬浮说明**：给所有文件注册一个悬浮提供者，鼠标所在行有发现就返回 `hoverMarkdown`。`MarkdownString` 不开 HTML，`isTrusted` 只放行 `codeAnalyze.ignore` 这一条命令。
  - **小灯泡**：那一行提供一个快速操作「代码体检：这条不算问题，忽略它」，同样调 `codeAnalyze.ignore`。
- `host.openAt` 成功后，那一行用整行装饰高亮（颜色取主题变量 `diffEditor.removedLineBackground`）；`host.showHover` 执行编辑器命令 `editor.action.showHover`。
- 忽略：`askReason` 返回 `undefined`（取消）时什么都不做；返回的原因去空白后为空时，提示「写一句原因再忽略」并什么都不做；成功后 `note: 'ignored'`、取消选中、刷新波浪线；`undoIgnore` 恢复并重新选中那条。

- [ ] **Step 1: 写失败测试**

```ts
it('maps severity, code and stale prefix', () => {
  const d = toDiagnostics([finding({ file: 'a.py', line: 5, severity: 'high', item: 'G3', title: '没熔断' }),
                           finding({ file: 'a.py', line: 9, severity: 'low', item: 'A5', title: '文案不对', status: 'stale' })])
  expect(d.get('a.py')).toEqual([
    expect.objectContaining({ line: 5, severity: 'error', code: 'G3', message: '没熔断' }),
    expect.objectContaining({ line: 9, severity: 'info', code: 'A5', message: '（已过期）文案不对' })])
})
it('findingAt matches file and line exactly', () => {
  expect(findingAt(mock.findings, 'billing/batch.py', 212)?.item).toBe('G3')
  expect(findingAt(mock.findings, 'billing/batch.py', 213)).toBeUndefined()
})
it('cancel or empty reason sends nothing to the engine', async () => {
  const c = await boot({ report: mock })
  host.reason = undefined; await c.handle('ignore', fp1)
  host.reason = '   '; await c.handle('ignore', fp1)
  expect(fake.ignoreCalls).toEqual([]); expect(host.infos).toEqual(['写一句原因再忽略'])
})
it('ignore then undo refreshes squiggles both times', async () => {
  const c = await boot({ report: mock }); host.reason = '上一层统一重试了'; await c.handle('ignore', fp1)
  expect(fake.ignoreCalls).toEqual([[fp1, '上一层统一重试了']]); expect(c.ui).toMatchObject({ note: 'ignored', selected: undefined })
  expect(host.findingsSet.at(-1)!.length).toBe(7)
  await c.handle('undoIgnore'); expect(fake.unignoreCalls).toEqual([fp1]); expect(host.findingsSet.at(-1)!.length).toBe(8)
})
```

- [ ] **Step 2–5: 确认失败 → 实现 → 确认通过 → 提交。**

### Task 18: 打包和使用说明

**Files:**
- Create: `README.md`, `extension/.vscodeignore`, `extension/README.md`, `extension/scripts/bundle-engine.mjs`, `THIRD_PARTY_NOTICES.md`
- Modify: `extension/package.json`（`scripts.package`）、`.gitignore`

- [ ] **Step 1: 写 `bundle-engine.mjs`。** 把 `src/code_analyze/` 复制到 `extension/engine/code_analyze/`；用 `uv pip install --target extension/engine/vendor --no-compile lizard` 装进依赖；检查 `vendor/` 下没有任何 `.so`、`.pyd`、`.dylib`（有就报错退出，说明带进了和平台绑定的库）；删掉 `__pycache__`、`*.dist-info` 之外的无关文件。`extension/engine/` 加进 `.gitignore`。
- [ ] **Step 2: 写 `THIRD_PARTY_NOTICES.md`**，列出随带的三个库的名字、版本、许可证全文（从各自的 `dist-info` 里取）。
- [ ] **Step 3: 打包。** `npm run package` = `bundle-engine` → esbuild 打成单文件 → `vsce package --no-dependencies`，产出 `extension/code-analyze-0.1.0.vsix`。验证：`unzip -l` 能看到 `extension/dist/extension.js`、`extension/engine/code_analyze/cli.py`、`extension/engine/vendor/lizard.py`、`media/` 下的文件；看不到 `node_modules`、`src`、`test`。
- [ ] **Step 4: 用系统自带的 Python 实跑带着的引擎。** 把 `.vsix` 解到临时目录，`PYTHONPATH=<解出来的>/extension/engine:<解出来的>/extension/engine/vendor /usr/bin/python3 -m code_analyze doctor --json` 能出结果，再对 `samples/` 跑一次 `scan --state-dir <临时目录>`，健康分和用开发环境跑的一致。这一步同时证明 Python 3.9 兼容和「不安装也能跑」。
- [ ] **Step 5: 用 `/usr/bin/python3` 跑引擎测试**里不依赖 pytest 新特性的部分：`PYTHONPATH=src:<vendor> /usr/bin/python3 -m pytest tests -q`（系统 Python 没有 pytest 时，用 `uv run --python 3.9 pytest tests -q`）。全部通过。
- [ ] **Step 6: 跑全部扩展单测** `npx vitest run`，全部通过。
- [ ] **Step 7: 写 `README.md`。** 内容：这是什么（三句话）；安装——只有一步，在 VS Code / Cursor 里「从 VSIX 安装」，要求机器上有 Python 3.9 以上；第一次用——点活动栏的图标 →「开始体检」→ 在热点里点「深查」→ 选用哪个 AI；三种 AI 各自要什么、代码会去哪；想在终端里用怎么单独装命令行（`uv tool install git+<本仓库地址>`）；装设计阶段技能（`code-analyze install-skill`）；`.code-analyze/` 里每个文件是什么、哪些该提交；配置项；已知局限（范围外的代码变了旧结果不会自动失效；通过线只对 Claude Code 验证过；任务 4 Step 3 记下的局限）。
- [ ] **Step 8: 提交**（`.vsix` 和 `extension/engine/` 不提交）。

---

## 做完以后

这些不在计划里自动做，每一项都要用户当次发话：

1. **推送。** 把分支推到 GitHub。仓库是公开的，推之前再跑一次 `evals/check_leak.py`。
2. **界面走查。** 用户在 VS Code 和 Cursor 里各装一次 `.vsix`，走一遍：体检、选 AI、深查、点发现后右边打开真实文件并定位到行、说明自动浮在代码上、鼠标移到别的波浪线上也有说明、忽略和撤销。我不在本机开带界面的编辑器。
3. **试用一周**，按设计文档第 8 节看误报率和回放命中率。
4. **代码审查和界面审查**（流程第 7 步）在推送前做。
5. **要不要在用户自己的开工流程里点名 `design-gap-check`**，让它每次写方案自动生效。
6. 第二批功能：规则包、项目自己的病例、导出报告、和上次比。
