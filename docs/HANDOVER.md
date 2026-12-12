# 交接文档 ·「聚焦」界面改造（2026-12-11 ~ 12）

> 交接对象：接手 Thunder·HUB 前端/桌面交互的下一位开发者。
> 基线提交：`7a43184`（main）。所有改动都在 `CHANGELOG.md` 有登记，可用文末「按 ID 回退」逐条撤。
> 先读：`AGENTS.md`（工作规则）→ `PRODUCT.md`（产品定位）→ `DESIGN.md`（视觉约束）→ 本文。

---

## 1. 一句话现状

桌面启动器 Thunder·HUB 的主窗口已从「纸感网格启动台」换成一套**聚焦面板**（`spotlight/`）：
圆角小窗、呼出即打字搜索、`Tab` 切分类、按住拖动、位置记忆；**编辑类功能（新增/改名/分类/移动/删除）由底栏「管理」在当前浮层内完成**，不再跳转独立管理窗口。

老网格界面没有被删除，仍在 `/`，172 条端到端验收（AC）全部针对它。**两套界面并存**是本次交接最重要的事实。

---

## 2. 本次会话做了什么（按提交顺序）

| 提交 | ID | 内容 | 影响面 |
| --- | --- | --- | --- |
| `96f3bbc` | `TH-20261211-131102-d06a` | 新增 `AGENTS.md`（提交/唯一 ID/测试/重启与验收/回复格式）+ `CHANGELOG.md` | 仓库规则 |
| `b5b845d` | `TH-20261211-132214-9c61` | 老界面：窗口前台直接打字即搜索；添加收藏 `A` → `Alt+A`；呼出后聚焦搜索框；新增 AC-171/172、改写 AC-031 | `app/app.js`、`app/index.html` 行为变更 |
| `8118d4c` | `TH-20261211-214335-ea3c` | 老界面 Google Fonts 改为 `load` 后注入（断网不再卡 30s+） | `app/index.html` |
| `41dd093` | `TH-20261211-214336-efb0` | 新建 `spotlight/` 独立界面 + `server.py` 新增 `/spotlight` 静态路由（302 补斜杠、防目录穿越） | 新目录 + 路由 |
| `7d7f0e4` | `TH-20261211-215611-0780` | 「聚焦」视觉重做：去掉彩色渐变块/计数气泡/类型 chip/嵌套玻璃；下划线分类 Tab；Lucide 图标；新增 `PRODUCT.md`/`DESIGN.md` | 视觉 |
| `2064cb9` | `TH-20261211-215653-4c15` | `.gitignore` 忽略 `.impeccable/`（设计评审快照） | 仓库 |
| `150dccf` | `TH-20261211-221017-a17b` | **主窗口切到 `/spotlight?inapp=1`**；图标加 34px 方框；`Tab/Shift+Tab` 切分类；搜索框放大镜换品牌 logo；新增「管理」能力入口的前置（多窗口桥） | `server.py` + 新界面 + 测试 |
| `b42f3a4` | `TH-20261211-221052-2404` | 补测主窗口地址 `/spotlight?inapp=1` | 测试 |
| `e9cc653` | `TH-20261211-223313-ece7` | 应用内模式「窗口 = 面板」（去壁纸/遮罩），窗口尺寸 680–880 × 520–680 | 视觉/窗口 |
| `b74a04a` | `TH-20261211-230434-d998` | 彻底删掉 `.wall` / `.scrim`：任何模式都只有面板本体 | 视觉 |
| `7a93fd9` | `TH-20261211-232721-0812` | `×` 改关闭；窗口本体 14px 圆角（Win11 DWM / Win10 `SetWindowRgn`）；长按空白拖窗；呼出即聚焦；底栏「管理」打开独立管理窗口 | 交互收尾 |
| `511d621` | `TH-20261212-121142-71f0` | 修复「浮层拖不动」：`/spotlight` 302 保留 `?inapp=1`；`JsApi.drag_window()` 改后台线程轮询光标 + `SetWindowPos`；条目行也允许长按拖、松手不误打开 | 拖拽修复 |
| `7a43184` | `TH-20261212-125233-02fd` | 管理功能并入聚焦浮层：条目菜单（打开所在位置/重命名/移动/两段确认删除）、Tab ＋/右键分类管理、内联添加收藏；测试 42 → 54 | 交互 |

