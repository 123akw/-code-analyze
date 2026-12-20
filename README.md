# 代码体检

查两件事：

- **代码是不是屎山**：文件多大、多复杂、重复多少、改得多频繁，算出健康分，列出最该先看的文件。
- **设计上缺了哪些环节**：按「业务实现、业务防护、业务告警」三层，对照一份 19 条的缺口清单，找出「出错的时候没人拦、也没人知道」的地方。

清单里的每一条都来自真实踩过的事故。它不认具体的项目，Python 和 TypeScript / JavaScript 项目都能查。

## 安装

只支持 VS Code（1.85 或更新）。机器上要有 Python 3.9 或更新的版本，macOS 自带的就行。分析引擎已经在安装包里，不用另外装。

**第 1 步：下载安装包。** 点这个链接，拿到的永远是最新版：

<https://github.com/123akw/-code-analyze/releases/latest/download/code-analyze.vsix>

**第 2 步：装进 VS Code。** 打开扩展面板（`⇧⌘X`，Windows 是 `Ctrl+Shift+X`），点面板右上角的「…」，选「从 VSIX 安装…」，选刚下载的 `code-analyze.vsix`。

**第 3 步：重新加载窗口。** `⇧⌘P` 打开命令面板，运行「开发人员：重新加载窗口」（英文界面是 `Developer: Reload Window`）。左边活动栏出现「代码体检」图标就是装好了。

也可以在终端里一次做完第 1、2 步：

```bash
curl -L -o /tmp/code-analyze.vsix https://github.com/123akw/-code-analyze/releases/latest/download/code-analyze.vsix
code --install-extension /tmp/code-analyze.vsix --force
```

终端里没有 `code` 命令时，macOS 上用完整路径 `"/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code"` 代替它。

Python 装在不常见的位置时，在设置里填 `codeAnalyze.pythonPath`。

## 更新

**0.1.3 起，扩展自己会查新版。** 每天最多查一次；有新版时右下角弹一条「代码体检有新版」，侧边栏顶上也会出现「更新到 x.y.z」按钮。点一下，它自己下载、核对、安装，装好后再点「重新加载窗口」就换成新版。体检结果、忽略记录、选过的 AI 和密钥都留着。

- 提示过几秒会自己收进右下角的小铃铛；侧边栏上的按钮一直在，从那里点也一样。
- 先问再装：不点就不会下载，也不会安装。「这一版不再提醒」只对那一版有效。
- 想马上查：命令面板里运行「代码体检：检查更新」。
- 现在是哪一版：侧边栏顶上写着「版本 x.y.z」。
- 查新版只访问 GitHub 上本仓库的版本页，不发送项目里的任何内容。不想让它联网，把设置 `codeAnalyze.checkUpdates` 关掉。
- 重新加载窗口时没保存的改动会留着；正在跑的深查会停，查完的部分在缓存里。
- 自动更新不成功时（比如连不上 GitHub），提示里有「打开下载页」，照上面「安装」的三步手动装一次。
- 0.1.2 和更早的版本没有这个功能，要先照「安装」的三步手动装一次 0.1.3 或更新的版本。

每一版改了什么：<https://github.com/123akw/-code-analyze/releases>

## 自己打安装包、发新版

```bash
cd extension
npm install
npm run package        # 产出 extension/code-analyze-<版本号>.vsix
```

发新版（同事那边会收到更新提示）：先改 `extension/package.json` 里的 `version`，打包，然后

```bash
npm run release-files  # 产出 release/code-analyze.vsix 和 release/code-analyze.vsix.sha256
gh release create v<版本号> release/code-analyze.vsix release/code-analyze.vsix.sha256 --title "代码体检 <版本号>" --notes "这一版改了什么"
```

两个文件都要挂上，名字不能改：扩展按这两个名字去取，校验文件对不上或者没有就不装。版本标签必须是 `v` 加三段数字。

## 第一次用

1. 点左边活动栏的「代码体检」图标，点「开始体检」。几秒出健康分和热点。这一步不联网，也不用大模型。
   分数下面的「体检范围」一栏写着扫了几个文件、没扫几个；点开能看到没扫的是哪些、为什么没扫。
2. 在「热点」里挑一个文件点「深查」，或者在资源管理器里右键文件，选「代码体检：深查这个文件」。
3. 确认框会写明要读多少行、大概几分钟、用哪个 AI。点「开始深查」。
   查过的文件，按钮是「重查」：不用上次的结果，全部重新查一遍。
4. 查完后在「发现」里点一条：编辑器打开对应的代码文件，定位到那一行。鼠标停在波浪线上看说明——会怎么出事、谁会先发现、建议怎么改。
5. 觉得某条不算问题：在说明里点「这条不算问题，忽略它」，写一句原因。它不再显示，也不再扣分。
   忽略过的都列在最下面的「已忽略」一栏，每条带着原因，可以单独恢复。

## 体检和深查查的范围不一样

