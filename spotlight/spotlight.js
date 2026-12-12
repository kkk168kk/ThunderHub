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
    file: '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/>',
    dots: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
    plus: '<path d="M5 12h14"/><path d="M12 5v14"/>'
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
    toast: $("#toast"),
    enterHint: $("#enterHint"),
    escHint: $("#escHint")
  };

  const ALL = { id: "all", name: "全部" };

  const state = {
    open: false,
    manage: false,      // 管理模式：行内 ⋯ 菜单、分类增删改、添加收藏
    addForm: false,     // 管理模式下「添加收藏」内联表单是否展开
    items: [],
    cats: [ALL],
    active: ALL.id,
    query: "",
    sel: 0,
    dataSource: "mock"
  };

  /* 浮出菜单（行操作 / 分类操作共用，同时只有一个） */
  let menuEl = null;
  let menuCleanup = null;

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

  /* ----------------------------------------------------------- 管理用 API */
  async function api(path, body) {
    const r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {})
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok || data.ok === false) throw new Error(data.error || ("http " + r.status));
    return data;
  }

  /* 管理操作后重取数据。注意不能用 loadData()：它在条目为空时会回退到演示数据 */
  async function reload() {
    const [rItems, rCats] = await Promise.all([
      fetch("/api/items", { cache: "no-store" }),
      fetch("/api/cats", { cache: "no-store" })
    ]);
    if (!rItems.ok || !rCats.ok) throw new Error("reload failed");
    const items = await rItems.json();
    const cats = await rCats.json();
    state.items = Array.isArray(items) ? items : [];
    state.cats = [ALL, ...(Array.isArray(cats) ? cats : []).filter((c) => c.id !== ALL.id)];
    if (!state.cats.some((c) => c.id === state.active)) state.active = ALL.id;
    renderCats();
    renderList();
  }

  /* ------------------------------------------------------------ 浮出菜单 */
  function closeMenu() {
    if (menuEl) { menuEl.remove(); menuEl = null; }
    if (menuCleanup) { menuCleanup(); menuCleanup = null; }
  }

  function buildMenuItems(m, items) {
    m.textContent = "";
    items.forEach((it) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "menu-item" + (it.danger ? " danger" : "");
      b.textContent = it.label;
      b.addEventListener("click", (e) => { e.stopPropagation(); it.onClick(b, m); });
      m.appendChild(b);
    });
    /* 二级菜单替换内容后，把焦点交给第一项，保证键盘可继续操作 */
    if (m.isConnected) {
      const first = m.querySelector(".menu-item");
      if (first) first.focus();
    }
  }

  function openMenu(x, y, items) {
    closeMenu();
    const m = document.createElement("div");
    m.className = "menu";
    m.setAttribute("role", "menu");
    buildMenuItems(m, items);
    el.palette.appendChild(m);
    const first = m.querySelector(".menu-item");
    if (first) first.focus();
    const pr = el.palette.getBoundingClientRect();
    const mw = m.offsetWidth, mh = m.offsetHeight;
    m.style.left = Math.max(8, Math.min(x - pr.left, pr.width - mw - 8)) + "px";
    m.style.top = Math.max(8, Math.min(y - pr.top, pr.height - mh - 8)) + "px";
    menuEl = m;
    const onDown = (ev) => { if (!m.contains(ev.target)) closeMenu(); };
    document.addEventListener("pointerdown", onDown, true);
    menuCleanup = () => document.removeEventListener("pointerdown", onDown, true);
  }

  /* 危险操作两段确认：第一次点变成「确认删除？」，3 秒内再点才执行 */
  function armable(label, action) {
    return (btn) => {
      if (btn.dataset.arm) { closeMenu(); action(); return; }
      btn.dataset.arm = "1";
      btn.classList.add("armed");
      btn.textContent = "确认" + label + "？";
      setTimeout(() => {
        if (btn.isConnected) {
          delete btn.dataset.arm;
          btn.classList.remove("armed");
          btn.textContent = label;
        }
      }, 3000);
    };
  }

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
    closeMenu();
    el.tabs.querySelectorAll(".tab,.tab-add,.tab-input").forEach((t) => t.remove());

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

    /* 管理模式：Tab 条末尾给「＋」新建分类入口 */
    if (state.manage) {
      const add = document.createElement("button");
      add.type = "button";
      add.className = "tab-add";
      add.title = "新建分类";
      add.setAttribute("aria-label", "新建分类");
      add.appendChild(icon("plus", ""));
      add.addEventListener("click", startCatAdd);
      el.tabs.insertBefore(add, el.line);
    }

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
    closeMenu();
    const q = norm(state.query);
    const rows = itemsFor(state.active, q);
    el.list.textContent = "";

    /* 管理模式：列表顶部固定「添加收藏」入口 + 可展开的内联表单 */
    if (state.manage) {
      const add = document.createElement("button");
      add.type = "button";
      add.className = "row-add";
      add.id = "addRow";
      const tile = document.createElement("span");
      tile.className = "row-tile row-add-tile";
      tile.appendChild(icon("plus", "row-ico"));
      const text = document.createElement("span");
      text.className = "row-text";
      const name = document.createElement("span");
      name.className = "row-name";
      name.textContent = "添加收藏…";
      text.appendChild(name);
      add.append(tile, text);
      add.addEventListener("click", () => {
        state.addForm = !state.addForm;
        renderList();
      });
      el.list.appendChild(add);
      if (state.addForm) el.list.appendChild(buildAddForm());
    }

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
        if (state.manage) { openItemMenu(item, row); return; }
        openItem(item);
      });

      /* 管理模式：行外包一层，右侧给「⋯」操作钮（避免 button 套 button） */
      if (state.manage) {
        const wrap = document.createElement("div");
        wrap.className = "row-wrap";
        wrap.appendChild(row);
        const act = document.createElement("button");
        act.type = "button";
        act.className = "row-act";
        act.title = "操作";
        act.setAttribute("aria-label", item.name + " 的操作");
        act.appendChild(icon("dots", ""));
        act.addEventListener("click", (e) => {
          e.stopPropagation();
          openItemMenu(item, act);
        });
        wrap.appendChild(act);
        el.list.appendChild(wrap);
        return;
      }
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

  /* --------------------------------------------------------- 管理模式 */
  function setManage(on) {
    if (on && state.dataSource !== "server") {
      showToast("管理需要在本机应用里使用");
      return;
    }
    if (state.manage === on) return;
    state.manage = on;
    state.addForm = false;
    closeMenu();
    el.body.classList.toggle("is-manage", on);
    const label = el.manageBtn.querySelector("span");
    if (label) label.textContent = on ? "完成" : "管理";
    el.manageBtn.title = on ? "完成管理（Esc）" : "管理收藏（分类、改名、添加、删除）";
    el.manageBtn.setAttribute("aria-label", el.manageBtn.title);
    el.enterHint.textContent = on ? "操作" : "打开";
    el.escHint.textContent = on ? "完成" : "关闭";
    renderCats();
    renderList();
  }

  function catMenuItems(item) {
    const targets = state.cats.filter((c) => c.id !== ALL.id && c.id !== item.cat);
    if (!targets.length) {
      return [{ label: "（没有其他分类）", onClick: () => closeMenu() }];
    }
    return targets.map((c) => ({
      label: c.name,
      onClick: () => {
        closeMenu();
        api("/api/set-cat", { id: item.id, cat: c.id })
          .then(reload)
          .then(() => showToast("已移到「" + c.name + "」"))
          .catch(() => showToast("移动失败"));
      }
    }));
  }

  function buildItemMenuItems(item) {
    return [
      {
        label: "打开所在位置",
        onClick: () => {
          closeMenu();
          api("/api/open-folder", { id: item.id })
            .catch(() => showToast("打开失败"));
        }
      },
      {
        label: "重命名",
        onClick: () => {
          closeMenu();
          const rowEl = el.list.querySelector('.row[data-id="' + item.id + '"]');
          if (rowEl) startItemRename(item, rowEl);
        }
      },
      {
        label: "移到分类 ›",
        onClick: (btn, m) => buildMenuItems(m, catMenuItems(item))
      },
      {
        label: "删除",
        danger: true,
        onClick: armable("删除", () => {
          api("/api/delete", { id: item.id })
            .then(reload)
            .then(() => showToast("已删除"))
            .catch(() => showToast("删除失败"));
        })
      }
    ];
  }

  function openItemMenu(item, anchorEl) {
    const r = anchorEl.getBoundingClientRect();
    openMenu(r.right - 8, r.bottom - 4, buildItemMenuItems(item));
  }

  /* 行内重命名：名称变成输入框，Enter 保存、Esc 放弃、失焦放弃 */
  function startItemRename(item, rowEl) {
    const nameEl = rowEl.querySelector(".row-name");
    if (!nameEl) return;
    const old = item.name;
    const input = document.createElement("input");
    input.className = "rename-in";
    input.value = old;
    input.setAttribute("aria-label", "重命名");
    nameEl.textContent = "";
    nameEl.appendChild(input);
    input.focus();
    input.select();
    let done = false;
    const cancel = () => { if (!done) { done = true; renderList(); } };
    input.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Escape") { cancel(); return; }
      if (e.key !== "Enter") return;
      const name = input.value.trim();
      if (!name || name === old) { cancel(); return; }
      done = true;
      api("/api/rename", { id: item.id, name })
        .then(reload)
        .then(() => showToast("已重命名"))
        .catch(() => { showToast("重命名失败"); renderList(); });
    });
    input.addEventListener("blur", cancel);
  }

  /* Tab 条上的「＋」：就地输入新分类名 */
  function startCatAdd() {
    const add = el.tabs.querySelector(".tab-add");
    if (!add) return;
    const input = document.createElement("input");
    input.className = "tab-input";
    input.placeholder = "分类名";
    input.setAttribute("aria-label", "新分类名");
    add.replaceWith(input);
    input.focus();
    let done = false;
    const cancel = () => { if (!done) { done = true; renderCats(); } };
    input.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Escape") { cancel(); return; }
      if (e.key !== "Enter") return;
      const name = input.value.trim();
      if (!name) { cancel(); return; }
      done = true;
      api("/api/cats", { name })
        .then((cat) => reload().then(() => {
          if (cat && cat.id) setActive(cat.id);
          showToast("已新建分类「" + name + "」");
        }))
        .catch(() => { showToast("新建分类失败"); renderCats(); });
    });
    input.addEventListener("blur", cancel);
  }

  /* 分类 Tab 重命名：Tab 就地变输入框 */
  function startCatRename(tabEl, cid) {
    const old = tabEl.textContent;
    const input = document.createElement("input");
    input.className = "tab-input";
    input.value = old;
    input.setAttribute("aria-label", "重命名分类");
    tabEl.replaceWith(input);
    input.focus();
    input.select();
    let done = false;
    const cancel = () => { if (!done) { done = true; renderCats(); } };
    input.addEventListener("keydown", (e) => {
      e.stopPropagation();
      if (e.key === "Escape") { cancel(); return; }
      if (e.key !== "Enter") return;
      const name = input.value.trim();
      if (!name || name === old) { cancel(); return; }
      done = true;
      api("/api/cats/rename", { id: cid, name })
        .then(reload)
        .then(() => showToast("已重命名分类"))
        .catch(() => { showToast("重命名分类失败"); renderCats(); });
    });
    input.addEventListener("blur", cancel);
  }

  /* 「添加收藏」内联表单：名称 / 路径（可浏览选择）/ 分类 */
  function buildAddForm() {
    const form = document.createElement("div");
    form.className = "add-form";
    form.id = "addForm";

    const nameIn = document.createElement("input");
    nameIn.id = "afName";
    nameIn.placeholder = "名称（可空，自动取文件名）";
    nameIn.setAttribute("aria-label", "名称");

    const pathRow = document.createElement("div");
    pathRow.className = "af-row";
    const pathIn = document.createElement("input");
    pathIn.id = "afPath";
    pathIn.placeholder = "路径 / 网址";
    pathIn.setAttribute("aria-label", "路径或网址");
    const browse = document.createElement("button");
    browse.type = "button";
    browse.className = "af-secondary";
    browse.id = "afBrowse";
    browse.textContent = "浏览…";
    browse.addEventListener("click", () => {
      api("/api/browse")
        .then((r) => { if (r && r.path) { pathIn.value = r.path; pathIn.focus(); } })
        .catch(() => showToast("打开文件对话框失败"));
    });
    pathRow.append(pathIn, browse);

    const actRow = document.createElement("div");
    actRow.className = "af-row";
    const sel = document.createElement("select");
    sel.id = "afCat";
    sel.setAttribute("aria-label", "分类");
    state.cats.filter((c) => c.id !== ALL.id).forEach((c) => {
      const opt = document.createElement("option");
      opt.value = c.id;
      opt.textContent = c.name;
      if (c.id === state.active) opt.selected = true;
      sel.appendChild(opt);
    });
    const ok = document.createElement("button");
    ok.type = "button";
    ok.id = "afOk";
    ok.textContent = "添加";
    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "af-secondary";
    cancelBtn.textContent = "取消";
    cancelBtn.addEventListener("click", () => {
      state.addForm = false;
      renderList();
    });
    ok.addEventListener("click", () => {
      const path = pathIn.value.trim();
      if (!path) {
        showToast("先填路径或点「浏览…」");
        pathIn.focus();
        return;
      }
      api("/api/items", { name: nameIn.value.trim(), path, cat: sel.value })
        .then(() => {
          state.addForm = false;
          return reload();
        })
        .then(() => showToast("已添加"))
        .catch(() => showToast("添加失败"));
    });
    actRow.append(sel, ok, cancelBtn);

    form.append(nameIn, pathRow, actRow);
    return form;
  }

  /* --------------------------------------------------------------- 开关 */
  function open() {
    if (state.open) return;
    state.open = true;
    state.query = "";
    state.active = ALL.id;
    state.sel = 0;
    if (state.manage) setManage(false);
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

  /* 底栏「管理」：在浮层内切换管理模式（改名/删除/移动分类/添加/分类管理），不再开新窗口 */
  el.manageBtn.addEventListener("click", () => setManage(!state.manage));

  /* 管理模式下右键分类 Tab：重命名 / 删除（全部与默认分类除外） */
  el.tabs.addEventListener("contextmenu", (e) => {
    if (!state.manage) return;
    const tab = e.target.closest(".tab");
    if (!tab) return;
    const cid = tab.dataset.cat;
    if (cid === ALL.id || cid === "default") return;
    e.preventDefault();
    openMenu(e.clientX, e.clientY, [
      {
        label: "重命名分类",
        onClick: () => { closeMenu(); startCatRename(tab, cid); }
      },
      {
        label: "删除分类",
        danger: true,
        onClick: armable("删除分类", () => {
          api("/api/cats/delete", { id: cid })
            .then(reload)
            .then(() => showToast("已删除分类"))
            .catch(() => showToast("删除分类失败"));
        })
      }
    ]);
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
      if (menuEl) { closeMenu(); return; }
      if (state.addForm) {
        state.addForm = false;
        renderList();
        el.input.focus();
        return;
      }
      if (state.manage) { setManage(false); return; }
      if (el.input.value) {
        el.input.value = "";
        onInput();
      } else {
        hideWindow();
      }
      return;
    }

    /* 菜单打开时：↑↓ 移动、Enter 执行，其余按键不穿透到列表 */
    if (menuEl) {
      const items = Array.from(menuEl.querySelectorAll(".menu-item"));
      const current = items.indexOf(document.activeElement);
      if ((e.key === "ArrowDown" || e.key === "ArrowUp") && items.length) {
        e.preventDefault();
        const delta = e.key === "ArrowDown" ? 1 : -1;
        items[(current + delta + items.length) % items.length].focus();
        return;
      }
      if (e.key === "Enter" && items.length) {
        e.preventDefault();
        (items[current] || items[0]).click();
        return;
      }
      e.preventDefault();
      return;
    }

    /* 焦点在重命名/添加表单等输入控件时，按键交给控件自己（它们自带 Enter/Esc） */
    const t = e.target;
    if (t && t !== el.input && /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName)) return;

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
      if (!item) return;
      if (state.manage) { openItemMenu(item, row); return; }
      openItem(item);
    }
  });

  el.palette.addEventListener("mousedown", (e) => e.stopPropagation());

  /* 窗口重新拿到焦点时，焦点回到搜索框：呼出后直接打字 */
  window.addEventListener("focus", () => {
    if (state.open && document.activeElement !== el.input) el.input.focus();
  });

  /* 按住面板任意非交互位置（含条目行）→ 后台跟随光标拖动窗口。
     两条路径都会触发：按下后立即移动超过 4px，或按住静止 220ms；
     触发后松手产生的 click 会被吞掉，避免拖完误打开条目。 */
  const NO_DRAG = "input,button,a,textarea,select,.tab,.close,.manage,.menu,.row-act";
  let suppressClick = false;
  el.palette.addEventListener("pointerdown", (e) => {
    suppressClick = false;
    if (e.button !== 0) return;
    // 条目行本身是 button，不能靠 NO_DRAG 的 button 选择器一刀切：
    // 行内（除行尾操作钮）允许拖动，其余交互控件一律不参与
    const onRow = e.target.closest && e.target.closest(".row");
    if (!onRow && e.target.closest && e.target.closest(NO_DRAG)) return;
    if (onRow && e.target.closest && e.target.closest(".row-act")) return;
    const sx = e.clientX, sy = e.clientY;
    let timer = null;
    let started = false;
    const cleanup = () => {
      if (timer) { clearTimeout(timer); timer = null; }
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", cleanup);
    };
    const startDrag = () => {
      if (started) return;
      const api = window.pywebview && window.pywebview.api;
      if (!api || typeof api.drag_window !== "function") return;
      started = true;
      suppressClick = true;
      cleanup();
      try { api.drag_window(); } catch (_) {
        started = false;
        suppressClick = false;
      }
    };
    const onMove = (ev) => {
      if (Math.abs(ev.clientX - sx) > 4 || Math.abs(ev.clientY - sy) > 4) startDrag();
    };
    timer = setTimeout(startDrag, 220);
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", cleanup);
  });

  if (inApp) el.palette.title = "按住面板（含条目）拖动窗口";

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
