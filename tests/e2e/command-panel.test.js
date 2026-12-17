"use strict";
// Issues #29, #45: the command panel floats over the canvas, frosted, at most 40% of the
// canvas height and 260 px, above the canvas bars. A revised proposal shows the net
// change (20 → 26, marked revised) and applies as one history entry. Hide and reopen
// keep the proposal; Escape minimizes it to the Ask button left of the zoom bar; changes open their item;
// a manual edit marks the proposal rebuilt; a validation report stays uncovered (#44). Env: BASE_URL, OUT_DIR.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const OUT = process.env.OUT_DIR;
fs.mkdirSync(OUT, { recursive: true });
const DATA = path.join(OUT, "building.ttl");
fs.writeFileSync(DATA, `@prefix ex: <https://example.org/building#> .
@prefix inst: <https://example.org/building/id/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
inst:Room101 a ex:Room ; rdfs:label "一楼会议室"@zh ; ex:area "20"^^xsd:decimal ; ex:next inst:Room102 .
inst:Room102 a ex:Room ; ex:area "18"^^xsd:decimal ; ex:next inst:Room103 .
inst:Room103 a ex:Room ; ex:area "30"^^xsd:decimal .
`);
const PROJECT = {
  metadata: { ontoIRI: "https://example.org/building", defaultPrefix: "ex", prefixes: ["ex=https://example.org/building#"] },
  classes: [{ id: "ex:Room", label_en: "Room" }],
  object_properties: [{ id: "ex:next", domain: ["ex:Room"], range: ["ex:Room"] }],
  data_properties: [{ id: "ex:area", domain: ["ex:Room"], range: ["xsd:decimal"] }],
  node_shapes: [{ id: "ex:RoomShape", targetClass: "ex:Room" }],
  property_shapes: [{ shape: "ex:RoomShape", path: "ex:area", minCount: "1" }],
};
const AREA = (from, to) => [
  { op: "remove", dataset: "D", s: "Room101", p: "ex:area", o: { value: from, datatype: "xsd:decimal" }, action: "Room101 的面积" },
  { op: "add", dataset: "D", s: "Room101", p: "ex:area", o: { value: to, datatype: "xsd:decimal" }, action: "Room101 的面积" },
];

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 760 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "building.json"), PROJECT);
    const chooser = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "Open", exact: true }).click();
    await page.getByRole("menuitem", { name: /^Open instance data/ }).click();
    await (await chooser).setFiles(DATA);
    await page.locator(".instance-subject").first().waitFor();

    // Pair a deterministic client through the panel's Connections.
    await page.locator("#model-btn").click();
    const panel = page.locator("#command-panel");
    await panel.waitFor();
    assert.match(await panel.innerText(), /Set up a model/);
    await page.locator("#panel-connections").click();
    await page.getByRole("button", { name: "Make token" }).click();
    const url = await page.locator("#model-url").inputValue();
    const token = await page.locator("#model-token").inputValue();
    await page.getByRole("button", { name: "Connect this page" }).click();
    await page.getByRole("button", { name: "Turn off" }).waitFor();
    await page.locator("#model-dialog").getByRole("button", { name: "Close" }).click();
    let rid = 0;
    const call = async (name, args = {}) => {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ jsonrpc: "2.0", id: ++rid, method: "tools/call", params: { name, arguments: args } }) });
      const body = await res.json();
      assert.ok(!body.result.isError, JSON.stringify(body));
      return body.result.structuredContent;
    };
    const ds = (await call("session")).tabs[0].datasets[0].id;
    const ops = (from, to) => AREA(from, to).map((o) => ({ ...o, dataset: ds }));

    // Focus the graph on Room103 at a chosen zoom: Room101 is then a neighbour's neighbour, maybe off screen.
    await page.locator('.instance-subject[aria-label="https://example.org/building/id/Room101"]').click();
    const zoomBefore = await page.locator("#instance-zoom").innerText();

    // 20 → 24, then the follow-up 24 → 26: one pending change 20 → 26, marked revised.
    let r = await call("propose", { instruction: "把 Room101 的面积改成 24", ops: [...ops("20", "24"),
      { op: "create", sheet: "classes", id: "ex:Garage", fields: {}, action: "Create Garage" }] });
    r = await call("proposal", { id: r.id, wait_seconds: 30 });
    assert.equal(r.phase, "ready", JSON.stringify(r));
    r = await call("propose", { replace: true, instruction: "把 Room101 的面积改成 26", ops: ops("20", "26") });
    r = await call("proposal", { id: r.id, wait_seconds: 30 });
    assert.equal(r.phase, "ready", JSON.stringify(r));
    assert.equal(r.actions.length, 1);
    assert.match(await panel.locator(".cp-dropped s").innerText(), /Garage/);
    assert.equal(await panel.locator(".cp-dropped .cp-revised").innerText(), "dropped");
    const rows = panel.locator(".cp-change");
    assert.equal(await rows.count(), 1, "one change: the removed and the added value read as old → new");
    assert.equal(await rows.first().locator(".cp-old").innerText(), '"20"^^xsd:decimal');
    assert.equal(await rows.first().locator(".cp-new").innerText(), '"26"^^xsd:decimal');
    assert.equal(await rows.first().locator(".cp-revised").innerText(), "revised");
    assert.match(await rows.first().getAttribute("aria-label"), /revised: Room101 ex:area "20"\^\^xsd:decimal → "26"\^\^xsd:decimal/);
    assert.match(await panel.locator(".cp-title").innerText(), /把 Room101 的面积改成 26/);

    // Geometry: frosted, within 40% of the canvas and 260 px, above the canvas bars, inside the canvas.
    const geo = await page.evaluate(() => {
      const box = (el) => { const r = el.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height }; };
      const p = document.getElementById("command-panel"), c = document.getElementById("instance-canvas");
      const cs = getComputedStyle(p);
      return { panel: box(p), canvas: box(c), bars: [...c.querySelectorAll(".zoombar, .instance-toolbar")].map(box),
        filter: cs.backdropFilter || cs.webkitBackdropFilter, background: cs.backgroundColor };
    });
    assert.ok(geo.panel.height <= 261, JSON.stringify(geo));
    assert.ok(geo.panel.left >= geo.canvas.left + 15 && geo.panel.right <= geo.canvas.right - 15, JSON.stringify(geo));
    for (const b of geo.bars) assert.ok(geo.panel.bottom <= b.top, `the panel leaves the canvas bars free: ${JSON.stringify(geo)}`);
    assert.match(geo.filter, /blur\(8px\)/);
    assert.match(geo.background, /rgba\(255, 255, 255, 0\.3\)/, "70% transparent");

    // Room101 is drawn above the panel, at the user's zoom.
    const shown = await page.evaluate(() => {
      const n = document.querySelector('#instance-world [data-id="https://example.org/building/id/Room101"]');
      const a = n.getBoundingClientRect(), p = document.getElementById("command-panel").getBoundingClientRect();
      return { nodeBottom: a.bottom, panelTop: p.top };
    });
    assert.ok(shown.nodeBottom <= shown.panelTop, JSON.stringify(shown));
    assert.equal(await page.locator("#instance-zoom").innerText(), zoomBefore, "panning keeps the zoom");
    await page.screenshot({ path: path.join(OUT, "command-panel.png") });

    // Issue #44: a validation report docked at the canvas bottom stays visible; the panel moves above it and the bars.
    await page.locator("#instance-validate").click();
    const report = page.locator("#instance-report .report");
    await report.waitFor({ timeout: 30000 });
    await page.waitForFunction(() => document.getElementById("command-panel").getBoundingClientRect().bottom
      <= document.querySelector("#instance-report .report").getBoundingClientRect().top, null, { timeout: 2000 }).catch(() => {});
    const over = await page.evaluate(() => {
      const box = (el) => { const r = el.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, height: r.height }; };
      const c = document.getElementById("instance-canvas");
      return { panel: box(document.getElementById("command-panel")), report: box(c.querySelector(".report")),
        bars: [...c.querySelectorAll(".zoombar, .instance-toolbar")].map(box), canvas: box(c) };
    });
    assert.ok(over.panel.bottom <= over.report.top, `the panel leaves the report free: ${JSON.stringify(over)}`);
    for (const b of over.bars) assert.ok(over.panel.bottom <= b.top, `and the bars above it: ${JSON.stringify(over)}`);
    assert.ok(over.panel.top >= over.canvas.top, JSON.stringify(over));
    await page.screenshot({ path: path.join(OUT, "command-panel-report.png") });

    // Issue #46: drag the panel's top edge to make it taller; never below the standard 260 px; double-click restores it.
    const panelEdge = panel.locator(".cp-resize");
    const dragPanel = async (dy) => {
      const b = await panelEdge.boundingBox();
      await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
      await page.mouse.down();
      await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2 + dy, { steps: 4 });
      await page.mouse.up();
      return page.evaluate(() => parseFloat(document.getElementById("command-panel").style.maxHeight));
    };
    const tall = await dragPanel(-120);
    assert.ok(tall > 260, `taller than the standard: ${tall}`);
    assert.equal(await page.evaluate(() => Number(localStorage.getItem("loom.panel.height"))), tall);
    assert.equal(await dragPanel(400), 260, "never below the standard height");
    await panelEdge.dblclick();
    assert.equal(await page.evaluate(() => localStorage.getItem("loom.panel.height")), null);
    assert.equal(await panel.evaluate((p) => p.style.height), "", "back to growing with the conversation");

    // Issue #46: drag the report's top edge; the bars and the panel follow; it keeps at least 112 px.
    const edge = report.locator(".report-resize");
    const dragTo = async (dy) => {
      const b = await edge.boundingBox();
      await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
      await page.mouse.down();
      await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2 + dy, { steps: 4 });
      await page.mouse.up();
      await page.waitForTimeout(50);
      return page.evaluate(() => ({ report: document.querySelector("#instance-report .report").getBoundingClientRect().toJSON(),
        zoom: document.querySelector("#instance-canvas .zoombar").getBoundingClientRect().toJSON(),
        panel: document.getElementById("command-panel").getBoundingClientRect().toJSON(), stored: localStorage.getItem("loom.report.height") }));
    };
    let g = await dragTo(-60);
    assert.ok(Math.abs(g.report.height - (over.report.height + 60)) <= 2, `taller by 60: ${JSON.stringify(g)} vs ${over.report.height}`);
    assert.ok(g.zoom.bottom <= g.report.top && g.panel.bottom <= g.report.top, JSON.stringify(g));
    assert.equal(Number(g.stored), Math.round(g.report.height));
    g = await dragTo(1000);
    assert.equal(Math.round(g.report.height), 112, `never below 112 px: ${JSON.stringify(g)}`);
    assert.ok(g.zoom.bottom <= g.report.top && g.panel.bottom <= g.report.top, JSON.stringify(g));
    await edge.focus();
    await page.keyboard.press("ArrowUp");
    assert.equal(Math.round(await report.evaluate((el) => el.getBoundingClientRect().height)), 128, "the arrow keys step by 16 px");
    await edge.dblclick();
    assert.ok(Math.abs(await report.evaluate((el) => el.getBoundingClientRect().height) - over.report.height) <= 1, "double-click restores the default");
    await report.getByRole("button", { name: "Close report" }).click();
    await page.waitForFunction((y) => document.getElementById("command-panel").getBoundingClientRect().bottom > y, over.report.top);
    // The Shapes view lies over the TBox canvas; its report pushes the panel up too.
    await page.evaluate(() => window.__semanticLoom.setView("shapes"));
    await page.locator("#shapes-view").getByRole("button", { name: "Check ontology" }).click();
    await page.locator("#shapes-view .report").waitFor({ timeout: 30000 });
    await page.waitForFunction(() => document.getElementById("command-panel").getBoundingClientRect().bottom
      <= document.querySelector("#shapes-view .report").getBoundingClientRect().top, null, { timeout: 2000 });
    // The panel keeps the TBox canvas's standard height here too (260 px), room permitting.
    const cap = await page.evaluate(() => parseFloat(document.getElementById("command-panel").style.maxHeight));
    const room = await page.evaluate(() => document.querySelector("#shapes-view .shapes-body").getBoundingClientRect().bottom - document.getElementById("shapes-view").getBoundingClientRect().top - 8);
    assert.ok(cap >= Math.min(260, room) - 1, `standard height in Shapes: cap ${cap}, room ${room}`);
    // Ask sits in the strip below the shapes: it covers none of them.
    const strip = await page.evaluate(() => ({ ask: document.getElementById("model-btn").getBoundingClientRect().toJSON(),
      body: document.querySelector("#shapes-view .shapes-body").getBoundingClientRect().toJSON(),
      report: document.querySelector("#shapes-view .report").getBoundingClientRect().toJSON(),
      panel: document.getElementById("command-panel").getBoundingClientRect().toJSON() }));
    assert.ok(strip.ask.top >= strip.body.bottom && strip.ask.bottom <= strip.report.top, `Ask between the shapes and the report: ${JSON.stringify(strip)}`);
    assert.ok(strip.panel.bottom <= strip.body.bottom, `the panel above the strip: ${JSON.stringify(strip)}`);
    await page.locator("#shapes-view").getByRole("button", { name: "Close report" }).click();
    await page.evaluate(() => window.__semanticLoom.setView("instances"));

    // Keyboard: a change row opens its item.
    await rows.first().focus();
    await page.keyboard.press("Enter");
    await page.waitForFunction(() => window.__semanticLoom.instances().selected === "https://example.org/building/id/Room101");

    // Escape in the panel minimizes it to the Ask button, which keeps the focus' place; Ask opens it again.
    await rows.first().focus();
    await page.keyboard.press("Escape");
    assert.ok(await panel.isHidden());
    const ask = page.locator("#model-btn");
    assert.equal(await ask.locator(".ask-label").innerText(), "Ask");
    assert.ok(await ask.locator(".ask-badge").isVisible(), "the badge shows a waiting proposal");
    assert.match(await ask.getAttribute("class"), /pending/);
    await ask.click();
    assert.ok(await panel.isVisible());
    assert.equal(await ask.locator(".ask-label").innerText(), "Close");

    // Issue #45: Ask sits at the bottom of the shown canvas, left of its zoom bar, not in the top bar.
    const askGeo = await page.evaluate(() => {
      const box = (el) => { const r = el.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }; };
      const c = document.getElementById("instance-canvas");
      return { ask: box(document.getElementById("model-btn")), zoom: box(c.querySelector(".zoombar")), canvas: box(c),
        inTopbar: Boolean(document.querySelector(".topbar #model-btn")) };
    });
    assert.ok(!askGeo.inTopbar, JSON.stringify(askGeo));
    assert.ok(askGeo.ask.right <= askGeo.zoom.left && askGeo.ask.right >= askGeo.zoom.left - 24, `left of the zoom bar: ${JSON.stringify(askGeo)}`);
    assert.ok(askGeo.ask.top >= askGeo.zoom.top - 4 && askGeo.ask.bottom <= askGeo.zoom.bottom + 4, `level with it: ${JSON.stringify(askGeo)}`);
    assert.ok(askGeo.ask.bottom <= askGeo.canvas.bottom, JSON.stringify(askGeo));

    // Minimize and reopen: the proposal is still there; the header has the model button and Minimize only.
    const headButtons = await panel.locator(".cp-head button").evaluateAll((bs) => bs.map((b) => b.getAttribute("aria-label")));
    assert.equal(headButtons.length, 2, JSON.stringify(headButtons));
    assert.match(headButtons[0], /^Model and connections/);
    assert.match(headButtons[1], /^Minimize/);
    await panel.getByRole("button", { name: /^Minimize/ }).click();
    assert.ok(await panel.isHidden());
    await ask.click();
    assert.equal(await rows.count(), 1);

    // A manual edit while it waits: rebuilt, shown as such.
    await page.evaluate(() => window.__semanticLoom.setView("canvas"));
    await page.locator("#term-lists .term", { hasText: /^ex:Room$/ }).click();
    await page.fill('[data-f="label_en"]', "会议室");
    await page.press('[data-f="label_en"]', "Tab");
    await panel.locator(".cp-phase", { hasText: "Rebuilt" }).waitFor();
    await page.evaluate(() => window.__semanticLoom.setView("instances"));
    await page.locator("#proposal-apply:not([disabled])").waitFor();

    // Applying the whole batch: one history entry for the one action.
    await page.locator("#proposal-apply").click();
    await panel.locator(".cp-phase", { hasText: "Applied" }).waitFor();
    r = await call("read", { items: [{ dataset: ds, iri: "inst:Room101" }] });
    assert.deepEqual(r.items[0].statements.filter((x) => x.p === "ex:area"), [{ p: "ex:area", o: { value: "26", datatype: "xsd:decimal" } }]);
    await page.locator("#undo-btn").click();
    // With shapes, an undo is checked first: wait for it to land.
    for (let i = 0; i < 50; i++) {
      r = await call("read", { items: [{ dataset: ds, iri: "inst:Room101" }] });
      if (r.items[0].statements.some((x) => x.p === "ex:area" && x.o.value === "20")) break;
      await page.waitForTimeout(200);
    }
    assert.deepEqual(r.items[0].statements.filter((x) => x.p === "ex:area"), [{ p: "ex:area", o: { value: "20", datatype: "xsd:decimal" } }], "one undo step restores 20");

    // Discard and start new: the panel shows no command and the applied edits stay in history.
    await page.locator("#redo-btn").click();
    await page.waitForFunction(() => /Room101/.test(document.getElementById("undo-btn").title));
    await page.locator("#command-new").click();
    assert.equal(await rows.count(), 0);
    assert.match(await panel.innerText(), /Set up a model|Say what to change/);

    // SHACL edits: a wrong sheet name says which sheets there are; a property shape on RoomShape is proposed and applied.
    const bad = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
      body: JSON.stringify({ jsonrpc: "2.0", id: ++rid, method: "tools/call", params: { name: "propose", arguments: {
        instruction: "rooms link to at most one next room", ops: [{ op: "create", sheet: "shapes", fields: { shape: "ex:RoomShape", path: "ex:next", maxCount: "1" } }] } } }) }).then((x) => x.json());
    assert.ok(bad.result.isError || /node_shapes and property_shapes/.test(JSON.stringify(bad.result)), JSON.stringify(bad));
    assert.match(JSON.stringify(bad.result), /node_shapes and property_shapes/);
    const rules = await call("rules");
    assert.equal(rules.property_shapes.length, 1);
    r = await call("propose", { instruction: "rooms link to at most one next room",
      ops: [{ op: "create", sheet: "property_shapes", fields: { shape: "ex:RoomShape", path: "ex:next", maxCount: "1" }, action: "At most one next room" }] });
    r = await call("proposal", { id: r.id, wait_seconds: 30 });
    assert.equal(r.phase, "ready", JSON.stringify(r));
    await page.locator("#proposal-apply").click();
    await panel.locator(".cp-phase", { hasText: "Applied" }).waitFor();
    const after = await call("rules");
    assert.ok(after.property_shapes.some((x) => x.fields.path === "ex:next" && String(x.fields.maxCount) === "1"), JSON.stringify(after));

    assert.deepEqual(errors, []);
    console.log("PASS command panel: revised net change, geometry, frosted, pan at zoom, keyboard, hide/reopen, opaque, rebuilt, one history entry, new command");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