测试从 172 条 AC（老界面）+ 新增 `spotlight_ui.py`（0 → 56 条）两条线并行。

---

## 3. 架构与数据流

```
Thunder Hub.bat  →  pythonw server.py
                       ├─ ThreadingHTTPServer（127.0.0.1:47120，端口 47120–47129 自增兜底）
                       │    ├─ /                     → app/index.html     （老网格界面，AC 验收对象）
                       │    ├─ /spotlight(/)         → spotlight/index.html（新「聚焦」界面）
                       │    ├─ /api/*                → items/cats/settings/icon/launch/orders/…（JSON）
                       │    └─ /api/{import,export,…}→ 备份、导入、打开文件对话框
                       ├─ pywebview 窗口（frameless, js_api=JsApi）
                       │    └─ 加载 http://127.0.0.1:<port>/spotlight?inapp=1
                       └─ pystray 托盘 + 全局热键（默认 alt+d → toggle_window）
```

- **数据文件**：仓库根 `launcher-data.json`（gitignore；`items` / `cats` / `settings`）。
  `settings.win = {x,y,w,h}` 记住窗口位置与尺寸；首次无记录时 `resolve_win_rect()` 居中。
- **单实例**：`_probe_existing()` 探测 47120–47129；已有实例则唤出，不再开第二个。
- **老钩子保留**：`__bathubOnShow()` 仍存在于老界面；`notify_window_shown()` 会优先调
  `window.__spotlight.open()`，没有则回退老钩子。

### 关键文件

| 文件 | 作用 |
| --- | --- |
| `server.py`（~1400 行） | HTTP 服务、窗口/托盘/热键、`JsApi`（隐藏、最大化、拖动、打开管理窗口）、圆角、图标提取 |
| `spotlight/index.html` / `.css` / `.js` | 新界面：搜索、分类 Tab、Lucide 图标、按住拖拽、`?inapp=1` 模式 |
| `spotlight/mock-data.js` | `file://` 直开/无后端时的演示数据 |
| `spotlight/brand-mark.png` | 品牌小图（`app.ico` 导出 52px，页面显示 26px） |
| `app/*` | 老网格界面（管理窗口加载的就是它） |
| `tests/spotlight_ui.py` | 新界面 56 条断言（Playwright，含浮层内管理全流程） |
| `tests/e2e_acceptance.py` | 老界面 172 条 AC（会重写 `docs/qa/evidence/`） |
| `docs/qa/` | 验收标准、测试报告、人工清单、截图证据 |
| `AGENTS.md` / `CHANGELOG.md` | 工作规则 / 逐次改动登记（回退索引） |
| `PRODUCT.md` / `DESIGN.md` | 产品定位与视觉约束（本次新增，改 UI 前必读） |

---

## 4. 实现细节与坑（改之前务必知道）

### 4.1 主窗口为什么是 `/spotlight?inapp=1`

- `main()` 里写死这个 URL；老界面留在 `/`（**不要删**，172 条 AC 与回退都靠它）。
- ⚠️ `/spotlight` → `/spotlight/` 的 302 必须**保留查询串**（server.py 已处理并有断言）：
  早期版本 302 丢掉 `?inapp=1`，导致主窗口实际停在空闲态、页面自己抢 `Alt+D` 与全局热键双触发。
- `?inapp=1` 的语义：页面开局自动打开面板、**不再绑定** `Alt+D`（全局热键由后端负责，避免一次按键切两次）、
  `Esc` 关面板后调用 `window.pywebview.api.hide_window()` 把窗口收回托盘。
- 判断写在 `spotlight.js` 顶部：`new URLSearchParams(location.search).has("inapp")`。
- 浏览器里直接开 `/spotlight`（不带 `inapp`）是老式的「页面内 `Alt+D` 呼出」行为，方便调试。

