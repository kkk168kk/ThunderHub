# ThunderHub 真机验收报告（真实 WebView2 窗口 + Win32）

> 目的：补上 `docs/qa/manual-checklist.md` 里 56 条「无头环境无法自动验证」的 GUI / 系统集成项。
> 方法：在本机交互式桌面会话（Session 6）里用 `pythonw.exe` 启动**真实无边框 WebView2 窗口**，通过
> WebView2 远程调试（CDP）驱动真实页面 + Win32（EnumWindows / GetWindowRect / SetWindowPos /
> SendInput / 键盘事件）读取和操作真实窗口状态。
> 代码基线：`ThunderHub` 工作副本（t2/t4 修复后版本）；测试在 `%TEMP%` 沙箱副本执行，未污染仓库数据。

## 1. 结论总览

| 项 | 结果 | 说明 |
| --- | --- | --- |
| Q1 首个窗口 / 标题栏 / 数据文件 | ✅ PASS | 无边框窗口、品牌 logo、搜索、语言、设置、最小化/最大化/关闭齐全；首次动作后生成 `launcher-data.json` |
| Q2 最小化 / 最大化 / 还原 / 最小尺寸 | ✅ PASS | 见 §2.2 |
| Q3 关闭收进托盘 | ✅ PASS | 窗口隐藏、进程存活 |
| Q4 托盘图标与右键菜单 | ✅ PASS | 通知区可见品牌图标（奶油底黑 T + 右上红点）；左键唤出窗口；右键菜单恰为「打开启动台」「退出」；点「退出」进程结束 |
| Q5 全局热键 Alt+D | ✅ PASS | 隐藏态可呼出、再按可隐藏 |
| Q6 真实启动 .bat | ✅ PASS | UI 添加 → 自动识别「脚本」→ 单击卡片 → 真实执行并写出标记文件 |
| Q8 分类弹窗（真实 WebView2） | ✅ PASS | 新建/重命名弹窗在真机页面立即出现，预填/聚焦/全选正常，保存后 UI 与落盘一致 |
| Q9 导出系统对话框 | ✅ PASS | 原生保存对话框出现，标题「导出数据 / Export data」，默认文件名 `thunderhub-backup.json` |
| 开机自启 | ✅ PASS | Startup 目录出现 `ThunderHub.lnk`，关闭开关后移除，目录恢复原状 |
| Q10 窗口尺寸/位置记忆 | ✅ 复验通过 | 「最小化 → 关闭 → 重启」不再跑到屏幕外；历史污染数据自动回退屏内（见 §3 BUG-1 修复复验） |

## 2. 实测证据

### 2.1 首屏与标题栏（Q1）

真实窗口 `GetWindowRect` = `1025x643`，标题「Thunder·HUB 启动台」，标题栏控件实测可见：
`#tbLang` 34×48、`#tbSettings` 46×48、`#tbMin` 46×48、`#tbMax` 46×48、`#tbClose` 46×48，
品牌 logo 73×43，搜索框可见。截图：`evidence/realwin/Q1-first-screen.png`。

首次启动**不会**立即生成 `launcher-data.json`（懒创建，符合现状实现）；完成一次分类新建后文件生成，
内容含 `items` / `cats`（`default=常用`）/ `settings`。

### 2.2 窗口操作（Q2）

| 操作 | 实测 |
| --- | --- |
| 最小化 | `IsIconic=True`，任务栏可见 |
| 还原 | `IsIconic=False`，rect 回到 76,76 1025x643 |
| 最大化 | rect = `0,0 2560x1400`，与工作区完全一致（不遮挡任务栏） |
| 再次点击最大化按钮 | 还原回 76,76 1025x643 |
| `SetWindowPos` 请求 400×300 | 被系统钳制为 **760×480**（与 `min_size=(760,480)` 一致） |

截图：`evidence/realwin/Q2-minimized-taskbar.png`、`Q2-maximized.jpg`、`Q2-min-size.png`。

### 2.3 关闭进托盘（Q3）

点击 `#tbClose`（tooltip「收进系统托盘」）后：窗口不可见、`pythonw` 进程存活、HTTP 端口仍可用，
热键可再次呼出 —— 符合「关闭只收进托盘」的设计。截图：`evidence/realwin/Q3-closed-to-tray.png`、`Q3-reopened-from-tray.png`。

### 2.4 全局热键（Q5）

窗口隐藏状态下发送 `Alt+D`（系统级键盘事件）：窗口重新出现（`IsWindowVisible=True`）；
再按一次：窗口消失。截图：`evidence/realwin/Q5-hotkey-shown.png`、`Q5-hotkey-hidden-taskbar.png`。

### 2.5 真实启动 .bat（Q6）

UI 添加 → 检测行显示「识别为 → 脚本」→ 卡片生成「probe-bat」→ 单击卡片 → `%TEMP%` 沙箱内
标记文件被真实写出（`probe-marker.txt` = `ok`）。说明 `launch()` 的真实进程启动链路可用。

### 2.6 分类弹窗（Q8，真实 WebView2）

在真实窗口页面内右键分类 →「重命名分类」：

| 断言 | 结果 |
| --- | --- |
| 新建分类弹窗立即出现、输入框宽 ≥200px | ✅（`#catNameInput` 418×44） |
| 输入框自动聚焦、Enter 保存 | ✅ |
| 新分类出现在侧边栏且落盘 | ✅ |
| 右键菜单在弹窗出现前已关闭 | ✅ |
| 重命名弹窗预填原名并全选、聚焦 | ✅ |
| 改名后 UI 与 `launcher-data.json` 一致 | ✅ |

