# CHANGELOG — 改动登记（回退索引）

规则见 [`AGENTS.md`](AGENTS.md)。每次改动提交后在此登记一行，**新条目在最上面**。
用户说"回退到 TH-xxxx"时，按本表用 `git log --grep` 反查提交后 `git revert`，不手填 hash。

| ID | 时间 | 类型 | 改动摘要 | 测试 | 回退命令 |
| --- | --- | --- | --- | --- | --- |
| `TH-20261211-215653-4c15` | 2026-12-11 21:56 | chore(repo) | `.gitignore` 忽略 `.impeccable/`（impeccable 设计评审快照，仅本地） | `test_naming.py` PASS（8 name + 3 kind + 3 new_item）；`test_window_state.py` 11/11 通过 | `git revert $(git log --grep="Change-Id: TH-20261211-215653-4c15" --format=%h -1)` |
| `TH-20261211-215611-0780` | 2026-12-11 21:56 | feat(ui) | 重做 `spotlight/` 视觉：去彩色渐变图标块/计数气泡/类型 chip/字段标签与嵌套玻璃，改单层结构 + 下划线分类 Tab（2px 间隙、10px 内边距、下划线等宽）+ Lucide 线性图标 + 中性灰阶壁纸；新增 `PRODUCT.md`/`DESIGN.md`；测试 22 → 26 条 | `spotlight_ui.py` 26/26；`ui_regression.py` 35/35；`api_acceptance.py` 59/59；`test_naming.py` PASS；`test_window_state.py` 11/11 | `git revert $(git log --grep="Change-Id: TH-20261211-215611-0780" --format=%h -1)` |
| `TH-20261211-214336-efb0` | 2026-12-11 21:43 | feat(ui) | 新增独立「聚焦」界面 `spotlight/`（Apple 风格毛玻璃；`Alt+D` 呼出、搜索框下小面板含横向分类 Tab 与分类内容）；`server.py` 新增 `/spotlight` 静态路由（302 补斜杠、拦截目录穿越）；新增 `tests/spotlight_ui.py` 22 条断言 | `spotlight_ui.py` 22/22；`ui_regression.py` 35/35；`api_acceptance.py` 59/59；`test_naming.py` PASS；`test_window_state.py` 11/11；`e2e_acceptance.py` 116 通过 / 0 失败 / 56 manual / 172（PASS） | `git revert $(git log --grep="Change-Id: TH-20261211-214336-efb0" --format=%h -1)` |
| `TH-20261211-214335-ea3c` | 2026-12-11 21:43 | fix(app) | 网络字体（Google Fonts）改为页面 `load` 后注入：断网/离线时不再被样式表拖住加载（旧版离线白等 30s+），离线按本机字体栈回退；`docs/qa` 证据按当前状态重跑 | `ui_regression.py` 35/35；`e2e_acceptance.py` 116 通过 / 0 失败 / 56 manual / 172（判定 PASS）；`api_acceptance.py` 59/59 | `git revert $(git log --grep="Change-Id: TH-20261211-214335-ea3c" --format=%h -1)` |
| `TH-20261211-132214-9c61` | 2026-12-11 13:22 | feat(ui) | 窗口前台时直接打字即搜索（按 `A` 不再误弹添加层）；添加收藏快捷键改 `Alt+A`；热键/托盘呼出后搜索框自动聚焦并全选旧词；新增 AC-171/172、改写 AC-031；e2e 数据污染判定改为「测试前后对比」 | `ui_regression.py` 35/35；`api_acceptance.py` 59/59；`test_naming.py` PASS；`test_window_state.py` 11/11；`e2e_acceptance.py` 116 通过 / 0 失败 / 56 manual / 172，判定 PASS | `git revert $(git log --grep="Change-Id: TH-20261211-132214-9c61" --format=%h -1)` |
| `TH-20261211-131102-d06a` | 2026-12-11 13:11 | docs(repo) | 新增 `AGENTS.md` 协作规则（提交/唯一ID/测试/重启与验收/回复格式）；新增本 CHANGELOG 登记表 | `test_naming.py` PASS（8 name + 3 kind + 3 new_item）；`test_window_state.py` 11/11 通过 | `git revert $(git log --grep="Change-Id: TH-20261211-131102-d06a" --format=%h -1)` |
