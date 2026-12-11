# ThunderHub 验收覆盖统计（t6 收尾）

> 生成时间：2026-12-05  
> 目的：把 t5 报告中 64 条「无法自动验证」里可以在 HTTP API / 纯函数层覆盖的逻辑补上自动化，并给出最终统计与人工验收清单。
>
> **2026-12-11 更新（搜索优先 + 添加快捷键改为 Alt+A）**：AC 总数 170 → **172**（新增 AC-171 Alt+A 添加、AC-172 呼出后搜索框就绪；AC-031 语义改为「直接打字即搜索」）。最新一轮：自动化通过 **116** / 失败 **0** / 无法自动验证 **56** / 共 172，判定 **PASS**（`docs/qa/test-report.md`）。下文第 3、4 节的数字是 t6 历史记录，保留供对照。

## 1. 最终统计

| 指标 | t5（本轮前） | t6（本轮后） | 变化 | 2026-12-11（最新） |
| --- | ---: | ---: | ---: | ---: |
| AC 自动化通过 | 106 | **114** | **+8** | **116** |
| AC 自动化失败 | 0 | **0** | 0 | **0** |
| AC 无法自动验证 | 64 | **56** | **−8** | **56** |
| AC 总数 | 170 | 170 | — | **172** |
| API/纯函数层新增断言 | — | **59 通过 / 0 失败** | **+59** | 59 通过 / 0 失败 |

判定：**PASS**（172 条 AC 全部有执行证据；56 条纯 GUI/系统集成项已逐条列入人工清单并说明原因，未计入通过）。

- 端到端结果：`docs/qa/evidence/results.json`（Chromium，172 条 AC，116 通过 / 0 失败 / 56 manual）
- API/纯函数结果：`docs/qa/evidence/api-results.json`（59 条断言全部通过）
- 详细 AC 明细：`docs/qa/test-report.md`
- 人工验收清单：`docs/qa/manual-checklist.md`

## 2. 新增自动化（tests/api_acceptance.py，59 条断言）

全部在 `%TEMP%\thunderhub-api-*` 临时副本中执行；系统文件对话框本体用测试桩替换，服务端导入/导出逻辑与 HTTP 调用链保持真实。命令：

```powershell
python tests/api_acceptance.py
# API/纯函数断言：59 通过 / 0 失败 / 共 59；仓库源码变化=[]；判定=PASS
```

| 分组 | 覆盖内容 | 断言数 |
| --- | --- | ---: |
| 导出 | `/api/export` 成功、`app=ThunderHub`、`version=1`、items/cats 完整 | 5 |
| 导入往返 | 导出文件重新导入、数据替换、`.bak` 为导入前数据、重启后保持 | 3 |
| 导入边界 | 缺 default 自动补「常用」、损坏 JSON→`bad_file` 且数据不变、打开对话框取消、保存对话框取消 | 4 |
| 分类/条目 | `/api/set-cat` 移动、未知分类回落 default、未知条目 no-op；`/api/cats/delete` 条目迁移、default 保护、未知 id no-op | 7 |
| 排序/颜色/改名 | `/api/cats/order`、`/api/order` 及重启持久化；颜色落盘；分类改名成功/空名/default/未知拒绝 | 8 |
| 设置 | `/api/settings` 写入、重启保持、`autostart` 字段、非法热键组合拒绝、合法组合接受 | 5 |
| 热键解析 | `combo_to_vk`：alt+d、ctrl+shift+k、ctrl+alt+f5、alt+space、ctrl+up、control+d、ctrl+f12、shift+enter；非法组合 5 项 | 13 |
| 纯函数 | `icon_cache_path` MD5、`extract_icon` 缺失返回 None、`default_item_name`（URL 尾斜杠/盘符根/目录）、`detect_kind`（link/folder/app/script/file） | 10 |
| HTTP 状态码 | `/api/icon` 404、launch 不存在 id 404、未知路由 404、坏路径 launch 500 | 4 |

> 说明：系统原生文件选择/保存对话框无法无头操作；测试桩只替换对话框返回值，服务端 `/api/export`、`/api/import` 的真实逻辑未被替换。原生对话框体验仍列入 `manual-checklist.md` E 组。

## 3. 从 manual 重新归类的 8 条 AC

