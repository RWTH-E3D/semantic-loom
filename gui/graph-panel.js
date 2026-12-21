(() => {
  "use strict";
  const PALETTE = ["#8391a4", "#3565ce", "#168674", "#b77626", "#9766bc", "#b85379"];
  const PATHS = {
    eye: "M2 12Q12 -3 22 12Q12 27 2 12ZM9 12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0",
    off: "M3 3l18 18M3 10l-1 2q6 8 13 6M8 6q7-3 14 6l-3 4",
    pen: "M4 20l5-1L21 7l-4-4L5 15zM14 6l4 4",
    plus: "M5 12h14M12 5v14",
    manage: "M3 6h6m4 0h8M3 12h12m4 0h2M3 18h3m4 0h11M9 4h4v4H9zM15 10h4v4h-4zM6 16h4v4H6z",
    inspect: "M3 5h16M3 10h7M3 15h5M3 20h6M19 18l4 4M20 14a5 5 0 1 1-10 0 5 5 0 1 1 10 0",
    down: "M6 9l6 6 6-6",
    x: "M6 6l12 12M18 6L6 18",
  };
  const TITLES = { graphs: "Graphs", write: "Write to", manage: "Manage graphs", inspect: "Statements" };
  const HINT_KEY = "loom.graphWriteHintSeen";
  let S = null, CB = {}, filter = "", query = "", dlg = null, mode = null, renaming = null, stay = false, width = 0, menu = null, press = null;

  const esc = (v) => String(v).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const icon = (n, size = 14) => `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${PATHS[n]}"/></svg>`;
  const color = (id) => PALETTE[S.graphs.findIndex((g) => g.id === id) % PALETTE.length];
  const dot = (id) => `<span class="gp-dot" style="--c:${color(id)}"></span>`;
  const shorten = (t) => {
    if (t.startsWith("_:")) return t;
    let best = null;
    for (const [p, iri] of Object.entries(S.prefixes || {}))
      if (iri && t.startsWith(iri) && (!best || iri.length > best[1].length)) best = [p, iri];
    return best ? `${best[0]}:${t.slice(best[1].length)}` : `<${t}>`;
  };
  const term = (t) => (t.startsWith('"') ? t : shorten(t));
  const label = (g) => (g.name ? shorten(g.name).replace(/^<(.*)>$/, "$1") : "default");
  const name = (id) => label(S.graphs.find((g) => g.id === id));
  const toast = (e) => (CB.toast || window.toast || console.error)(e && e.message ? e.message : String(e), true);
  const run = async (fn) => { try { await fn(); } catch (e) { toast(e); } };
  const propose = (ops) => run(async () => { await CB.propose(ops); dlg.close(); });
  const select = (visible, write, keep = false) => run(async () => {
    stay = keep;
    try { await CB.select(visible, write); } finally { stay = false; }
  });
  // While a dataset is being checked the bar is inert and pickers cannot change the selection.
  const lock = (root, sel = "button,select") => { if (CB.checking) for (const c of root.querySelectorAll(sel)) c.disabled = true; };

  function parseLiteral(n3) {
    const long = n3.startsWith('"""'), q = long ? 3 : 1;
    let i = q, value = "";
    for (; i < n3.length; i++) {
      const c = n3[i];
      if (c === "\\") {
        const e = n3[++i];
        if (e === "u" || e === "U") {
          const len = e === "u" ? 4 : 8;
          value += String.fromCodePoint(parseInt(n3.substr(i + 1, len), 16));
          i += len;
        } else value += { n: "\n", t: "\t", r: "\r", b: "\b", f: "\f" }[e] ?? e;
      } else if (n3.startsWith(long ? '"""' : '"', i)) break;
      else value += c;
    }
    const rest = n3.slice(i + q), lit = { value };
    if (rest.startsWith("@")) lit.lang = rest.slice(1);
    else if (rest.startsWith("^^")) lit.datatype = rest.slice(2).replace(/^<|>$/g, "");
    return lit;
  }
  const toOp = (op, graph, [s, p, o]) => ({ op, graph, s, p, o: o.startsWith('"') ? parseLiteral(o) : o });

  const toggle = (id) => {
    const on = S.visible.includes(id), n = esc(name(id));
    return `<button data-act="toggle" title="${on ? "Hide" : "Show"} ${n}" aria-label="Show ${n}" aria-pressed="${on}">${icon(on ? "eye" : "off")}</button>`;
  };

  // Graph IRIs differ at the end, so long names are cut at the start.
  const cut = (html) => `<span class="gp-cut"><bdi dir="ltr">${html}</bdi></span>`;

  // Changing the write graph rebuilds the datasets, which is refused while edits are unapplied.
  const LOCK = "Apply or discard your edits first";
  const locked = () => Boolean(CB.pending?.());

  const writeId = () => (S.graphs.some((g) => g.id === S.write) ? S.write : S.graphs[0].id);

  // The name button writes: a click makes the graph the write target. "Show only" lives in its context menu.
  function chip(id) {
    const n = esc(name(id)), target = id === writeId(), cls = !S.visible.includes(id) ? "off" : target ? "target" : "";
    const label = target ? ` aria-label="${n}, write target" title="New edits go to this graph"` : locked() ? ` title="${LOCK}" aria-disabled="true"` : ` title="Write new edits to ${n}"`;
    return `<div class="gp-chip ${cls}" data-id="${esc(id)}">${toggle(id)}` +
      `<button data-act="write" class="gp-name" aria-haspopup="menu"${label}>${target ? icon("pen").replace("<svg ", '<svg class="gp-pen" ') : ""}${dot(id)}${cut(n)}</button></div>`;
  }

  // Shown once, the first time a project has more than one graph.
  const hintSeen = () => { try { return localStorage.getItem(HINT_KEY) === "1"; } catch { return true; } };
  function dismissHint() {
    try { localStorage.setItem(HINT_KEY, "1"); } catch { /* storage off */ }
    document.querySelector("#graph-panel .gp-bubble")?.remove();
  }

  function bar() {
    const n = S.graphs.length, shown = S.visible.length, all = shown === n;
    const bubble = hintSeen() ? "" : `<div class="gp-bubble" role="status"><span>New edits go to ✎ ${cut(esc(name(writeId())))}. Click another graph's name to write there.</span>` +
      `<button type="button" data-act="dismiss" aria-label="Dismiss" title="Dismiss">${icon("x")}</button></div>`;
    return `<button class="gp-plain gp-count" data-act="pick" title="Select graphs" aria-label="Graphs: ${shown} of ${n} visible" aria-haspopup="dialog">` +
      `<span class="gp-title">Graphs</span>${shown}/${n}${icon("down")}</button>` +
      `<button data-act="all" class="${all ? "gp-on" : ""}" aria-pressed="${all}" title="Show all graphs">All</button>` +
      `<div class="gp-scope"></div><button class="gp-more" data-act="pick" aria-haspopup="dialog" hidden></button>` +
      `<div class="gp-tools"><span class="gp-divider"></span>` +
      `<button class="gp-plain" data-act="manage" title="Manage graphs" aria-label="Manage graphs" aria-haspopup="dialog">${icon("manage")}<span class="gp-text">Manage graphs</span></button>` +
      `<button class="gp-plain" data-act="inspect" title="Inspect statements" aria-label="Inspect statements" aria-haspopup="dialog">${icon("inspect")}<span class="gp-text">Inspect statements</span></button></div>${bubble}`;
  }

  // As many chips as the scope's width holds; the rest stay behind +N. The write target is kept in view.
  function fit() {
    const el = document.getElementById("graph-panel"), host = el?.querySelector(".gp-scope"), more = el?.querySelector(".gp-more");
    if (!host || !more || !S) return;
    const focus = el.contains(document.activeElement) ? where(document.activeElement) : null;
    const ids = S.graphs.map((g) => g.id);
    const place = (order) => {
      host.innerHTML = "";
      more.hidden = false;
      more.textContent = "+" + ids.length;
      for (const id of order) {
        host.insertAdjacentHTML("beforeend", chip(id));
        if (!host.clientWidth || host.scrollWidth > host.clientWidth) { host.lastChild.remove(); break; }
      }
    };
    place(ids);
    if (host.children.length && !host.querySelector(`[data-id="${CSS.escape(S.write)}"]`))
      place([S.write, ...ids.filter((id) => id !== S.write)]);
    const rest = ids.length - host.children.length;
    more.hidden = !rest;
    more.textContent = "+" + rest;
    more.title = `${rest} more graph${rest === 1 ? "" : "s"}`;
    more.setAttribute("aria-label", more.title);
    lock(el);
    placeBubble(el);
    if (focus) refocus(el, focus);
  }

  // The hint hangs under the write-target chip, inside the window and clear of the inspector.
  function placeBubble(el) {
    const bubble = el.querySelector(".gp-bubble"), chip = el.querySelector(".gp-chip.target");
    if (!bubble || !chip) return;
    const base = el.getBoundingClientRect(), c = chip.getBoundingClientRect();
    const insp = [...document.querySelectorAll(".inspector")].find((i) => i.offsetParent !== null);
    const right = Math.min(innerWidth - 16, insp ? insp.getBoundingClientRect().left - 16 : Infinity);
    const width = Math.max(160, Math.min(360, right - 16));
    bubble.style.maxWidth = `${width}px`;
    const w = Math.min(bubble.getBoundingClientRect().width, width);
    const left = Math.max(16, Math.min(c.left, right - w));
    bubble.style.left = `${Math.round(left - base.left)}px`;
    bubble.style.setProperty("--arrow-x", `${Math.round(Math.max(12, Math.min(c.left + 20 - left, w - 12)))}px`);
  }

  // Focus survives re-rendering: the same action on the same graph gets it back.
  const where = (a) => a.dataset?.act ? { act: a.dataset.act, id: a.closest("[data-id]")?.dataset.id } : null;
  function refocus(root, f) {
    if (!f) return;
    const row = f.id ? root.querySelector(`[data-id="${CSS.escape(f.id)}"]`) : root;
    row?.querySelector(`[data-act="${f.act}"]`)?.focus();
  }

  function onClick(e) {
    const b = e.target.closest("button[data-act]");
    if (!b || !S) return;
    const id = b.closest("[data-id]")?.dataset.id, act = b.dataset.act;
    if (act === "write" && locked()) return toast(LOCK);
    if (act === "pick") openDialog("graphs");
    else if (act === "dismiss") dismissHint();
    else if (act === "manage" || act === "add") openDialog("manage", act === "add");
    else if (act === "inspect") run(async () => {
      const current = S, snapshot = await CB.current();
      if (current === S) { S = snapshot; openDialog("inspect"); }
    });
    else choose(act, id, false);
  }

  function choose(act, id, keep) {
    const vis = S.visible.slice();
    if (act === "toggle") {
      const next = vis.includes(id) ? vis.filter((v) => v !== id) : S.graphs.map((g) => g.id).filter((g) => g === id || vis.includes(g));
      if (!next.length) return toast("At least one graph must stay visible.");
      select(next, next.includes(S.write) ? S.write : next[0], keep);
    } else if (act === "isolate") select([id], id);
    else if (act === "write") { dismissHint(); return select(vis.includes(id) ? vis : [...vis, id], id); }
    else if (act === "all") select(S.graphs.map((g) => g.id), S.write, keep);
  }

  // ---- context menu of a chip: right-click, long press, ContextMenu / Shift+F10 on the name.
  function closeMenu(back = false) {
    if (!menu) return;
    const { el, id } = menu;
    menu = null;
    el.remove();
    document.removeEventListener("pointerdown", outside, true);
    if (back) document.querySelector(`#graph-panel [data-id="${CSS.escape(id)}"] .gp-name`)?.focus();
  }
  function outside(e) { if (menu && !menu.el.contains(e.target)) closeMenu(); }

  function openMenu(id, at) {
    closeMenu();
    const g = S.graphs.find((x) => x.id === id);
    if (!g) return;
    const on = S.visible.includes(id), index = S.graphs.indexOf(g);
    const items = [
      ["write", "Write new edits here", id === writeId() && on || locked()],
      ["isolate", "Show only this graph", S.visible.length === 1 && on],
      ["toggle", on ? "Hide" : "Show", false],
      null,
      index ? ["rename", "Rename…", false] : null,
    ].filter((x, i, a) => x !== null || (i > 0 && a[i + 1]));
    const el = document.createElement("div");
    el.className = "menu gp-menu";
    el.setAttribute("role", "menu");
    el.setAttribute("aria-label", `Graph ${name(id)}`);
    el.innerHTML = items.map((it) => it
      ? `<button type="button" role="menuitem" data-item="${it[0]}"${it[2] ? " aria-disabled=\"true\"" : ""}${it[0] === "write" && locked() ? ` title="${LOCK}"` : ""}>${esc(it[1])}</button>`
      : `<div class="menu-sep" role="separator"></div>`).join("");
    document.body.append(el);
    const r = el.getBoundingClientRect();
    el.style.left = `${Math.max(8, Math.min(at.x, innerWidth - r.width - 8))}px`;
    el.style.top = `${Math.max(8, Math.min(at.y, innerHeight - r.height - 8))}px`;
    menu = { el, id };
    const list = () => [...el.querySelectorAll('[role="menuitem"]')];
    list()[0]?.focus();
    el.addEventListener("click", (e) => {
      const b = e.target.closest("[data-item]");
      if (!b) return;
      const item = b.dataset.item;
      closeMenu();
      if (b.getAttribute("aria-disabled") === "true") { if (item === "write" && locked()) toast(LOCK); return refocusName(id); }
      if (item === "rename") { openDialog("manage"); renaming = id; fillDialog(); return; }
      choose(item, id, false);
      refocusName(id);
    });
    el.addEventListener("keydown", (e) => {
      const all = list(), i = all.indexOf(document.activeElement);
      const go = (n) => { e.preventDefault(); all[(n + all.length) % all.length]?.focus(); };
      if (e.key === "ArrowDown") go(i + 1);
      else if (e.key === "ArrowUp") go(i - 1);
      else if (e.key === "Home") go(0);
      else if (e.key === "End") go(all.length - 1);
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
      else if (e.key === "Tab") { e.preventDefault(); closeMenu(true); }
    });
    document.addEventListener("pointerdown", outside, true);
  }
  const refocusName = (id) => queueMicrotask(() => setTimeout(() => document.querySelector(`#graph-panel [data-id="${CSS.escape(id)}"] .gp-name`)?.focus(), 0));
  const nameAt = (e) => e.target.closest?.(".gp-chip .gp-name");
  const nameBox = (b) => { const r = b.getBoundingClientRect(); return { x: r.left, y: r.bottom + 4 }; };

  function bindMenu(el) {
    el.addEventListener("contextmenu", (e) => {
      const b = nameAt(e);
      if (!b || !S) return;
      e.preventDefault();
      const id = b.closest("[data-id]").dataset.id;
      // From the keyboard the event carries no pointer position: open below the name.
      openMenu(id, e.clientX || e.clientY ? { x: e.clientX, y: e.clientY } : nameBox(b));
    });
    el.addEventListener("keydown", (e) => {
      const b = nameAt(e);
      if (!b || !S || !(e.key === "ContextMenu" || (e.key === "F10" && e.shiftKey))) return;
      e.preventDefault();
      openMenu(b.closest("[data-id]").dataset.id, nameBox(b));
    });
    // Touch: a long press opens it, and the click that follows the release must not write.
    el.addEventListener("pointerdown", (e) => {
      const b = nameAt(e);
      if (!b || !S || e.pointerType === "mouse") return;
      const start = { x: e.clientX, y: e.clientY }, id = b.closest("[data-id]").dataset.id;
      clearTimeout(press?.timer);
      press = { fired: false, timer: setTimeout(() => { press.fired = true; openMenu(id, nameBox(b)); }, 500), start };
    });
    const cancel = (e) => {
      if (!press) return;
      if (e.type === "pointermove" && Math.hypot(e.clientX - press.start.x, e.clientY - press.start.y) < 8) return;
      clearTimeout(press.timer);
      if (!press.fired) press = null;
    };
    for (const t of ["pointerup", "pointercancel", "pointermove"]) el.addEventListener(t, cancel);
    el.addEventListener("click", (e) => {
      if (press?.fired && nameAt(e)) { e.stopPropagation(); e.preventDefault(); }
      press = null;
    }, true);
  }

  function pickHtml() {
    const q = query.toLowerCase(), manage = mode === "manage", write = mode === "write";
    const rows = S.graphs.map((g, i) => {
      if (q && !label(g).toLowerCase().includes(q) && !g.name.toLowerCase().includes(q)) return "";
      const n = esc(label(g)), head = `<li class="gp-entry" data-id="${esc(g.id)}" aria-current="${g.id === S.write}">`;
      if (manage && renaming === g.id) return head +
        `<form class="gp-rename" data-form="rename">${dot(g.id)}<input class="gp-mono" name="name" value="${esc(g.name)}" aria-label="New name for ${n}" required>` +
        `<button class="gp-on">Rename</button><button type="button" data-act="cancel">Cancel</button></form></li>`;
      return head + (write ? "" : toggle(g.id)) +
        `<button class="gp-entry-name" data-act="${write ? "write" : "isolate"}"${write && locked() ? ` aria-disabled="true" title="${LOCK}"` : ` title="${write ? "Write to" : "Show only"} ${n}"`}>${dot(g.id)}<span>${n}</span></button>` +
        (g.id === S.write ? `<span class="gp-target">Write target</span>` : "") +
        (manage ? `<small title="Statements">${g.triples.length}</small>` : "") +
        (manage && i ? `<button data-act="edit" title="Rename ${n}" aria-label="Rename ${n}">${icon("pen")}</button>` +
          `<button data-act="delete" title="Delete ${n}" aria-label="Delete ${n}">${icon("x")}</button>` : "") +
        `</li>`;
    }).join("");
    return `<input class="gp-find" type="search" placeholder="Search graphs…" aria-label="Search graphs" value="${esc(query)}">` +
      `<ul class="gp-pick">${rows || `<li class="gp-empty">No matches</li>`}</ul>` +
      (manage ? `<form class="gp-row gp-create" data-form="create"><input class="gp-mono" name="name" placeholder="https://example.org/graph or _:label" aria-label="New graph name" required>` +
        `<button class="gp-on">${icon("plus")}Add graph</button></form>` : "");
  }

  function inspectHtml() {
    const seen = new Map();
    for (const g of S.graphs) for (const t of g.triples) {
      const k = JSON.stringify(t);
      if (!seen.has(k)) seen.set(k, { t, gs: [] });
      seen.get(k).gs.push(g.id);
    }
    const f = filter.toLowerCase();
    const rows = [...seen.values()].filter(({ t }) => !f || t.some((x) => x.toLowerCase().includes(f) || term(x).toLowerCase().includes(f)));
    const list = rows.slice(0, 500).map(({ t, gs }) => `<li><code>${t.map((x) => esc(term(x))).join(" ")}</code><span class="gp-origins">` +
      (gs.length > 1 ? `<span class="gp-dup" title="Duplicate in ${gs.length} graphs">×${gs.length}</span>` : "") +
      gs.map((id) => `<span class="gp-badge">${dot(id)}${esc(name(id))}` +
        `<button data-act="remove" data-g="${esc(id)}" data-t="${esc(JSON.stringify(t))}" title="Remove from this graph">${icon("x")}</button></span>`).join("") +
      `</span></li>`).join("");
    const opts = S.graphs.map((g) => `<option value="${esc(g.id)}"${g.id === S.write ? " selected" : ""}>${esc(label(g))}</option>`).join("");
    return `<input class="gp-filter" placeholder="Filter statements…" value="${esc(filter)}">` +
      `<small>${rows.length} of ${seen.size} statements${rows.length > 500 ? " (first 500 shown)" : ""}</small><ul class="gp-stmts">${list}</ul>` +
      `<form class="gp-add" data-form="add"><select name="graph" aria-label="Graph">${opts}</select>` +
      `<input class="gp-mono" name="s" placeholder="subject IRI or _:label" required><input class="gp-mono" name="p" placeholder="predicate IRI" required>` +
      `<select name="kind" aria-label="Object kind"><option value="iri">IRI</option><option value="lit">Literal</option></select>` +
      `<input class="gp-mono" name="o" placeholder="object" required><input class="gp-mono" name="dt" placeholder="datatype IRI"><input class="gp-mono" name="lang" placeholder="lang">` +
      `<button class="gp-on">${icon("plus")}Add</button></form>`;
  }

  function fillDialog() {
    if (!dlg || !dlg.open || !S) return;
    const active = document.activeElement, typing = active && dlg.contains(active) && active.matches("input.gp-filter,input.gp-find");
    const pos = typing ? active.selectionStart : null, focus = !typing && dlg.contains(active) ? where(active) : null;
    const list = dlg.querySelector(".gp-stmts,.gp-pick"), scroll = list?.scrollTop;
    const head = mode === "inspect"
      ? `<button class="gp-plain" data-act="close" title="Close" aria-label="Close">${icon("x")}</button>`
      : (mode === "graphs" ? `<button data-act="all" class="${S.visible.length === S.graphs.length ? "gp-on" : ""}" title="Show all graphs">All</button>` : "") +
        `<button data-act="close">Done</button>`;
    dlg.className = `gp-dialog gp-${mode}`;
    dlg.innerHTML = `<div class="gp-row gp-head"><b id="gp-dialog-title">${TITLES[mode]}</b><span class="gp-grow"></span>${head}</div>` +
      (mode === "inspect" ? inspectHtml() : pickHtml());
    const next = dlg.querySelector(".gp-stmts,.gp-pick");
    if (next && scroll) next.scrollTop = scroll;
    if (mode !== "inspect") lock(dlg, "[data-act=toggle],[data-act=isolate],[data-act=write],[data-act=all]");
    if (typing) {
      const i = dlg.querySelector(active.classList.contains("gp-find") ? ".gp-find" : ".gp-filter");
      i.focus(); i.setSelectionRange(pos, pos);
    } else if (renaming) dlg.querySelector(".gp-rename input")?.focus();
    else if (focus) refocus(dlg, focus);
  }

  function openDialog(m, create = false) {
    if (!dlg) {
      dlg = document.createElement("dialog");
      dlg.setAttribute("aria-labelledby", "gp-dialog-title");
      document.body.append(dlg);
      dlg.addEventListener("click", onDialogClick);
      dlg.addEventListener("submit", onDialogSubmit);
      dlg.addEventListener("input", (e) => {
        if (e.target.classList.contains("gp-filter")) { filter = e.target.value; fillDialog(); }
        else if (e.target.classList.contains("gp-find")) { query = e.target.value; fillDialog(); }
      });
      dlg.addEventListener("cancel", (e) => { if (renaming) { e.preventDefault(); renaming = null; fillDialog(); dlg.querySelector(".gp-find")?.focus(); } });
      dlg.addEventListener("close", () => { renaming = null; });
    }
    if (m !== mode || !dlg.open) { query = ""; renaming = null; }
    mode = m;
    if (!dlg.open) dlg.showModal();
    fillDialog();
    if (create) dlg.querySelector(".gp-create input")?.focus();
    else if (m !== "inspect") dlg.querySelector(".gp-find")?.focus();
  }

  function onDialogClick(e) {
    if (e.target === dlg) return dlg.close();
    const b = e.target.closest("button[data-act]");
    if (!b || !S) return;
    const li = b.closest("li[data-id]"), id = li?.dataset.id, act = b.dataset.act;
    if (act === "close") dlg.close();
    else if (act === "toggle" || act === "all") choose(act, id, true);
    else if (act === "write" && locked()) toast(LOCK);
    else if (act === "isolate" || act === "write") { dlg.close(); choose(act, id, false); }
    else if (act === "edit") { renaming = id; fillDialog(); }
    else if (act === "cancel") { renaming = null; fillDialog(); refocus(dlg, { act: "edit", id }); }
    else if (act === "delete") {
      const g = S.graphs.find((x) => x.id === id);
      if (confirm(`Delete graph ${label(g)} and its ${g.triples.length} statements?`)) propose([{ op: "delete_graph", graph: g.id }]);
    } else if (act === "remove") propose([toOp("remove", b.dataset.g, JSON.parse(b.dataset.t))]);
  }

  function onDialogSubmit(e) {
    e.preventDefault();
    const f = e.target, v = (n) => (f.elements[n]?.value || "").trim();
    if (f.dataset.form === "create") return propose([{ op: "create_graph", name: v("name") }]);
    if (f.dataset.form === "rename") {
      const id = f.closest("li[data-id]").dataset.id;
      if (v("name") === S.graphs.find((g) => g.id === id)?.name) { renaming = null; return fillDialog(); }
      return propose([{ op: "rename_graph", graph: id, name: v("name") }]);
    }
    let o = v("o");
    if (v("kind") === "lit") {
      o = { value: f.elements.o.value };
      if (v("lang")) o.lang = v("lang");
      else if (v("dt")) o.datatype = v("dt");
    }
    propose([{ op: "add", graph: v("graph"), s: v("s"), p: v("p"), o }]);
  }

  // A single-graph project shows only "+ Graph" in the workspace bar, ahead of the reasoning control when it is there.
  function dock(el, single) {
    const tabs = document.querySelector(".workspace-bar");
    if (!tabs) return;
    if (!single) { if (el.parentNode === tabs) tabs.after(el); return; }
    let anchor = tabs.querySelector("#run-reasoning");
    while (anchor && anchor.parentNode !== tabs) anchor = anchor.parentNode;
    if (anchor ? el.nextSibling !== anchor : el.parentNode !== tabs || el.nextSibling) tabs.insertBefore(el, anchor || null);
  }

  window.renderGraphPanel = function (store, callbacks) {
    const changed = S !== store;
    if (changed && dlg?.open && (!stay || mode === "inspect")) dlg.close();
    S = store; CB = callbacks || {};
    const el = document.getElementById("graph-panel");
    if (!el) return;
    if (!el.dataset.gpBound) {
      el.addEventListener("click", onClick);
      bindMenu(el);
      new ResizeObserver(() => {
        if (el.clientWidth !== width) { width = el.clientWidth; if (S && S.graphs?.length > 1) fit(); }
      }).observe(el);
      el.dataset.gpBound = "1";
    }
    if (!S || !S.graphs || !S.graphs.length) { el.hidden = true; el.innerHTML = ""; if (dlg?.open) dlg.close(); return; }
    const focus = el.contains(document.activeElement) ? where(document.activeElement) : null;
    el.hidden = false;
    const single = S.graphs.length === 1;
    dock(el, single);
    el.className = single ? "gp-panel gp-single" : "gp-panel";
    el.innerHTML = single
      ? `<button class="gp-plain" data-act="add" title="Add a named graph" aria-label="Add a named graph" aria-haspopup="dialog">${icon("plus")}<span>Graph</span></button>`
      : bar();
    if (!single) { width = el.clientWidth; fit(); }
    lock(el);
    if (focus) refocus(el, focus);
    if (changed && dlg?.open && mode !== "inspect") fillDialog();
  };
  window.renderGraphPanel.parseLiteral = parseLiteral;
  // For the instance inspector: where new edits go, which graphs hold a statement, and a way to change the target.
  const swatch = (g) => ({ id: g.id, name: label(g), full: g.name || label(g), color: color(g.id) });
  window.renderGraphPanel.writeInfo = () => (S && S.graphs?.length > 1 ? swatch(S.graphs.find((g) => g.id === writeId())) : null);
  window.renderGraphPanel.pendingChanged = () => { if (S) window.renderGraphPanel(S, CB); };
  window.renderGraphPanel.openWrite = () => { if (S?.graphs?.length) openDialog("write"); };
  window.renderGraphPanel.setWrite = (id) => { if (S?.graphs?.some((g) => g.id === id)) return choose("write", id, false); };
  /** The visible graphs that hold the statement s p o (o: IRI, blank node label, or a literal as {value, lang, datatype}). */
  window.renderGraphPanel.holders = (s, p, o) => {
    if (!S?.graphs) return [];
    const xsdString = "http://www.w3.org/2001/XMLSchema#string", same = (t) => {
      if (typeof o === "string") return t === o;
      if (!t.startsWith('"')) return false;
      const lit = parseLiteral(t);
      return lit.value === o.value && (lit.lang || "").toLowerCase() === (o.lang || "").toLowerCase()
        && (lit.lang ? true : (lit.datatype || xsdString) === (o.datatype || xsdString));
    };
    return S.graphs.filter((g) => S.visible.includes(g.id) && g.triples.some(([a, b, c]) => a === s && b === p && same(c))).map(swatch);
  };
})();
