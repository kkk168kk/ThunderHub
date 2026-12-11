# AGENTS.md — 协作规则（Thunder·HUB）

本文件是本仓库所有 AI 协作者（Codex / Claude / DSH 等）的强制工作规则。每次动手前先读完，按这里的流程执行；与本文件冲突的临时要求，先向用户确认再破例。

- 仓库根目录：`C:\Users\Junyu Zhang\Desktop\ThunderHub`
- 技术栈：Python 3.10+（`server.py`，标准库 `ThreadingHTTPServer` + pywebview 窗口 + pystray 托盘）＋ 无构建的静态前端（`app/index.html`、`app/app.js`、`app/style.css`）
- 服务地址：`http://127.0.0.1:47120/`（端口固定，改端口需先问）
- 用户数据：`launcher-data.json`（已在 `.gitignore`，只在本机，不提交、不改写真实数据）

---

## 规则一：每次改动必须提交（commit）

1. **一次改动 = 一个 commit**，改完立刻提交，不许攒批、不许"等下次一起提交"。
2. 一个 commit 只装本次改动涉及的文件；顺手做的格式化/无关重构必须拆成单独 commit，并在回复里说明。
3. commit message 固定格式（中文摘要）：

   ```
   <type>(<scope>): <一句话摘要>

   Change-Id: TH-<YYYYMMDD>-<HHMMSS>-<4位hex>
   Test: <实跑的测试命令及结果>
   ```

   - `<type>`：`feat` / `fix` / `docs` / `test` / `refactor` / `chore` / `revert`
   - `<scope>`：`server` / `ui` / `app` / `tests` / `docs` / `repo`
4. **默认只在本地 commit，不 push**；用户明确说"推送/上传"才 `git push`。
5. 禁止改写已报告过的历史：不 `--amend`、不 `git reset --hard` 已报告的提交、不 `force push`。"回退"一律走 `git revert`（见规则二）。
6. 提交前必须确认 `git status` 只剩本次改动，且 `launcher-data.json`、`.webview2/`、`.icons/`、`__pycache__/` 没被 `git add` 进来。

---

## 规则二：每次改动给一个唯一 ID（用户凭 ID 回退）

1. **ID 格式**：`TH-<YYYYMMDD>-<HHMMSS>-<4位hex>`，例：`TH-20261211-131102-d06a`。
   - 生成前先查重：`Select-String -Path CHANGELOG.md -Pattern "<新ID>"`，命中就重抽 4 位 hex。
   - 时间取本机当前时间；同一改动从提交到回退全程复用同一个 ID，不换号。
2. **ID 必须落在三处，缺一不可**：
   - commit message 的 `Change-Id:` trailer；
   - `CHANGELOG.md` 顶部新增一行登记（新条目在最上面）；
   - 回复给用户的第一行。
3. `CHANGELOG.md` 表头固定为：`ID | 时间 | 类型 | 改动摘要 | 测试 | 回退命令`。
   回退命令列写 ID 反查形式，**不要手填 hash**（避免回填 hash 导致的二次提交）：

   ```
   git revert $(git log --grep="Change-Id: TH-xxxx" --format=%h -1)
   ```
4. **回退流程**（用户说"回退到 TH-xxxx"时执行）：

   1. 用 `git log --grep="Change-Id: TH-xxxx" --format=%h %s` 找到目标 commit，把命中的 hash/摘要复述给用户确认范围；
   2. `git revert --no-edit <hash>`（撤销该次改动，保留全部历史）；
   3. 按规则三跑测试，全绿后提交；
   4. **回退本身也是一次改动** → 重新生成 ID、登记 CHANGELOG、commit、按规则四报告。
5. 找不到该 ID（没登记/没提交）时如实说"这个 ID 不在 CHANGELOG 里"，不要猜一个相近提交去 revert。

---

## 规则三：改了就写测试，全绿才算做完

1. **任何改动都必须有测试覆盖**：新增/修改功能要新增或更新 `tests/` 下对应用例；只改文档、样式、注释也要跑必跑集，并在回复里贴命令与结果。
2. 测试是自跑脚本（**不是 pytest**，本机没装 pytest），在项目根目录用 `python` 直接执行：

   | 层级 | 命令 | 何时必跑 |
   | --- | --- | --- |
   | 必跑集 | `python tests\test_naming.py`、`python tests\test_window_state.py` | 任何改动（含纯文档） |
   | API / 纯函数 | `python tests\api_acceptance.py` | 动了 `server.py`、接口、数据格式、设置持久化 |
   | UI 回归 | `python tests\ui_regression.py`（需 Playwright + Chromium） | 动了 `app/` 的交互、DOM、样式、多语言 |
   | 端到端验收 | `python tests\e2e_acceptance.py`（需 Playwright） | 动了验收相关逻辑、或声称功能级完成时 |
   | 真机 | `python tests\realwin\run_realwin.py` | 动了窗口/托盘/热键/WebView2/文件对话框（会真开窗口，需桌面前台） |
3. 硬性约束：
   - 不许删用例、不许跳过用例、不许放宽断言来"变绿"；
   - 无头环境验证不了的项必须如实标 `manual` + 原因，**不得记为通过**；
   - 测试只允许在 `%TEMP%` 副本里跑，不得改仓库源码或用户真实 `launcher-data.json`。
4. **有任何一条失败，不许说"做完了"**：必须报告「哪些失败 + 报错摘要 + 怀疑原因 + 下一步方案」。
5. 汇报测试结果要写数字：如「`test_naming.py` 12/12 通过、`api_acceptance.py` 59/59 通过」。