| AC | t5 状态 | t6 状态 | 自动化证据 |
| --- | --- | --- | --- |
| AC-128 设置重启保持 | manual | pass | E2E 设置面板改 3 个开关 + 语言 → 重启 server → `settings` 与开关回显全部保持；autostart 系统项未切换（列入人工清单） |
| AC-130 导出文件 | manual | pass | 测试桩提供保存路径；导出 UTF-8 JSON（app/version/items/cats）与 toast 验证 |
| AC-131 取消保存 | manual | pass | 测试桩返回取消；不生成文件、不改数据、无成功提示 |
| AC-133 导入成功 | manual | pass | 测试桩选择备份；设置关闭、数据替换、toast 数量、`.bak` 生成 |
| AC-134 坏文件导入 | manual | pass | 损坏 JSON → 红色 toast「文件格式不对」、数据不变、不崩溃 |
| AC-135 缺 default 导入 | manual | pass | 自动补 `id=default,name=常用`，界面/归类正常 |
| AC-137 导入后重启 | manual | pass | 重启 server 后备份数据保持、`.bak` 可用于回滚 |
| AC-155 减少动态效果 | manual | pass | `prefers-reduced-motion: reduce`：打赏/引导礼花 0、animation-duration=1e-05s、弹窗与分类切换正常 |

这 8 条的原生系统对话框/窗口观感部分仍保留在人工清单（E/H 组），因此不是「假装通过」：应用侧逻辑已自动化，系统层交互明确交给人工。

## 4. 剩余 56 条人工项（docs/qa/manual-checklist.md）

| 分组 | AC |
| --- | --- |
| 无边框窗口/标题栏 | AC-027、AC-100～AC-108 |
| 系统托盘 | AC-109～AC-112、AC-143 |
| 全局热键 | AC-113～AC-117、AC-120 |
| 开机自启/启动模式/实例 | AC-021～AC-026、AC-028、AC-123～AC-125、AC-167、AC-168 |
| 系统文件对话框/故障 | AC-032、AC-038、AC-127 |
| 真实文件拖放/快捷方式 | AC-045～AC-050、AC-052 |
| 真实启动/资源管理器 | AC-074～AC-077、AC-083 |
| 图标缓存/动效/视觉 | AC-053、AC-056、AC-089、AC-161、AC-163 |
| 边界/重启/关闭行为 | AC-030、AC-126、AC-170 |

清单按「5 分钟快速验收（10 项）」与「完整验收（A–I 组）」组织，每项包含操作步骤、预期现象、失败判定；用户可照着一次点完。

## 5. 完整性与范围

- 本轮新增/修改仅 `tests/` 与 `docs/qa/`：`tests/api_acceptance.py`、`tests/e2e_acceptance.py`（补充 AC-128/155、导出导入 AC 重新归类）、`docs/qa/manual-checklist.md`、`docs/qa/coverage.md`、`docs/qa/test-report.md`、`docs/qa/evidence/*`。
- 未修改 `app/**`、`server.py`、`requirements.txt`、`README*`、`LICENSE`、`docs/qa/acceptance-criteria.md`。
- 测试前后源码哈希（当前 t4 版本）：

| 文件 | SHA256 |
| --- | --- |
| `server.py` | `50113F31A1F53CE711DC6791E069AFB4663BD6C0BC7B470FEC9E74628BDD5207` |
| `app/app.js` | `245FCBCED07C482DBA49651DDBFFC1643A586CBB6BD1081845086E7CA5F605B2` |
| `app/index.html` | `9FB256DB9C0292C7864CC23710E81CBAC9C88EED8B0440F14AC07B1F26C62DAA` |
| `app/style.css` | `C5A91E910221C7DEDE176E130624DF14FFBB325979476291FE31CEB19BE344BC` |
| `README.md` | `2C9D536818273E8A70D3A54CF566AF143BE928819B83F7299DC642A077FD2B75` |
| `LICENSE` | `7BCC359373B6C045402C83F5646438931AF4CD189D570C229807D4AB406E1F05` |
| `requirements.txt` | `527CFB49B4E78E97735AF2928B874D177C340B806C19807BAB653F23A35E86D3` |
| `docs/qa/acceptance-criteria.md` | `7D4E66EFF1DB8657BF6DC0066306738EC95D6F7430D51D7BB3648DC04FD78F57` |

- 两套测试均在临时副本执行并清理；仓库 `launcher-data.json` 测试前后均不存在，`.icons` 文件数均为 0；`api-results.json` 记录 `repo_changed=[]`。
