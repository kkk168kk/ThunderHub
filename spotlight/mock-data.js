/* 演示数据：单独打开 spotlight/index.html 时使用。
   被 server.py 的 /spotlight 路由提供服务时，spotlight.js 会优先读取 /api/items 与 /api/cats。 */
window.TH_SPOTLIGHT_MOCK = {
  cats: [
    { id: "default", name: "常用" },
    { id: "work", name: "工作" },
    { id: "ai", name: "AI 工具" },
    { id: "life", name: "生活" }
  ],
  items: [
    {
      id: "i1", name: "每日备份", path: "C:\\Users\\Junyu Zhang\\Desktop\\ThunderHub\\tools\\backup-daily.bat",
      kind: "script", cat: "work"
    },
    {
      id: "i2", name: "Figma", path: "C:\\Program Files\\Figma\\Figma.exe",
      kind: "app", cat: "work"
    },
    {
      id: "i3", name: "项目文件夹", path: "D:\\Work\\thunderhub",
      kind: "folder", cat: "work"
    },
    {
      id: "i4", name: "Claude", path: "https://claude.ai",
      kind: "link", cat: "ai"
    },
    {
      id: "i5", name: "ChatGPT", path: "https://chatgpt.com",
      kind: "link", cat: "ai"
    },
    {
      id: "i6", name: "本地大模型启动器", path: "C:\\AI\\ollama-launch.bat",
      kind: "script", cat: "ai"
    },
    {
      id: "i7", name: "Photoshop", path: "C:\\Program Files\\Adobe\\Photoshop 2026\\Photoshop.exe",
      kind: "app", cat: "life"
    },
    {
      id: "i8", name: "家庭相册", path: "E:\\相册\\2026",
      kind: "folder", cat: "life"
    },
    {
      id: "i9", name: "读书清单.xlsx", path: "C:\\Users\\Junyu Zhang\\Documents\\读书清单.xlsx",
      kind: "file", cat: "default"
    },
    {
      id: "i10", name: "Thunder Hub 本体", path: "C:\\Users\\Junyu Zhang\\Desktop\\ThunderHub\\Thunder Hub.bat",
      kind: "shortcut", cat: "default"
    }
  ]
};
