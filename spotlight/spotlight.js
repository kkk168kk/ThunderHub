/* ============================================================================
   Thunder·HUB —「聚焦」交互
   纯原生 JS，可直接 file:// 打开。
   图标：Lucide（内联 path，不联网、本地可用）。
   数据：服务端环境下读 /api/items + /api/cats，否则用 mock-data.js。
   ========================================================================== */
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);

  /* 应用内模式（server.py 打开窗口时带 ?inapp=1）：
     由后端控制窗口显隐，页面自己不再抢 Alt+D；打开即呈现面板，Esc 收窗。 */
  const inApp = new URLSearchParams(location.search).has("inapp");
  // 尽早打标记：应用内模式先按「窗口即面板」渲染，避免启动瞬间闪一下壁纸
  document.body.dataset.app = inApp ? "1" : "0";

  /* Lucide（24×24，stroke 风格）内联 path —— 只取用得到的图标 */
  const ICONS = {
    script: '<polyline points="4 17 10 11 4 5"/><line x1="12" x2="20" y1="19" y2="19"/>',
    app: '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="M10 4v4"/><path d="M2 8h20"/><path d="M6 4v4"/>',
    folder: '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
    link: '<path d="M9 17H7A5 5 0 0 1 7 7h2"/><path d="M15 7h2a5 5 0 1 1 0 10h-2"/><line x1="8" x2="16" y1="12" y2="12"/>',
    shortcut: '<path d="M7 7h10v10"/><path d="M7 17 17 7"/>',
    file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>'
  };

  const KIND_LABEL = {
    script: "脚本", app: "程序", folder: "文件夹",
    link: "网址", shortcut: "快捷方式", file: "文件"
  };

  function icon(name, cls) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.75");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("class", cls);
    svg.dataset.lucide = name;
    svg.innerHTML = ICONS[name] || ICONS.file;
    return svg;
  }

  /* 图标统一装在一个正方形底块里，视觉上是一排「app 图标」而不是散落的线条 */
  function tileFor(kind) {
    const tile = document.createElement("span");
    tile.className = "row-tile";
    tile.appendChild(icon(kind, "row-ico"));
    return tile;
  }

  const el = {
    body: document.body,
    palette: $("#palette"),
    input: $("#q"),
    closeBtn: $("#closeBtn"),
    manageBtn: $("#manageBtn"),
    tabs: $("#tabs"),
    line: $("#tabsLine"),
    list: $("#list"),
    status: $("#status"),
    toast: $("#toast")
  };

  const ALL = { id: "all", name: "全部" };

  const state = {
    open: false,
    items: [],
    cats: [ALL],
    active: ALL.id,
    query: "",
    sel: 0,
    dataSource: "mock"
  };

  /* ------------------------------------------------------------- 数据加载 */
  const isHttp = () => /^https?:$/.test(location.protocol);

  async function loadData() {
    if (isHttp()) {
      try {
        const [rItems, rCats] = await Promise.all([
          fetch("/api/items", { cache: "no-store" }),
          fetch("/api/cats", { cache: "no-store" })
        ]);
        if (rItems.ok && rCats.ok) {
          const items = await rItems.json();
          const cats = await rCats.json();
          if (Array.isArray(items) && items.length && Array.isArray(cats) && cats.length) {
            state.dataSource = "server";
            return { items, cats };
          }
        }
      } catch (_) {
        /* 落到演示数据 */
      }
    }
    const mock = window.TH_SPOTLIGHT_MOCK || { items: [], cats: [] };
    return { items: mock.items, cats: mock.cats };
  }

  const catName = (id) => {
    if (id === ALL.id) return ALL.name;
    const hit = state.cats.find((c) => c.id === id);
    return hit ? hit.name : id;
  };

  /* --------------------------------------------------------------- 过滤 */
  const norm = (s) => String(s || "").toLowerCase();

  function matches(item, q) {
    if (!q) return true;
    return norm(item.name).includes(q) ||
           norm(item.path).includes(q) ||
           norm(catName(item.cat)).includes(q);
  }

  function itemsFor(catId, q = norm(state.query)) {
    return state.items.filter((it) => (catId === ALL.id || it.cat === catId) && matches(it, q));
  }

  /* --------------------------------------------------------------- 渲染 */
  function highlighted(text, q) {
    const frag = document.createDocumentFragment();
    const src = String(text || "");
    if (!q) {
      frag.appendChild(document.createTextNode(src));
      return frag;
    }
    const low = src.toLowerCase();
    let from = 0;
    let at = low.indexOf(q, from);
    if (at < 0) {
      frag.appendChild(document.createTextNode(src));
      return frag;
    }
    while (at >= 0) {
      if (at > from) frag.appendChild(document.createTextNode(src.slice(from, at)));
      const mark = document.createElement("mark");
      mark.textContent = src.slice(at, at + q.length);
      frag.appendChild(mark);
      from = at + q.length;
      at = low.indexOf(q, from);
    }
    if (from < src.length) frag.appendChild(document.createTextNode(src.slice(from)));
    return frag;
  }

  function renderCats() {
    el.tabs.querySelectorAll(".tab").forEach((t) => t.remove());

    state.cats.forEach((cat) => {
      const tab = document.createElement("button");
      tab.type = "button";
      tab.className = "tab";
      tab.dataset.cat = cat.id;
      tab.setAttribute("role", "tab");
      const on = cat.id === state.active;
      tab.setAttribute("aria-selected", String(on));
      tab.tabIndex = on ? 0 : -1;
      tab.textContent = cat.name;
      tab.addEventListener("click", () => setActive(cat.id));
      el.tabs.insertBefore(tab, el.line);
    });

    placeLine();
  }

  function placeLine() {
    const active = el.tabs.querySelector('.tab[aria-selected="true"]');
    if (!active) return;
    el.line.style.left = active.offsetLeft + "px";
    el.line.style.width = active.offsetWidth + "px";
    active.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  function setStatus(count) {
    const src = state.dataSource === "server" ? "本机" : "演示";
    el.status.textContent = state.query
      ? count + " 项结果"
      : src + " · " + count + " 项";
  }

  function renderList() {
    const q = norm(state.query);
    const rows = itemsFor(state.active, q);
    el.list.textContent = "";

    if (!rows.length) {
      const box = document.createElement("div");
      box.className = "list-empty";
      const title = document.createElement("div");
      title.className = "le-title";
      const sub = document.createElement("div");
      sub.className = "le-sub";
      if (q) {
        title.textContent = "没有找到「" + state.query + "」";
        sub.textContent = "换个关键词，或切换上面的分类";
      } else {
        title.textContent = "「" + catName(state.active) + "」是空的";
        sub.textContent = "把要用的东西拖进这个分类，下次 Alt+D 就能找到";
      }
      box.append(title, sub);
      el.list.appendChild(box);
      setStatus(0);
      return;
    }

    state.sel = Math.max(0, Math.min(state.sel, rows.length - 1));

    rows.forEach((item, i) => {
      const kind = ICONS[item.kind] ? item.kind : "file";
      const row = document.createElement("button");
      row.type = "button";
      row.className = "row" + (i === state.sel ? " is-sel" : "");
      row.dataset.id = item.id;
      row.setAttribute("aria-label", item.name + "，" + KIND_LABEL[kind]);

      row.appendChild(tileFor(kind));

      const text = document.createElement("span");
      text.className = "row-text";
      const name = document.createElement("span");
      name.className = "row-name";
      name.appendChild(highlighted(item.name, q));
      const path = document.createElement("span");
      path.className = "row-path";
      path.appendChild(highlighted(item.path, q));
      text.append(name, path);
      row.appendChild(text);

      row.addEventListener("mouseenter", () => {
        state.sel = i;
        paintSelection();
      });
      row.addEventListener("click", () => {
        if (suppressClick) { suppressClick = false; return; }
        openItem(item);
      });
      el.list.appendChild(row);
    });

    setStatus(rows.length);
    paintSelection();
  }

  function paintSelection() {
    el.list.querySelectorAll(".row").forEach((row, i) => {
      row.classList.toggle("is-sel", i === state.sel);
    });
    const cur = el.list.querySelectorAll(".row")[state.sel];
    if (cur) cur.scrollIntoView({ block: "nearest" });
  }

  /* --------------------------------------------------------------- 行为 */
  function setActive(catId) {
    if (!state.cats.some((c) => c.id === catId)) return;
    state.active = catId;
    state.sel = 0;
    el.tabs.querySelectorAll(".tab").forEach((t) => {
      const on = t.dataset.cat === catId;
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
    });
    placeLine();
    renderList();
  }

  function cycleCat(delta) {
    const i = state.cats.findIndex((c) => c.id === state.active);
    if (i < 0) return;
    setActive(state.cats[(i + delta + state.cats.length) % state.cats.length].id);
  }

  function moveSel(delta) {
    const rows = el.list.querySelectorAll(".row");
    if (!rows.length) return;
    state.sel = (state.sel + delta + rows.length) % rows.length;
    paintSelection();
  }

  let toastTimer = null;
  function showToast(text) {
    clearTimeout(toastTimer);
    el.toast.textContent = text;
    el.toast.hidden = false;
    requestAnimationFrame(() => el.toast.classList.add("is-show"));
    toastTimer = setTimeout(() => {
      el.toast.classList.remove("is-show");
      setTimeout(() => { el.toast.hidden = true; }, 180);
    }, 1600);
  }

  async function openItem(item) {
    showToast("已打开 · " + item.name);
    if (state.dataSource !== "server") return;
    try {
      await fetch("/api/launch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: item.id })
      });
    } catch (_) {
      /* 打不开时只保留提示 */
    }
  }

  /* --------------------------------------------------------------- 开关 */
  function open() {
    if (state.open) return;
    state.open = true;
    state.query = "";
    state.active = ALL.id;
    state.sel = 0;
    el.input.value = "";
    el.body.classList.add("is-open");
    renderCats();
    renderList();
    requestAnimationFrame(() => {
      placeLine();
      el.input.focus();
      el.input.setSelectionRange(0, 0);
      // WebView2 有时要等窗口真正拿到焦点，补一次
      setTimeout(() => { if (state.open) el.input.focus(); }, 80);
    });
  }

  function close() {
    if (!state.open) return;
    state.open = false;
    el.body.classList.remove("is-open");
    el.input.blur();
  }

  function toggle() {
    state.open ? close() : open();
  }

  /* 应用内：Esc 关面板并把窗口收回托盘（没有桥时退回只关面板） */
  function hideWindow() {
    close();
    if (!inApp) return;
    const api = window.pywebview && window.pywebview.api;
    if (api && typeof api.hide_window === "function") {
      try { api.hide_window(); } catch (_) { /* 忽略桥错误 */ }
    }
  }

  /* --------------------------------------------------------------- 事件 */
  function onInput() {
    state.query = el.input.value;
    state.sel = 0;
    renderCats();
    renderList();
  }

  el.input.addEventListener("input", onInput);

  /* 右上角 ×：关闭面板；应用内同时把窗口收回托盘 */
  el.closeBtn.addEventListener("click", hideWindow);

  /* 管理入口：打开老网格界面做分类/改名/添加/删除/排序（独立窗口） */
  el.manageBtn.addEventListener("click", () => {
    const api = window.pywebview && window.pywebview.api;
    if (api && typeof api.open_manager === "function") {
      try { api.open_manager(); } catch (_) { /* 忽略桥错误 */ }
      return;
    }
    if (/^https?:$/.test(location.protocol)) {
      location.href = "/";
      return;
    }
    showToast("在应用里可用：管理收藏");
  });

  document.addEventListener("keydown", (e) => {
    const isToggle = e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey &&
      (e.key === "d" || e.key === "D" || e.code === "KeyD");

    if (isToggle && !inApp) {
      e.preventDefault();
      toggle();
      return;
    }

    if (!state.open) return;

    if (e.key === "Escape") {
      e.preventDefault();
      if (el.input.value) {
        el.input.value = "";
        onInput();
      } else {
        hideWindow();
      }
      return;
    }

    /* Tab / Shift+Tab：横向切换分类（用户要求的键盘路径） */
    if (e.key === "Tab") {
      e.preventDefault();
      cycleCat(e.shiftKey ? -1 : 1);
      return;
    }

    if (e.key === "ArrowDown") { e.preventDefault(); moveSel(1); return; }
    if (e.key === "ArrowUp") { e.preventDefault(); moveSel(-1); return; }
    if (e.key === "ArrowRight") { e.preventDefault(); cycleCat(1); return; }
    if (e.key === "ArrowLeft") { e.preventDefault(); cycleCat(-1); return; }

    if (e.key === "Enter") {
      const row = el.list.querySelectorAll(".row")[state.sel];
      if (!row) return;
      e.preventDefault();
      const item = state.items.find((it) => it.id === row.dataset.id);
      if (item) openItem(item);
    }
  });

  el.palette.addEventListener("mousedown", (e) => e.stopPropagation());

  /* 窗口重新拿到焦点时，焦点回到搜索框：呼出后直接打字 */
  window.addEventListener("focus", () => {
    if (state.open && document.activeElement !== el.input) el.input.focus();
  });

  /* 长按面板任意非交互位置（含条目行）→ 后台跟随光标拖动窗口。
     行内长按也允许拖：220ms 内移动 >4px 视为划动取消；拖动触发后松开时的 click 要吞掉，
     否则会误打开条目。 */
  const NO_DRAG = "input,button,a,textarea,select,.tab,.close,.manage,.menu,.row-act";
  let suppressClick = false;
  el.palette.addEventListener("pointerdown", (e) => {
    suppressClick = false;
    if (e.button !== 0) return;
    // 条目行本身是 button，不能靠 NO_DRAG 的 button 选择器一刀切：
    // 行内（除行尾操作钮）允许长按拖动，其余交互控件一律不参与
    const onRow = e.target.closest && e.target.closest(".row");
    if (!onRow && e.target.closest && e.target.closest(NO_DRAG)) return;
    if (onRow && e.target.closest && e.target.closest(".row-act")) return;
    const sx = e.clientX, sy = e.clientY;
    let timer = null;
    const cleanup = () => {
      if (timer) { clearTimeout(timer); timer = null; }
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", cleanup);
    };
    const onMove = (ev) => {
      if (Math.abs(ev.clientX - sx) > 4 || Math.abs(ev.clientY - sy) > 4) cleanup();
    };
    timer = setTimeout(() => {
      timer = null;
      const api = window.pywebview && window.pywebview.api;
      if (api && typeof api.drag_window === "function") {
        suppressClick = true;
        try { api.drag_window(); } catch (_) { /* 忽略桥错误 */ }
      }
    }, 220);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", cleanup);
  });

  if (inApp) el.palette.title = "长按面板（含条目）可拖动窗口";

  window.addEventListener("resize", () => {
    if (state.open) placeLine();
  });

  /* --------------------------------------------------------------- 启动 */
  loadData()
    .then(({ items, cats }) => {
      state.items = items;
      state.cats = [ALL, ...cats.filter((c) => c.id !== ALL.id)];
      if (!state.cats.some((c) => c.id === state.active)) state.active = state.cats[0].id;
      renderCats();
      renderList();
      el.body.dataset.ready = "1";
      el.body.dataset.source = state.dataSource;
      if (inApp) open();   // 应用内：窗口一出现就直接是聚焦面板
    })
    .catch(() => {
      el.body.dataset.ready = "1";
    });

  /* 供自动化测试/调试使用 */
  window.__spotlight = {
    state,
    open,
    close,
    toggle,
    setActive,
    isOpen: () => state.open
  };
})();