- **体检**把整个项目扫一遍，只算健康分，不调 AI。「重新体检」也是这样：重算健康分，不会产生新的发现。
- **深查**一次查一个文件或目录，要调 AI。实现、防护、告警三项的分数和「发现」列表，只来自深查过的文件。
- 两者都只看引擎认得语言的文件（Python、JavaScript、TypeScript、Go、Java 等）。HTML、CSS、Shell 脚本这些不看。
- 侧边栏的「体检范围」会列出：扫了几个文件、各是什么语言、其中几个深查过；哪些代码文件没扫，原因是类型不支持、被排除规则挡掉、文件太大、还是压缩过的；另有多少不是代码的文件。

## 分数怎么算

- **健康分**：只看代码有多乱，体检就有。80 以上「清爽」，60 以上「还行」，40 以上「发臭」，40 以下「屎山」。
- **实现、防护、告警**：只算深查过的文件。每条发现按严重程度扣分（高 30、中 12、低 4）；哪一项还有高危问题没处理，就不会高于 59 分。
- **总分**：健康 40%，另外三项各 20%。没深查过就没有总分，显示「未查」。
- 分数由固定规则算，AI 只负责找问题和解释，不打分。

## 用哪个 AI 深查

命令「代码体检：选择用哪个 AI」，或者确认框里的「换一个 AI」。

| | 要什么 | 被查的代码会去哪 | 能选模型吗 |
|---|---|---|---|
| Claude Code | 本机装了并且登录过 | 交给本机的 Claude Code，用你自己的订阅 | 能：缺省、fable / opus / sonnet，或自己填模型名 |
| Codex | 本机装了并且登录过，版本要新 | 交给本机的 Codex，用你自己的订阅 | 能：缺省、它本机清单里的模型，或自己填 |
| 自己配置接口 | 接口地址、模型名、密钥（兼容 OpenAI 格式） | **发到你填的那个地址** | 就是你填的模型名 |

- 设置是「自动」时，先用 Claude Code，没有再用 Codex。自配接口要明确选它才会用。
- 三种方式都不能改文件，但「只读」的做法不一样：
  - Claude Code：只给它读文件和搜索两类工具，没有执行命令的能力。
  - Codex：在它自己的只读沙箱里运行。它是靠跑只读的命令来读代码的，所以能执行命令、也读得到项目以外的文件，但写不了任何文件。
  - 自配接口：只有本工具自带的「读文件」「按文字搜索」两个工具，只能读这个项目里的文件。
- 调 Claude Code、Codex 时不读你自己给它们配的设置、插件和规则，所以模型只认在这里选的。
- 密钥只存进系统钥匙串，不写进项目文件和设置文件；调 Claude Code、Codex 时也不会把它带过去。
- 自配接口不会把这几类文件发出去：以点开头的（`.env`、`.git` 等）、被 git 忽略的、看名字像放密钥的（`*.pem`、`*.key`、`secrets.json` 这类）。
- 这些设置只认你自己的用户设置，项目里的 `.vscode/settings.json` 改不了它们——免得打开别人的仓库时，代码和密钥被引到别的地址。

## 在终端里用

```bash
uv tool install git+https://github.com/123akw/-code-analyze.git

code-analyze scan                      # 整仓体检
code-analyze deep src/billing/batch.py # 深查一个文件或目录
code-analyze deep src/ --estimate      # 只估算要读多少、多久，不调 AI
code-analyze doctor                    # 自检：引擎、Python、git、能用的 AI
code-analyze ignore <指纹> --reason "为什么不算问题"
code-analyze unignore <指纹>
```

每个命令都可以加 `--root <项目目录>` 和 `--state-dir <结果放哪>`。

选 AI 用环境变量：`CODE_ANALYZE_BACKEND`（`auto`、`claude-code`、`codex`、`api`）、`CODE_ANALYZE_CLAUDE_MODEL`、`CODE_ANALYZE_CODEX_MODEL`；自配接口另外要 `CODE_ANALYZE_API_BASE_URL`、`CODE_ANALYZE_MODEL`、`CODE_ANALYZE_API_KEY`。

## 写方案时就提醒

```bash
code-analyze install-skill             # 装给自己（~/.claude/skills）
code-analyze install-skill --project   # 装进这个项目，同事拉代码后也有
```

装好后，用 Claude Code 写新功能的方案时，它会按同一份清单列一张表：这个功能每个会出错的环节，谁来拦、谁会知道。

## `.code-analyze/` 里有什么

| 文件 | 是什么 | 提交吗 |
|---|---|---|
| `state.json` | 深查的结果 | 提交。同事拉代码后不用自己深查也能看到 |
| `ignore.json` | 忽略了哪些发现、为什么 | 提交 |
| `config.json` | 这个项目的配置（可以没有） | 提交 |
| `report.json` | 最近一次算出来的分数和列表 | 不提交，随时能重新算 |
| `cache/` | 深查的缓存，代码没变时不重复花额度 | 不提交 |

第一次运行时会在这个目录里放一个 `.gitignore`，上面两项已经排除好了。

## 配置

`.code-analyze/config.json`，都可以不写：