### 4.2 界面 = 窗口（没有任何背景层）

- `.wall`、`.scrim`、毛玻璃都已删除：窗口不透明，背后没有东西可透，`backdrop-filter` 只会变成装饰性的灰框。
- `.palette` 是 `position: fixed; inset: 0` 的实底容器，`body` 背景 = `--surface`。
- **不要再把壁纸/遮罩/大圆角卡片加回来**——用户为「浮层背后多一个底框」提过两轮，最后就是删干净。

### 4.3 圆角是「窗口本体」裁出来的

- `round_window_corners(hwnd, radius=14)`：
  1. Win11 调 `DwmSetWindowAttribute(DWMWA_WINDOW_CORNER_PREFERENCE=33, DWMWCP_ROUND=2)`；
  2. 同时用 `CreateRoundRectRgn + SetWindowRgn` 做实际裁切（**Win10 只有这条生效**，本机是 19045）；
  3. `win.events.resized` 时重裁；`win.events.loaded` 时首次应用。
- **验证方法（踩过的坑）**：`GetWindowRgn` 必须传入一个由 `CreateRectRgn(0,0,0,0)` 创建的有效 region 句柄，
  传 `NULL`/空指针会返回 0（ERROR），看起来像“没生效”。正确用法 + `PtInRegion` 判定四角/中心：
  实测 `region_type=3 (COMPLEXREGION)`、四角 not-in、中心 in ⇒ 圆角生效。
- **限制**：Win10 的 region 裁切是硬边、无系统投影；想要“带阴影的圆角浮层”只能上透明窗口
  （pywebview `transparent=True` + WebView2 `DefaultBackgroundColor=Transparent`，有黑底风险，未尝试）。

### 4.4 按住拖拽

- 前端：`pointerdown` 在非交互区域（排除 `input,button,a,textarea,select,.tab,.close,.manage,.menu,.row-act`；
  **条目行本身允许拖**，行尾操作钮除外）后，**两条路径任一触发**即调 `window.pywebview.api.drag_window()`：
  ① 按下后立即移动、位移 >4px；② 按住静止 220ms。
  早期版本只有路径②，且 220ms 内移动会取消拖动——用户最常见的「按下就拖」被误判取消，表现为拖不动（2026-12-12 修复）。
  拖动触发后松手产生的 `click` 会被吞掉（`suppressClick`），避免拖完误打开条目。
- 后端 `JsApi.drag_window()`：**后台线程轮询** `GetAsyncKeyState(VK_LBUTTON)` + `GetCursorPos`，
  跟随光标 `SetWindowPos`（NOSIZE|NOZORDER|NOACTIVATE），松开左键即结束（另有 600s 兜底）。
  ⚠️ 不要用回 `ReleaseCapture + PostMessageW(WM_NCLBUTTONDOWN, HTCAPTION)`：本机（Win10 19045 + WebView2）
  上进不了系统移动循环，表现为完全拖不动（2026-12-12 实测）。
- 位置记忆：`win.events.moved += _schedule_save(x=..., y=...)`（0.8s 防抖）；首次无记录居中。
- 真机验证：`python tests\realwin\drag_check.py`（真实窗口「按下立即拖动 + 静止长按拖动 + 位置落盘」三项断言，截图存
  `docs/qa/evidence/realwin/drag-check-*.png`；运行前需退出正在使用的实例）。

### 4.5 浮层内管理模式

