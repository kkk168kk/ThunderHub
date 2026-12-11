# CHANGELOG — 改动登记（回退索引）

规则见 [`AGENTS.md`](AGENTS.md)。每次改动提交后在此登记一行，**新条目在最上面**。
用户说"回退到 TH-xxxx"时，按本表用 `git log --grep` 反查提交后 `git revert`，不手填 hash。

| ID | 时间 | 类型 | 改动摘要 | 测试 | 回退命令 |
| --- | --- | --- | --- | --- | --- |
| `TH-20261211-131102-d06a` | 2026-12-11 13:11 | docs(repo) | 新增 `AGENTS.md` 协作规则（提交/唯一ID/测试/重启与验收/回复格式）；新增本 CHANGELOG 登记表 | `test_naming.py` PASS（8 name + 3 kind + 3 new_item）；`test_window_state.py` 11/11 通过 | `git revert $(git log --grep="Change-Id: TH-20261211-131102-d06a" --format=%h -1)` |
