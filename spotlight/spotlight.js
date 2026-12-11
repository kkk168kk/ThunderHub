/* ============================================================================
   Thunder·HUB — 「聚焦」界面交互
   纯原生 JS（可直接 file:// 打开）。数据来源：
     1) 由 server.py 的 /spotlight 路由提供服务时 → 读取 /api/items + /api/cats（真实数据）
     2) 直接打开文件 → 使用 mock-data.js 的演示数据
   交互：Alt+D 呼出/收起、↑↓ 选择、←→ 切换分类、Enter 打开、Esc 清空/关闭。
   ========================================================================== */
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);

  const KIND = {
    script: { glyph: "›_", label: "脚本" },
    app: { glyph: "▣", label: "程序" },
    folder: { glyph: "❏", label: "文件夹" },
    link: { glyph: "◈", label: "网址" },
    shortcut: { glyph: "↗", label: "快捷方式" },
    file: { glyph: "▤", label: "文件" }
  };

  const el = {
    body: document.body,
    overlay: $("#overlay"),
    panel: $("#panel"),
    input: $("#q"),
    clearBtn: $("#clearBtn"),
    tabs: $("#tabs"),
    ind: $("#tabsInd"),
    list: $("#list"),
    status: $("#status"),
    toast: $("#toast")
  };

  const state = {
    open: false,
    items: [],
    cats: [],
    active: "all",
    query: "",
    sel: 0,
    dataSource: "mock"
  };

  const ALL = { id: "all", name: "全部" };

  /* ------------------------------------------------------------- 数据加载 */
  const isHttp = () => /^https?:$/.test(location.protocol);

  async function loadData() {
    if (isHttp()) {
      try {
        const [resItems, resCats] = await Promise.all([
          fetch("/api/items", { cache: "no-store" }),
          fetch("/api/cats", { cache: "no-store" })
        ]);
        if (resItems.ok && resCats.ok) {
          const items = await resItems.json();
          const cats = await resCats.json();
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
    const c = state.cats.find((x) => x.id === id);
    return c ? c.name : id;
  };

  /* --------------------------------------------------------------- 过滤 */
  const norm = (s) => String(s || "").toLowerCase();

  function matches(item, q) {
    if (!q) return true;
    return (
      norm(item.name).includes(q) ||
      norm(item.path).includes(q) ||
      norm(catName(item.cat)).includes(q)
    );
  }

  function itemsFor(catId, q = norm(state.query)) {
    return state.items.filter((it) => (catId === ALL.id || it.cat === catId) && matches(it, q));
  }

  /* --------------------------------------------------------------- 渲染 */
  function fragWithMark(text, q) {
    const frag = document.createDocumentFragment();
    const src = String(text || "");
    if (!q) {
      frag.appendChild(document.createTextNode(src));
      return frag;
    }
    const low = src.toLowerCase();
    let from = 0;
    let hit = low.indexOf(q, from);
    if (hit < 0) {
      frag.appendChild(document.createTextNode(src));
      return frag;
    }
    while (hit >= 0) {
      if (hit > from) frag.appendChild(document.createTextNode(src.slice(from, hit)));
      const mark = document.createElement("mark");
      mark.textContent = src.slice(hit, hit + q.length);
      frag.appendChild(mark);
      from = hit + q.length;
      hit = low.indexOf(q, from);
    }
    if (from < src.length) frag.appendChild(document.createTextNode(src.slice(from)));
    return frag;
  }

  function renderCats() {
    const q = norm(state.query);
    el.tabs.querySelectorAll(".tab").forEach((t) => t.remove());
    const ind = el.ind;

    state.cats.forEach((cat) => {
      const n = itemsFor(cat.id, q).length;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "tab";
      btn.dataset.cat = cat.id;
      btn.setAttribute("role", "tab");
      btn.setAttribute("aria-selected", String(cat.id === state.active));
      btn.tabIndex = cat.id === state.active ? 0 : -1;

      const name = document.createElement("span");
      name.textContent = cat.name;
      const count = document.createElement("span");
      count.className = "tab-n";
      count.textContent = String(n);

      btn.append(name, count);
      btn.addEventListener("click", () => setActive(cat.id));
      el.tabs.insertBefore(btn, ind);
    });

    positionInd();
  }

  function positionInd() {
    const active = el.tabs.querySelector('.tab[aria-selected="true"]');
    if (!active) return;
    const pad = 3;
    el.ind.style.width = active.offsetWidth + "px";
    el.ind.style.left = active.offsetLeft - pad + "px";
    if (typeof active.scrollIntoView === "function") {
      active.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }

  function renderList() {
    const q = norm(state.query);
    const rows = itemsFor(state.active, q);

    el.list.textContent = "";

    if (!rows.length) {
      const box = document.createElement("div");
      box.className = "list-empty";
      const t = document.createElement("div");
      t.className = "le-title";
      const s = document.createElement("div");
      s.className = "le-sub";
      if (q) {
        t.textContent = "没有找到「" + state.query + "」";
        s.textContent = "换个关键词，或切换上面的分类看看";
      } else {
        t.textContent = "「" + catName(state.active) + "」还是空的";
        s.textContent = "把这个分类要用的东西拖进来，下次按 Alt+D 就能找到";
      }
      box.append(t, s);
      el.list.appendChild(box);
      setStatus("0 项");
      return;
    }

    state.sel = Math.max(0, Math.min(state.sel, rows.length - 1));

    rows.forEach((item, i) => {
      const kind = KIND[item.kind] || KIND.file;
      const row = document.createElement("button");
      row.type = "button";
      row.className = "row" + (i === state.sel ? " is-sel" : "");
      row.dataset.id = item.id;
      row.style.setProperty("--i", String(i));
      row.setAttribute("aria-label", item.name + "，" + kind.label);

      const ico = document.createElement("span");
      ico.className = "row-ico k-" + (KIND[item.kind] ? item.kind : "file");
      ico.textContent = kind.glyph;

      const text = document.createElement("span");
      text.className = "row-text";
      const nm = document.createElement("span");
      nm.className = "row-name";
      nm.appendChild(fragWithMark(item.name, q));
      const pth = document.createElement("span");
      pth.className = "row-path";
      pth.appendChild(fragWithMark(item.path, q));
      text.append(nm, pth);

      const chip = document.createElement("span");
      chip.className = "row-chip";
      chip.textContent = kind.label;

      const chev = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      chev.setAttribute("viewBox", "0 0 24 24");
      chev.setAttribute("class", "row-chev");
      chev.setAttribute("fill", "none");
      chev.setAttribute("stroke", "currentColor");
      chev.setAttribute("stroke-width", "2.2");
      chev.setAttribute("stroke-linecap", "round");
      chev.setAttribute("aria-hidden", "true");
      const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
      p.setAttribute("d", "M9 5l7 7-7 7");
      chev.appendChild(p);

      row.append(ico, text, chip, chev);
      row.addEventListener("mouseenter", () => {
        state.sel = i;
        paintSelection();
      });
      row.addEventListener("click", () => openItem(item));
      el.list.appendChild(row);
    });

    setStatus(rows.length + " 项");
    paintSelection();
  }

  function paintSelection() {
    el.list.querySelectorAll(".row").forEach((r, i) => {
      r.classList.toggle("is-sel", i === state.sel);
    });
    const cur = el.list.querySelectorAll(".row")[state.sel];
    if (cur) cur.scrollIntoView({ block: "nearest" });
  }

  function setStatus(text) {
    el.status.textContent = text;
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
    positionInd();
    renderList();
  }

  function cycleCat(delta) {
    const i = state.cats.findIndex((c) => c.id === state.active);
    if (i < 0) return;
    const next = (i + delta + state.cats.length) % state.cats.length;
    setActive(state.cats[next].id);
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
      setTimeout(() => { el.toast.hidden = true; }, 200);
    }, 1700);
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
      /* 打不开时只保留提示，不打断界面 */
    }
  }

  function setTagHint() {
    const tag = $(".field-tag");
    if (tag) tag.textContent = state.dataSource === "server" ? "本机" : "演示";
  }

  /* --------------------------------------------------------------- 开关 */
  function open() {
    if (state.open) return;
    state.open = true;
    state.query = "";
    state.active = ALL.id;
    state.sel = 0;
    el.input.value = "";
    el.clearBtn.hidden = true;
    el.body.classList.add("is-open");
    el.overlay.setAttribute("aria-hidden", "false");
    renderCats();
    renderList();
    requestAnimationFrame(() => {
      positionInd();
      el.input.focus();
      el.input.setSelectionRange(0, 0);
    });
  }

  function close() {
    if (!state.open) return;
    state.open = false;
    el.body.classList.remove("is-open");
    el.overlay.setAttribute("aria-hidden", "true");
    el.input.blur();
  }

  function toggle() {
    state.open ? close() : open();
  }

  /* --------------------------------------------------------------- 事件 */
  function onInput() {
    state.query = el.input.value;
    state.sel = 0;
    el.clearBtn.hidden = !state.query;
    renderCats();
    renderList();
  }

  el.input.addEventListener("input", onInput);

  el.clearBtn.addEventListener("click", () => {
    el.input.value = "";
    onInput();
    el.input.focus();
  });

  document.addEventListener("keydown", (e) => {
    const isToggle = e.altKey && !e.ctrlKey && !e.metaKey && !e.shiftKey &&
      (e.key === "d" || e.key === "D" || e.code === "KeyD");

    if (isToggle) {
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
        close();
      }
      return;
    }

    if (e.key === "ArrowDown") {
      e.preventDefault();
      moveSel(1);
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      moveSel(-1);
      return;
    }
    if (e.key === "ArrowRight") {
      e.preventDefault();
      cycleCat(1);
      return;
    }
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      cycleCat(-1);
      return;
    }
    if (e.key === "Enter") {
      const row = el.list.querySelectorAll(".row")[state.sel];
      if (row) {
        e.preventDefault();
        const item = state.items.find((it) => it.id === row.dataset.id);
        if (item) openItem(item);
      }
    }
  });

  el.overlay.addEventListener("mousedown", (e) => {
    if (e.target === el.overlay) close();
  });

  el.panel.addEventListener("mousedown", (e) => e.stopPropagation());

  window.addEventListener("resize", () => {
    if (state.open) positionInd();
  });

  /* --------------------------------------------------------------- 启动 */
  loadData()
    .then(({ items, cats }) => {
      state.items = items;
      state.cats = [ALL, ...cats.filter((c) => c.id !== ALL.id)];
      if (!state.cats.some((c) => c.id === state.active)) state.active = state.cats[0].id;
      renderCats();
      renderList();
      setTagHint();
      document.body.dataset.ready = "1";
      document.body.dataset.source = state.dataSource;
    })
    .catch(() => {
      document.body.dataset.ready = "1";
    });

  /* 供自动化测试/调试使用（不影响界面逻辑） */
  window.__spotlight = {
    state,
    open,
    close,
    toggle,
    setActive,
    isOpen: () => state.open
  };
})();