- 底栏「管理」→ `setManage(true)`：只切换当前面板状态，按钮变为「完成」，不再调用 `open_manager()` 或跳转 `/`。
- 条目行外包 `.row-wrap`，行尾「⋯」与行点击都打开同一个浮出菜单：打开所在位置、行内重命名、移到分类、两段确认删除；菜单支持 `↑` / `↓` / `Enter`。
- 分类 Tab 的「＋」就地新建；自定义分类 Tab 右键提供重命名与两段确认删除。「全部」和默认分类受保护，不出现在删除菜单中。
- 「添加收藏…」在列表顶部展开内联表单，走现有 `/api/items`；「浏览…」复用 `/api/browse`。
- 管理操作后使用专用 `reload()` 重取 `/api/items` 与 `/api/cats`：**不能复用 `loadData()`**，否则条目删空时会错误回退到演示数据。
- `renderCats()` 必须同时清理 `.tab`、`.tab-add`、`.tab-input`，否则新建／重命名分类后旧输入框会残留（本次实测发现并补了回归断言）。
- 老 `JsApi.open_manager()` 与老网格界面 `/` 仍保留作回退，但不再是聚焦面板的默认管理路径。

### 4.6 图标与字体

- 行内图标是 **Lucide 内联 path**（`terminal / app-window / folder / link / arrow-up-right / file-text`），
  **不走 CDN**：离线与 `file://` 都必须可用。图标装在 34px 方形底块里（9px 圆角、1px 细边），选中才上强调色。
- 搜索框左侧是品牌图 `spotlight/brand-mark.png`（`app.ico` 导出的 52px，显示 26px），**不是放大镜**。
- 老界面的 Google Fonts 已改为 `window.load` 后动态注入（否则断网会卡住 `load`，UI 测试会超时）。

### 4.7 测试里的固定数值（改样式会连带改测试）

- Tab 高 39（轨道 40 含 1px 下边框）、`gap=2px`、左右 padding `10px`、下划线宽度 = 当前 Tab 宽。
- 行高 52、图标位 34×34/圆角 9、搜索框高 58、logo 26px/圆角 7。
- 面板：`radius=0`、`shadow=none`、`border=0`、`backdrop=none`、尺寸 == 视口、无 `.wall/.scrim`。
- `spotlight_ui.py` 用「假 `window.pywebview`」(`add_init_script`) 验证 × 关闭 / 按住拖拽（立即移动 / 静止长按）/ 管理按钮；
  真实窗口行为仍属人工项。

---

## 5. 怎么跑、怎么验

```powershell
# 启动（日常就是双击它）
& "C:\Users\Junyu Zhang\Desktop\ThunderHub\Thunder Hub.bat"

# 测试（项目根目录）
python tests\test_naming.py          # 14 个名称/类型推导用例
python tests\test_window_state.py    # 11 条窗口位置/尺寸记忆（纯函数）
python tests\api_acceptance.py       # 59 条 API/纯函数断言
python tests\ui_regression.py        # 35 条老界面 UI 回归
python tests\spotlight_ui.py         # 56 条新界面（含路由、inapp、浮层内管理、file://）
python tests\e2e_acceptance.py       # 172 条 AC（约 8 分钟，会重写 docs/qa/evidence）
```

人工验收（无头覆盖不到的部分）：

1. `Alt+D` 呼出：窗口应有 **14px 圆角**、直接打字进搜索框、`Tab` 换分类、`↑↓` 选择、`Enter` 打开；
2. 点右上角 `×` 应收回托盘；`Esc` 先清词再关闭；
3. 按住面板空白或条目行立即拖动（或静止按住 0.2s 后再移动）窗口应跟随 → 关掉再呼出，位置应保持（`launcher-data.json → settings.win`）；
4. 底栏「管理」→ 应留在当前浮层并显示「完成」；用行尾「⋯」验证改名／移动／两段确认删除，用 Tab「＋」与右键验证分类管理，用「添加收藏…」验证内联新增与系统文件选择器；按 `Esc` 退出管理模式；
5. 托盘：关闭窗口进托盘、托盘「打开启动台」回来、托盘「退出」结束进程；热键开关与自定义组合键。

⚠️ `e2e_acceptance.py` 每次都会重写 `docs/qa/evidence/*`（20+ 张截图、`results.json`、`ac-table.md`、`test-report.md`）。
提交时若这批改动与本轮无关，先 `git checkout -- docs/qa/evidence docs/qa/test-report.md` 再提交，避免把渲染抖动带进 diff。