截图：`evidence/realwin/Q8-real-webview-rename.jpg`。

### 2.7 导出系统对话框（Q9）

设置 →「导出…」→ 原生保存对话框弹出，标题「导出数据 / Export data」，
文件名框实测 `thunderhub-backup.json`，`Esc` 可取消。（该场景截图为整屏、含个人桌面信息，未随仓库上传；对话框标题与默认文件名已在上一行记录。）

### 2.8 开机自启

| 步骤 | 实测 |
| --- | --- |
| 记录原状 | Startup 目录 5 项 |
| 打开开关 | 出现 `ThunderHub.lnk`（6 项） |
| 关闭开关 | 移除 `ThunderHub.lnk`（回到 5 项，原状） |

## 3. BUG-1（FAIL，P1）：窗口位置记忆被最小化污染，重启后窗口跑到屏幕外

**复现（确定性 100%）**

1. 全新启动，窗口正常（实测 304,304 1025x643）
2. 点标题栏「最小化」→ `launcher-data.json` 立即写入 `"win": {"x":-21333,"y":-21333}`
3. 还原窗口，再点关闭（收进托盘）→ 保存 `{"x":-21333,"y":-21333,"w":1025,"h":642}`
4. 重启程序 → `GetWindowRect` 实测 `-21333,-21333 1010x605`：窗口"存在且 visible"，但完全在屏幕外

**影响**：用户的常见路径（最小化过、之后关闭/重启）会导致下次启动看不到窗口，
只有 `Alt+D` 也没有意义（窗口在屏幕外），只能手改 JSON 才能恢复。属于"打开像坏了"级别。

**根因**：`server.py`
- `win.events.moved += lambda x, y: _schedule_save(x=x, y=y)` 直接存原始坐标，未过滤 Windows 最小化哨兵值（-21333 / -32000）；
- `_restore_pos()` 直接 `win.move(int(wx), int(wy))`，未校验坐标是否落在任一显示器工作区内。

**状态**：已由 dev 修复（t8），并由 captain 在真实窗口复验通过：

| 复验项 | 修复前 | 修复后 |
| --- | --- | --- |
| 最小化后的 `settings.win` | `{"x":-21333,"y":-21333}` | `{"w":1040,"h":680,"x":760,"y":360}`（保留上次合法坐标，无哨兵） |
| 还原 + 关闭后的 `settings.win` | `{"x":-21333,...}` | `{"w":1025,"h":642,"x":760,"y":360}` |
| 重启后的窗口位置 | `-21333,-21333`（屏外不可见） | `760,360 1010x605`，屏内可见且与记忆一致 |
| 历史已污染数据（x/y=-21333）重启 | 窗口出现在屏外 | 自动回退到屏内 `760,360`，界面正常可用 |

修复要点：保存侧过滤 `x/y ≤ -20000` 的哨兵事件并保留上次合法坐标；恢复侧校验目标矩形与当前显示器工作区是否有交集
（多屏负坐标合法、拔掉副屏才回退居中）；DPI 坐标换算统一（逻辑 ↔ 物理）；抽出
`valid_win_rect / sanitize_win_rect / center_win_rect / resolve_win_rect / merge_win_event` 纯函数并补单测
`tests/test_window_state.py`（11/11）。回归：`api_acceptance` 59/59、`ui_regression` 35/35、`e2e_acceptance` PASS。

（该问题的复现截图为整屏、含个人桌面信息，未随仓库上传；关键数值见本节表格。）

## 4. 补充验证：系统托盘（Q4，全部通过）

在任务栏露出状态下截图并放大定位通知区：

| 断言 | 实测 |
| --- | --- |
| 通知区出现品牌图标 | ✅ 奶油底、黑「T」、右上红点的图标，与 `_tray_image()` 绘制一致 |
| 左键点击图标唤出主窗口 | ✅ 隐藏后点击，窗口重新出现（标题「Thunder·HUB 启动台」） |
| 右键菜单项 | ✅ 恰为两项：「打开启动台」「退出」 |
| 点「退出」结束进程 | ✅ 点击后 `pythonw` 进程退出 |

证据：`evidence/realwin/tray-icon.png`、`tray-menu.png`。

> 补充说明：托盘图标位于通知区（非溢出区）。此前「按钮计数无变化」是因为 `TB_BUTTONCOUNT`
> 对该区域图标不反映增量，改用截图 + 实际点击后确认。

## 5. 仍未验证 / 无法验证

| 项 | 原因 |
| --- | --- |
| 「关闭窗口时直接退出」（Alt+F4 路径） | 该开关只在原生 `closing` 事件生效；合成的 Alt+F4 未触发 pywebview 的 closing 事件，无法判定，标为未验证（非失败） |
| 真实资源管理器拖放（Q7） | 浏览器合成拖放不含真实文件路径，需真人从资源管理器拖入 |
| WebView2 缺失回退浏览器 / 依赖安装失败提示 | 需构造缺失运行时环境 |

## 5. 复现命令

```powershell
# 起真机沙箱（副本 + CDP）
$dst="$env:TEMP\th-realwin"; # 复制 app\ 与 server.py 到 $dst
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=9222"
Start-Process "C:\Python312\pythonw.exe" -ArgumentList "$dst\server.py" -WorkingDirectory $dst
# 窗口状态
[W]::GetWindowRect($hwnd, [ref]$r); [W]::IsIconic($hwnd)
# 位置记忆污染复现：最小化 → 关闭 → 重启，读 $dst\launcher-data.json 的 settings.win
```
