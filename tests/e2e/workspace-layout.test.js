"use strict";
// Issue #78: the workspace shell. Brand and file actions in the header, project
// tabs below with a status dot on every tab, the TBox/ABox/Shapes switch at the
// top of the left column in every view, ontology settings and the save status
// in the status bar; the canvas controls (Ask, hops) stay where they were.
// Run through tests/test_e2e.py. Env: BASE_URL, OUT_DIR (optional screenshots).
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const ABOX = path.join(ROOT, "tests", "fixtures", "abox-roundtrip.ttl");
const OUT = process.env.OUT_DIR;
const small = (prefix, term) => ({ metadata: { prefix, ontoIRI: `https://example.org/${prefix}/` }, classes: [{ id: `${prefix}:${term}` }] });

const box = (page, sel) => page.locator(sel).first().boundingBox();
/** The element at the centre of `sel` is `sel` itself or inside it: nothing covers it. */
async function onTop(page, sel) {
  return page.locator(sel).first().evaluate((el) => {
    const r = el.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return Boolean(hit && (el === hit || el.contains(hit)));
  });
}
/** The header holds the brand at the left and Open ▾, Save, Export ▾ at the right, and nothing else. */
async function exactHeader(page, width) {
  const shown = await page.locator(".topbar > *").evaluateAll((els) => els
    .filter((el) => el.getClientRects().length && el.tagName !== "INPUT")
    .map((el) => el.className));
  assert.deepEqual(shown.filter((c) => c !== "spacer"), ["brand", "file-actions"], `${width}px: header holds ${shown}`);
  const actions = await page.locator(".topbar .file-actions > *").evaluateAll((els) => els.map((el) => el.querySelector(":scope > button")?.id || el.id));
  assert.deepEqual(actions, ["open-menu-btn", "save-btn", "export-menu-btn"], `${width}px: file actions in their order`);
  // Above 1090 px the button reads "Export"; below, only its icon is left (the name stays as aria-label and title).
  assert.equal((await page.locator("#export-menu-btn").innerText()).trim(), width > 1090 ? "Export" : "", `${width}px: Export label`);
  assert.equal(await page.locator("#export-menu-btn").getAttribute("aria-label"), "Export");
  const header = await box(page, ".topbar"), brand = await box(page, ".topbar .brand");
  const open = await box(page, "#open-menu-btn"), exp = await box(page, "#export-menu-btn");
  assert.ok(brand.x < 20 && brand.x + brand.width < open.x, `${width}px: brand left of the file actions`);
  assert.ok(header.width - (exp.x + exp.width) <= 20 && exp.x + exp.width <= width, `${width}px: Export ends the header`);
  assert.ok(await page.locator(".topbar").evaluate((el) => el.scrollWidth <= el.clientWidth), `${width}px: the header fits`);
}
async function shot(page, name) {
  if (!OUT) return;
  fs.mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: path.join(OUT, name) });
}

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => d.accept());
    await page.goto(process.env.BASE_URL);
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "first.json"), small("one", "A"));
    await page.locator(".term", { hasText: "one:A" }).waitFor();

    // 1. Header: only the brand, left, and the file actions, right.
    const header = await box(page, ".topbar");
    await exactHeader(page, 1440);
    assert.equal(await page.locator(".topbar #view-switch, .topbar #ontology-btn, .topbar #save-status, .topbar #history-buttons").count(), 0, "no view switch, settings, status or history in the header");
    // History: right after the tabs, before the graph controls (and the reasoning entry at the end).
    const order = await page.locator(".workspace-bar > *").evaluateAll((els) => els.map((el) => el.id || el.className));
    assert.deepEqual(order.slice(0, 2), ["tabs", "history-buttons"], `history follows the tabs: ${order}`);
    assert.ok(order.indexOf("graph-panel") < 0 || order.indexOf("graph-panel") > 1, "graph controls after history");
    assert.equal(order.at(-1), "reasoning-entry", `the reasoning entry ends the bar: ${order}`);
    assert.ok(order.indexOf("graph-panel") < 0 || order.indexOf("graph-panel") === order.length - 2, `graph controls just before the reasoning entry: ${order}`);
    assert.deepEqual(await page.locator("#history-buttons button").evaluateAll((els) => els.map((el) => el.id)), ["undo-btn", "redo-btn", "history-btn"]);
    assert.ok((await box(page, "#undo-btn")).height <= 32, "compact history buttons");
    await page.click("#open-menu-btn");
    assert.ok(await page.locator("#open-menu").isVisible(), "Open menu opens");
    await page.keyboard.press("Escape");
    await page.click("#export-menu-btn");
    assert.ok(await page.locator("#export-menu").isVisible(), "Export menu opens");
    await page.keyboard.press("Escape");

    // 2. Project tabs directly below the header, in the workspace bar.
    const bar = await box(page, ".workspace-bar");
    assert.ok(Math.abs(bar.y - (header.y + header.height)) <= 1, "tabs row follows the header");
    assert.equal(await page.locator(".workspace-bar > #tabs").count(), 1);

    // 3. The view switch: top of the left column, uncovered and in one place in every view.
    const spots = {}, geo = {};
    for (const [name, id, pane] of [["TBox", "view-canvas", "#ontology-terms"], ["ABox", "view-instances", ".instance-side"], ["Shapes", "view-shapes", "#ontology-terms"]]) {
      await page.locator(`#${id}`).click();
      assert.equal(await page.locator(`#${id}`).getAttribute("aria-pressed"), "true", `${name} pressed`);
      const sw = await box(page, "#view-switch");
      const side = await box(page, pane);
      assert.ok(sw.x >= side.x && sw.x + sw.width <= side.x + side.width, `${name}: switch inside the left column`);
      assert.ok(sw.y - bar.y - bar.height < 20, `${name}: switch at the top of the column`);
      for (const b of ["#view-canvas", "#view-instances", "#view-shapes"]) assert.ok(await onTop(page, b), `${name}: ${b} is not covered`);
      assert.equal(await page.locator("#crumb-view").textContent(), name, `${name} named in the status bar`);
      spots[name] = sw;
      // The segments and their badges are laid out the same in every view (#82): equal columns inside 216 px, no icons, badges inside.
      geo[name] = await page.evaluate(() => [...document.querySelectorAll("#view-switch button")].map((b) => {
        const r = b.getBoundingClientRect(), c = b.querySelector(".view-count"), cr = c && c.textContent ? c.getBoundingClientRect() : null;
        return { x: r.x, w: r.width, h: r.height, svg: b.querySelectorAll("svg").length, scroll: b.scrollWidth <= b.clientWidth, badge: cr ? [cr.height, cr.left >= r.left && cr.right <= r.right] : null };
      }));
    }
    assert.deepEqual(geo.ABox.map(({ x, w, h, svg }) => [x, w, h, svg]), geo.TBox.map(({ x, w, h, svg }) => [x, w, h, svg]), "segments identical in ABox");
    assert.deepEqual(geo.Shapes.map(({ x, w, h, svg }) => [x, w, h, svg]), geo.TBox.map(({ x, w, h, svg }) => [x, w, h, svg]), "segments identical in Shapes");
    assert.ok(geo.TBox.every((b) => b.w === geo.TBox[0].w && b.scroll), "equal segments, labels not clipped");
    assert.ok(geo.TBox[2].x + geo.TBox[2].w - geo.TBox[0].x <= 216, "within the 216 px content width");
    for (const b of Object.values(geo).flat().filter((b) => b.badge)) assert.deepEqual(b.badge, [14, true], "badges 14 px high, inside their segment");
    assert.deepEqual(spots.ABox, spots.TBox, "same place in ABox");
    assert.deepEqual(spots.Shapes, spots.TBox, "same place in Shapes");
    assert.ok(await onTop(page, "#search"), "the terms search starts below the switch");

    // 4. ABox: its list starts below the switch; hops, reasoning and Ask stay.
    await page.locator("#view-instances").click();
    await page.evaluate(([name, text]) => {
      const dt = new DataTransfer();
      dt.items.add(new File([text], name, { type: "text/turtle" }));
      document.body.dispatchEvent(new DragEvent("drop", { dataTransfer: dt, bubbles: true, cancelable: true }));
    }, [path.basename(ABOX), fs.readFileSync(ABOX, "utf8")]);
    await page.click("#drop-import button[type=submit]");
    await page.locator('[data-dataset="abox-roundtrip.ttl"]').waitFor();
    const sw = await box(page, "#view-switch");
    for (const sel of ["#add-dataset-btn", '[data-dataset="abox-roundtrip.ttl"]', "#instance-search"]) {
      const b = await box(page, sel);
      assert.ok(b.y >= sw.y + sw.height, `${sel} below the switch`);
      assert.ok(await onTop(page, sel), `${sel} not covered`);
    }
    // Reasoning runs from the project's entry in the workspace bar (#72).
    assert.equal(await page.locator(".workspace-bar #run-reasoning").count(), 1, "reasoning entry in the workspace bar");
    assert.ok(await onTop(page, "#run-reasoning"), "#run-reasoning not covered");
    assert.deepEqual(await page.locator("#instance-hops option").allTextContents(), ["1 hop", "2 hops", "All"]);
    assert.ok(await page.locator("#instance-hops").isVisible(), "hops visible");
    await page.selectOption("#instance-hops", "2");
    assert.equal(await page.locator("#instance-hops").inputValue(), "2");
    await page.selectOption("#instance-hops", "1");
    assert.ok(await page.locator("#model-btn").isVisible(), "Ask in the ABox canvas");
    const ask = await box(page, "#model-btn"), zoom = await box(page, "#instance-canvas .zoombar");
    assert.ok(ask.x + ask.width <= zoom.x && Math.abs((ask.y + ask.height / 2) - (zoom.y + zoom.height / 2)) <= 2, "Ask left of the ABox zoom bar");
    await shot(page, "layout-abox-1440.png");

    // 5. Ontology settings from the status bar, also from the ABox view.
    await page.click("#ontology-btn");
    assert.equal(await page.locator("#view-canvas").getAttribute("aria-pressed"), "true", "settings show in the TBox view");
    assert.ok(await page.locator("#inspector").isVisible());
    assert.ok(await page.locator("#model-btn").isVisible(), "Ask in the TBox canvas");
    const tAsk = await box(page, "#model-btn"), tZoom = await box(page, "#canvas > .zoombar");
    assert.ok(tAsk.x + tAsk.width <= tZoom.x, "Ask left of the TBox zoom bar");

    // 6. Save states: per tab, also inactive ones, and in the status bar.
    await page.click("#tool-add");
    await page.waitForFunction(() => document.querySelector("#save-status").textContent.startsWith("Unsaved changes"));
    assert.ok(await page.locator(".statusbar #save-status").isVisible(), "save status in the status bar");
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "second.json"), small("two", "B"));
    await page.locator(".tab").nth(1).waitFor();
    const first = page.locator(".tab").first();
    assert.equal(await first.getAttribute("aria-selected"), "false");
    const dot = first.locator(".tab-dirty");
    assert.equal(await dot.count(), 1, "the inactive tab keeps its dot");
    assert.equal(await dot.getAttribute("role"), "img");
    assert.match(await dot.getAttribute("aria-label"), /unsaved/);
    assert.match(await first.getAttribute("title"), /^first\.json · Unsaved changes/);
    await first.focus();
    await page.keyboard.press("Enter");
    assert.equal(await page.locator(".tab").first().getAttribute("aria-selected"), "true", "Enter on a tab opens it");
    await page.keyboard.press("Control+s");
    await page.waitForFunction(() => document.querySelector("#save-status").textContent.startsWith("Saved in browser"));
    assert.equal(await page.locator(".tab").first().locator(".tab-dirty.unexported").count(), 1, "saved, not exported: a ring");
    await page.evaluate(() => { Storage.prototype.setItem = () => { throw new DOMException("full", "QuotaExceededError"); }; });
    await page.click("#tool-add");
    await page.click("#save-btn");
    await page.waitForFunction(() => /^Not kept/.test(document.querySelector("#save-status").textContent));
    assert.equal(await page.locator("#save-status").evaluate((el) => el.classList.contains("err")), true, "a failed write shows as an error");
    assert.match(await page.locator("#save-status").getAttribute("title"), /^Not kept/);
    await shot(page, "layout-tbox-1440.png");

    // 6b. Shapes header: the title stays readable; the actions wrap below it, clear of the text, the switch and the inspector.
    await page.locator("#view-shapes").click();
    await page.locator(".shapes-head h1").waitFor();
    const overlaps = (a, b) => a.x < b.x + b.width - 1 && b.x < a.x + a.width - 1 && a.y < b.y + b.height - 1 && b.y < a.y + a.height - 1;
    for (const width of [1440, 1100, 900, 768]) {
      await page.setViewportSize({ width, height: 760 });
      const view = await box(page, ".shapes-view"), insp = await box(page, "#inspector");
      const title = await box(page, ".shapes-head h1"), help = await box(page, ".shapes-head .help"), titles = await box(page, ".shapes-head .titles");
      assert.ok(title.height <= 30, `${width}px: Shapes title on one line (${title.height}px)`);
      assert.ok(help.width >= 240 && help.height <= 60, `${width}px: subtitle readable, not a column (${help.width}×${help.height})`);
      assert.ok(await onTop(page, ".shapes-head h1") && await onTop(page, ".shapes-head .help"), `${width}px: heading uncovered`);
      for (const sel of ["#shapes-check", "#shapes-validate", ".shapes-head .btn.primary"]) {
        const b = await box(page, sel);
        assert.ok(b.height <= 40, `${width}px: ${sel} on one line`);
        assert.ok(b.x >= view.x && b.x + b.width <= view.x + view.width + 1, `${width}px: ${sel} inside the Shapes view`);
        assert.ok(!insp || !overlaps(b, insp), `${width}px: ${sel} clear of the inspector`);
        assert.ok(!overlaps(b, titles), `${width}px: ${sel} clear of the heading`);
        assert.ok(await onTop(page, sel), `${width}px: ${sel} uncovered`);
      }
      await shot(page, `layout-shapes-${width}.png`);
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.locator("#view-canvas").click();

    // 7. Narrow windows: exact header; the switch, tabs, history and status stay reachable.
    for (const name of ["third", "fourth", "fifth"]) await page.evaluate(([raw, file]) => window.__semanticLoom.open(raw, file), [small(name, "C"), `${name}-with-a-longer-name.json`]);
    await page.locator(".tab").nth(4).waitFor();
    for (const width of [1440, 1024, 800, 560, 400]) {
      await page.setViewportSize({ width, height: 760 });
      await exactHeader(page, width);
      for (const pick of [0, 4]) {
        await page.locator(".tab").nth(pick).click();
        await page.waitForFunction((i) => document.querySelectorAll(".tab")[i].classList.contains("active"), pick);
        const tab = await box(page, ".tab.active"), strip = await box(page, "#tabs"), hist = await box(page, "#history-buttons");
        assert.ok(tab.x >= strip.x - 1 && tab.x + tab.width <= strip.x + strip.width + 1, `${width}px: active tab ${pick} not clipped`);
        assert.ok(tab.x + tab.width <= hist.x || tab.y + tab.height <= hist.y + 1, `${width}px: history does not cover the active tab`);
        assert.ok(await onTop(page, ".tab.active .tab-name"), `${width}px: active tab name uncovered`);
        if (pick === 4) assert.ok(await onTop(page, "#tab-add"), `${width}px: New tab in view after the last tab`);
      }
      for (const sel of ["#undo-btn", "#redo-btn", "#history-btn"]) assert.ok(await onTop(page, sel), `${width}px: ${sel} reachable`);
      for (const id of ["view-instances", "view-shapes", "view-canvas"]) {
        assert.ok(await page.locator(`#${id}`).isVisible() && await onTop(page, `#${id}`), `${width}px: ${id} reachable`);
        await page.locator(`#${id}`).click();
        assert.equal(await page.locator(`#${id}`).getAttribute("aria-pressed"), "true");
      }
      for (const sel of ["#open-menu-btn", "#save-btn", "#export-menu-btn", "#undo-btn", ".tab.active", "#ontology-btn", "#save-status"]) {
        const b = await box(page, sel);
        assert.ok(b && b.x >= 0 && b.x + b.width <= width + 1, `${width}px: ${sel} in the window`);
      }
      await shot(page, `layout-${width}.png`);
    }

    assert.deepEqual(errors, []);
    console.log("PASS layout: header, tabs with status dots, view switch in the left column, status bar");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