---

## 规则四：每次调整必须回答「要不要重启」和「打开哪里验收」

1. **重启判定表**（回复里必须二选一明确回答，并写清怎么重启）：

   | 改了什么 | 要不要重启 | 具体怎么做 |
   | --- | --- | --- |
   | `app/*.js`、`app/*.css`、`app/index.html` | 不用重启进程 | 关闭窗口（收进托盘）后按 `Alt+D` 或点托盘图标重新打开；样式/脚本没生效说明被缓存 → 完全退出后重开 `Thunder Hub.bat` |
   | `server.py`（后端/接口） | **必须完全重启** | 托盘图标右键 → 退出（或任务管理器结束 `pythonw.exe`）→ 确认 `Get-NetTCPConnection -LocalPort 47120` 无监听 → 双击 `C:\Users\Junyu Zhang\Desktop\ThunderHub\Thunder Hub.bat` |
   | 热键 / 开机自启 / 托盘行为 | **必须完全重启**后生效 | 同上 |
   | `requirements.txt`（依赖） | 必须重启 | 先 `python -m pip install -r requirements.txt`，再完全重启 |
   | `launcher-data.json` 字段格式 | 必须重启 | 建议先「导出备份」，再重启验证旧数据能读 |
   | `docs/`、`tests/`、`README*.md`、`AGENTS.md` | 不用重启 | 纯文档，不影响运行 |

2. **验收入口必须给完整绝对路径 / URL**，不许只说"页面上"或"文件里"：

   | 验收对象 | 打开这个（完整路径） |
   | --- | --- |
   | 界面/功能（推荐） | `http://127.0.0.1:47120/`（服务没起就先双击 `C:\Users\Junyu Zhang\Desktop\ThunderHub\Thunder Hub.bat`）⚠️ 直接双击 `app\index.html` **不能验收**（没有后端 API） |
   | 前端结构 | `C:\Users\Junyu Zhang\Desktop\ThunderHub\app\index.html` |
   | 前端交互 | `C:\Users\Junyu Zhang\Desktop\ThunderHub\app\app.js` |
   | 前端样式 | `C:\Users\Junyu Zhang\Desktop\ThunderHub\app\style.css` |
   | 后端逻辑 | `C:\Users\Junyu Zhang\Desktop\ThunderHub\server.py` |
   | 用户数据 | `C:\Users\Junyu Zhang\Desktop\ThunderHub\launcher-data.json` |
   | 测试证据 | `C:\Users\Junyu Zhang\Desktop\ThunderHub\docs\qa\test-report.md`、`docs\qa\evidence\results.json`、`docs\qa\evidence\*.png` |
   | 真实窗口记录 | `C:\Users\Junyu Zhang\Desktop\ThunderHub\docs\qa\realwin-report.md` |
   | 手工验收清单 | `C:\Users\Junyu Zhang\Desktop\ThunderHub\docs\qa\manual-checklist.md` |

3. 验收说明要能照着做：写「打开 X → 点/输入 Y → 应看到 Z」，1～3 步，别写"自行确认功能正常"。

---

## 规则五：回复格式（分点罗列，固定顺序）

每条回复按下面顺序分点写，**不要写大段散文**，不要漏项：

```
ID：TH-20261211-131102-d06a
提交：<短 hash> <commit 摘要>
测试：<命令> → 通过 x / 失败 y（全绿才允许写"完成"）
改动明细：
  1. <文件/模块>：改了什么，为什么
  2. ...
是否需要重启：
  - 前端：需要/不需要，具体怎么做
  - 后端：需要/不需要，具体怎么做
验收打开：<完整绝对路径或 URL> → 操作步骤 → 预期结果
回退方式：说"回退到 TH-xxxxxxxx-xxxxxx-xxxx"，我会 git revert 对应提交并重新跑测试
未覆盖 / 风险：<没有就说"无"；有就一条一条列清>
```

1. 每一点都要具体到文件或命令，不写"已优化""已修复"这种没信息量的结论。
2. 失败、部分完成、需要用户决策的，单独用一条列在最前面，别藏在末尾。
3. 用户追问时仍沿用同一 ID，不要重新编号。

---

## 边界与禁止事项

1. 不修改、不提交用户真实数据 `launcher-data.json`；测试只用 `%TEMP%` 副本。
2. 不动 `.git/` 内部文件；不改写已报告历史；不 force push；不擅自 push。
3. 不做与本次需求无关的重构、依赖升级、格式化；要做必须先单独说明并由用户点头。
4. 端口固定 `47120`；改端口、改数据文件格式、删数据等破坏性操作前必须先问。
5. `Thunder Hub.bat` 只能 ASCII（cmd 按 ANSI 读），别往里加中文/括号。
6. 回复语言跟随用户：默认中文。

---

## 常用命令速查

```powershell
# 启动（推荐）
double-click "C:\Users\Junyu Zhang\Desktop\ThunderHub\Thunder Hub.bat"
# 确认服务在跑
Get-NetTCPConnection -LocalPort 47120 -ErrorAction SilentlyContinue
# 确认进程已退出（重启前）
Get-Process pythonw,python -ErrorAction SilentlyContinue

# 测试
python tests\test_naming.py
python tests\test_window_state.py
python tests\api_acceptance.py
python tests\ui_regression.py
python tests\e2e_acceptance.py
python tests\realwin\run_realwin.py

# 按 ID 找提交 / 回退
git log --grep="Change-Id: TH-20261211-131102-d06a" --format="%h %s"
git revert --no-edit <hash>
```
