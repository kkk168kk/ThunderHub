# Thunder·HUB「聚焦」界面（实验）

一个参照 Apple / macOS（Spotlight、Command+空格 聚焦、Liquid Glass）视觉语言重做的新界面：
按 `Alt+D` 像呼出聚焦搜索那样弹出一块毛玻璃面板，搜索框下面还有一个**小面板**——
横向分类 Tab + 当前分类的内容。

> 这是**独立实验**：`spotlight/` 自成一体，不改动现有 `app/` 界面。老界面照常使用。

## 怎么打开

| 方式 | 打开这个 | 数据来源 |
| --- | --- | --- |
| 直接看（最快） | 双击 `spotlight/index.html` | `mock-data.js` 里的演示数据 |
| 接真实数据 | 先启动 `Thunder Hub.bat`，再访问 `http://127.0.0.1:47120/spotlight` | 服务端 `/api/items`、`/api/cats`（即你的 `launcher-data.json`） |

两种方式都不需要构建、不依赖网络（字体用系统 SF 字体栈，壁纸是纯 CSS 渐变）。

## 交互

| 操作 | 结果 |
| --- | --- |
| `Alt+D` | 呼出 / 收起聚焦浮层（呼出即聚焦搜索框） |
| 直接打字 | 随时开始搜索，不用先点搜索框 |
| `←` `→` | 横向切换分类 Tab（含「全部」，循环） |
| `↑` `↓` | 在结果里上下选择（循环） |
| `Enter` | 打开选中项（演示数据只弹提示；接真实数据时调用 `/api/launch`） |
| `Esc` | 有关键词先清空，再按一次关闭浮层 |
| 点击遮罩 | 关闭浮层 |
| 点击 Tab / 行 | 切换分类 / 打开条目 |

搜索会同时匹配**名称、路径、所属分类**，命中的片段用 `<mark>` 高亮；Tab 上的计数会随关键词实时变化。

## 视觉语言（Apple 风格的具体落点）

- **玻璃**：面板 `backdrop-filter: blur(46px) saturate(190%)`，背景半透明（亮色 0.62 / 暗色 0.62），叠加发丝描边 `1px` 与顶部 1px 高光，模拟玻璃边缘反光。
- **形状与阴影**：26px 主面板圆角、20px 小面板、14px 行；三层阴影（远环境光 + 近接触影 + 内高光）拉开层次。
- **字体**：`-apple-system / SF Pro Display / SF Pro Text / PingFang SC` 系统栈，标题字重 600–700、字距 `-0.01em`，正文清晰克制。
- **分段控件**：分类 Tab 是 iOS/macOS 的分段控件形态——半透明轨道 + 白底滑块，滑块用 `left/width` 过渡平移。
- **动效**：呼出时 `translateY(-14px) + scale(0.975) + blur(10px)` → 归位，320ms `cubic-bezier(0.16, 1, 0.3, 1)`；列表行 26ms 错峰入场；背景色块 26s 缓慢漂移。
- **适配**：`prefers-color-scheme` 亮/暗色、`prefers-reduced-motion` 关闭漂移与过渡、`prefers-contrast: more` 提高描边对比；小屏隐藏底部按键提示。
- **可达性**：`role="dialog"`、`role="tablist"/"tab"`、`aria-selected`、`aria-live` 计数播报、`:focus-visible` 焦点环。

## 文件

```
spotlight/
  index.html      结构：壁纸 / 空闲提示 / 浮层（搜索框 + 小面板 + 按键提示） / toast
  spotlight.css   全部视觉：设计令牌、玻璃、分段控件、列表、动效与无障碍适配
  spotlight.js    数据加载（真实 API → 演示数据回退）、搜索过滤、Tab 切换、键盘与鼠标交互
  mock-data.js    演示数据（4 个分类 / 10 个条目）
```

## 测试

```powershell
python tests\spotlight_ui.py
```

15 条断言，覆盖呼出/收起、聚焦、毛玻璃计算样式、Tab 与内容联动、过滤与高亮、键盘操作、空结果、暗色、减少动态效果、无 JS 异常。
截图输出到 `docs/qa/evidence/spotlight/`。

## 下一步（需要产品确认）

1. **把 `Alt+D` 真正接上这个浮层**：现在 `Alt+D` 仍只切换老主窗口。可选做法 A：浮层叠加在老窗口之上（保留网格）；做法 B：主窗口整体换成这套聚焦界面。
2. **结果动作补全**：接 `/api/launch`、右键「打开所在位置」、最近使用排序、拼音首字母匹配。
3. **图标**：改用后端 `/api/icon` 提取的真实程序图标（现在是渐变字牌占位）。