---

## 6. 待办 / 建议接手顺序

**P0（先确认现状是否能让用户接受）**
1. 真机验证：圆角是否可见（Win10 region 硬边）、按住拖拽是否顺手、浮层内管理是否符合预期、位置记忆是否生效。
2. 若用户希望「面板浮在桌面上、能看到桌面/毛玻璃」：需要透明窗口方案（`transparent=True` + 页面背景透明 + 面板自身圆角/阴影）。
   **必须先做一版可回退的试验**，WebView2 透明在某些显卡/系统上会渲染成黑底。

**P1（体验缺口）**
3. **拖拽排序**：浮层内管理已覆盖新增/改名/分类/移动/删除，尚未搬入条目与分类拖拽排序（可复用 `/api/order`、`/api/cats/order`）。
4. **真实程序图标**：行内图标可改成 `/api/icon?path=` 的真实图标（需要加载态与失败回退，会影响行高对齐）。
5. **拼音首字母搜索**（当前只匹配名称/路径/分类的字面）。
6. **`Tab` 与无障碍的冲突**：现在 `Tab` 被分类切换占用，焦点遍历被打断；可改 `Ctrl+Tab` 或给 `Tab` 加「焦点在输入框才生效」。

**P2（打磨）**
7. 空状态引导（首次使用提示「按 Alt+D / 直接打字」）、最近使用排序、行内快捷操作（`Enter` 打开后的反馈）。
8. 老界面与新界面的语言/主题同步（新界面只有中英 via 数据源？目前文案硬编码中文）。
9. 窗口阴影（透明窗口方案落地后）：`box-shadow` 或 DWM 阴影。

---

## 7. 明令禁止 / 别踩回去

- 不要把壁纸、压暗遮罩、玻璃卡片、大圆角面板加回来（用户明确否掉两轮）。
- 不要恢复「Tab 里计数气泡 / 行尾类型 chip / 字段标签 / 嵌套卡片」这些装饰胶囊。
- 不要用 CDN 图标/字体作为主界面的依赖（断网必须可用；图标内联 Lucide）。
- 不要删老界面 `/` 与 172 条 AC；新界面稳定前它是回退面。
- 不要直接改 `.agent-teams/`、`.impeccable/` 里的东西（后者已 gitignore）。
- 不要用 `git reset --hard` / `--amend` 改已报告的提交；回退一律 `git revert`（见 `AGENTS.md` 规则二）。

---

## 8. 按 ID 回退（摘几个关键点）

```powershell
# 查某次改动
git log --grep="Change-Id: TH-20261211-232721-0812" --format="%h %s"

# 回退（例：撤销「× 改关闭/圆角/拖拽/管理入口」）
git revert 7a93fd9

# 回退到「窗口=面板」但保留壁纸的那一版
git revert b74a04a

# 完全回到「老界面为主窗口」：依次 revert 150dccf 之后的提交即可（见 CHANGELOG 表）
```

`CHANGELOG.md` 里每一行都有：ID、时间、摘要、测试结果、`git revert` 命令。

---

## 9. 交接检查清单（接手第一小时）

- [ ] 读 `AGENTS.md`、`PRODUCT.md`、`DESIGN.md`、本文；
- [ ] `git log --oneline -12` 对一遍上面的提交表，确认 HEAD = `7a43184` 或其后继；
- [ ] 跑 `test_naming` / `test_window_state` / `api_acceptance` / `ui_regression` / `spotlight_ui`（全绿再动代码）；
- [ ] 双击 `Thunder Hub.bat`，按第 5 节人工验收走一遍；
- [ ] 确认 `launcher-data.json` 里 `settings.win` 是否已有记录（决定下次呼出居中还是原位）；
- [ ] 确认聚焦面板内的管理模式可用；老网格界面仅作保留与回退，继续排期拖拽排序、真实图标等 P1 项。

---

*本文只描述当前状态与决策，不替代 `README`、`DESIGN.md` 与 `docs/qa/acceptance-criteria.md`。*