| 项 | 缺省 | 意思 |
|---|---|---|
| `exclude` | 常见的依赖和产物目录 | 不查的路径 |
| `max_file_bytes` | 1000000 | 比这大的文件不查 |
| `churn_days` | 90 | 「常改」看最近多少天 |
| `chunk_max_lines` | 1200 | 深查时一次最多读多少行 |
| `deep_timeout_s` | 600 | 深查一块最多等多少秒 |
| `alert_entrypoints` | 空 | 这个项目里发告警的函数名，告诉 AI「调了它就算通知到人」 |
| `guard_helpers` | 空 | 这个项目里做防护的函数名（重试、熔断、防重复） |
| `health` | 内置阈值 | 健康分各项的阈值和扣分 |

VS Code 设置：`codeAnalyze.checkUpdates`、`codeAnalyze.pythonPath`、`codeAnalyze.enginePath`、`codeAnalyze.ai`、`codeAnalyze.claudeCode.model`、`codeAnalyze.codex.model`、`codeAnalyze.api.baseUrl`、`codeAnalyze.api.model`。

## 验证做到哪了

2026-12-19 到 12-20，用 Claude Code 缺省模型：

- **样例集**（每条缺口一对「有问题 / 没问题」的小样例，共 24 对）：有问题的 24 个全部报出，没问题的 24 个里误报 1 个。
- **真实事故回放**（5 起，把代码退回到修复前和修复后各查一遍）：
  - 修复前 5 起全部点到。
  - 修复后，5 起里有 4 起仍在报同一类问题（其中 2 起落在同一个函数上），没有达到事先定的「不超过 1 起」。
  - 这 4 起都对着修复后的代码核对过（另开一个只读代码的 AI 会话做的，人还没有逐条复核）：当初出事的那个触发点都堵住了，但同一个毛病在旁边的路径上还在，没有一条是工具多报。所以这个指标量的是「事故修得彻不彻底」，不能单拿来算误报。
- **设计阶段技能**：3 个需求各试 1 次，改过一次触发说明后 3 个都符合。样本很小。
- **Codex**：5 个有问题的样例各查 1 次，5 个都报出。
- **装进真的 VS Code 试用**（1.151，macOS）：体检、深查、点发现跳到那一行、悬浮说明、忽略和恢复、停止、AI 报错时的提示、选 AI 和模型，都走通；改代码后波浪线跟着那行走。用真的 Claude Code 从 VS Code 里深查过 1 次。
- **只读**：造了一个自带「放开全部权限」配置、钩子和诱导指令的项目，用 Claude Code、Codex 各深查 1 次，都没有写出任何文件，项目自带的钩子也没有被执行。各只试了 1 次。

每个文件报出的条数偏多（四五百行的文件常有 6 到 16 条），要靠「忽略」来筛。

## 已知局限

- 深查的准确度只对 Claude Code 验证过。Codex 只验证过能跑通、写不了文件。自配接口没有对着真实的接口跑过，只有自动化测试。
- 被检查的项目自己带的 Claude Code、Codex 配置（项目里的 `.claude/`、`.codex/`、`CLAUDE.md`、`AGENTS.md`）会不会影响只读，各只实测过 1 次，没有被影响。查不信任的仓库前仍请留意。
- 自动更新只在 macOS 的本机窗口里试过；远程开发（SSH、WSL、容器）的窗口里没试过，不成功就手动装。
- 只支持 VS Code，Cursor 等其他编辑器没有测。扩展还没有在 Windows 上跑过。
- HTML、CSS、Shell 脚本等引擎不认得的类型，体检和深查都不看；侧边栏「体检范围」里会列出来。
- 没有「一键深查整个项目」，要一个文件或一个目录地点。
- 一条发现依赖别的文件时，别的文件改了，这条不会自动标成过期。只有被查的文件自己改了才会。
- 模型列表里的模型不保证你的账号能用。用不了时深查会报「模型用不了，请换一个」。
- 一次只能深查一个文件或目录，查的时候不能同时再开一个。
- 多文件夹的工作区只认第一个文件夹。
- 「近 90 天改 N 次」是从最后一次提交往前数 90 天，不是从今天数，这样同一份代码的分数不随日期变；很久没提交的项目，看到的是最后一次提交之前的活跃度。90 是写死的文字，改了 `churn_days` 后数字是对的，文字不会跟着变。
- 不是 git 仓库时，`node_modules`、`venv`、`vendor`、`dist`、`build`、`target` 这些目录整个不看。
- 自配接口的密钥按接口地址分开存；换了地址要重新填一次密钥。
- Windows 上点「停止深查」是直接结束进程，文件可能来不及标成「没查完」；已经查完的部分在缓存里，接着查不会重花额度。
- 同一个函数里同一类问题只留一条；写在函数外面的代码整个文件算一处。
- `state.json`、`ignore.json` 读不懂时（比如合并冲突留下了标记），会先另存成 `.broken` 再写新的，旧记录要自己从那份里找回。
- 深查只在 Python 和 TypeScript 上验证过。

## 开发

```bash
uv run pytest -q                              # 引擎测试，不调大模型
cd extension && npx vitest run && npx tsc --noEmit
```

`evals/` 下的脚本要调大模型，不带 `--yes` 只打印要调多少次。随扩展带的第三方库见 `THIRD_PARTY_NOTICES.md`。
