# CHANGELOG — 改动登记（回退索引）

规则见 [`AGENTS.md`](AGENTS.md)。每次改动提交后在此登记一行，**新条目在最上面**。
用户说"回退到 TH-xxxx"时，按本表用 `git log --grep` 反查提交后 `git revert`，不手填 hash。

| ID | 时间 | 类型 | 改动摘要 | 测试 | 回退命令 |
| --- | --- | --- | --- | --- | --- |
| `TH-20261212-132646-c924` | 2026-12-12 13:26 | revert(ui) | 按用户要求整体回退到 `TH-20261211-132214-9c61`（`b5b845d`）：一次性 revert 其后 14 个提交（`8118d4c..205f357`），移除「聚焦」浮层界面、`spotlight/`、`PRODUCT.md`/`DESIGN.md`/`docs/HANDOVER.md` 及配套测试，主窗口回到老网格界面；回退后工作树与 `b5b845d` 逐文件一致（`git diff b5b845d` 为空） | `test_naming.py` PASS（8 name + 3 kind + 3 new_item）；`test_window_state.py` 11/11；`api_acceptance.py` 59/59（PASS）；`ui_regression.py` 35/35；`e2e_acceptance.py` 116 通过 / 0 失败 / 56 manual / 172（判定期内唯一异常：测试运行中用户真实窗口移动写入 `settings.win` 触发数据看门狗，源码与仓库数据经比对无变化；二次重跑被用户中止） | `git revert $(git log --grep="Change-Id: TH-20261212-132646-c924" --format=%h -1)` |
| `TH-20261211-132214-9c61` | 2026-12-11 13:22 | feat(ui) | 窗口前台时直接打字即搜索（按 `A` 不再误弹添加层）；添加收藏快捷键改 `Alt+A`；热键/托盘呼出后搜索框自动聚焦并全选旧词；新增 AC-171/172、改写 AC-031；e2e 数据污染判定改为「测试前后对比」 | `ui_regression.py` 35/35；`api_acceptance.py` 59/59；`test_naming.py` PASS；`test_window_state.py` 11/11；`e2e_acceptance.py` 116 通过 / 0 失败 / 56 manual / 172，判定 PASS | `git revert $(git log --grep="Change-Id: TH-20261211-132214-9c61" --format=%h -1)` |
| `TH-20261211-131102-d06a` | 2026-12-11 13:11 | docs(repo) | 新增 `AGENTS.md` 协作规则（提交/唯一ID/测试/重启与验收/回复格式）；新增本 CHANGELOG 登记表 | `test_naming.py` PASS（8 name + 3 kind + 3 new_item）；`test_window_state.py` 11/11 通过 | `git revert $(git log --grep="Change-Id: TH-20261211-131102-d06a" --format=%h -1)` |
