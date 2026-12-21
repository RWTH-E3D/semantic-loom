"use strict";
// Issue #70: .trig files open through the graph picker. Every graph is listed (default graph first,
// then named graphs), all checked; the confirmed union goes through the existing Turtle workflows.
// Run through tests/test_e2e.py. Env: BASE_URL, OUT_DIR (exports).
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const FIXTURES = path.resolve(__dirname, "..", "fixtures");
const DATA = path.join(FIXTURES, "building-graphs.trig");
const MIXED = path.join(FIXTURES, "building-mixed.trig");
const OUT = process.env.OUT_DIR;
fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(10000);
    await page.goto(process.env.BASE_URL);
    const datasetsInPage = () => page.evaluate(() => window.__semanticLoom.instances().datasets);
    const picker = page.locator("#trig-picker");
    const checks = picker.locator("tbody input[type=checkbox]");
    const rowTexts = () => picker.locator("tbody tr").evaluateAll((trs) => trs.map((tr) => tr.innerText));

    // 1. The picker lists the default graph first, then the named graphs, all checked.
    await page.locator("#instance-file-input").setInputFiles(DATA);
    await picker.waitFor();
    const rows = await rowTexts();
    assert.equal(rows.length, 3);
    assert.match(rows[0], /default/i);
    const rooms = picker.locator("tbody tr").filter({ hasText: "graphs/rooms" }).getByRole("checkbox");
    assert.ok(rows.some((text) => text.includes("graphs/sensors")));
    assert.equal(await checks.count(), 3);
    for (let i = 0; i < 3; i++) assert.ok(await checks.nth(i).isChecked(), `graph ${i} starts checked`);

    // 2. Cancel opens nothing.
    await picker.getByRole("button", { name: "Cancel" }).click();
    await picker.waitFor({ state: "hidden" });
    assert.deepEqual(await datasetsInPage(), []);

    // 3. Confirming with everything checked adds the union as a .ttl dataset.
    await page.locator("#instance-file-input").setInputFiles(DATA);
    await picker.waitFor();
    await page.locator("#trig-confirm").click();
    await page.waitForFunction(() => window.__semanticLoom.instances().datasets.length === 1);
    let datasets = await datasetsInPage();
    assert.match(datasets[0].name, /^building-graphs.*\.ttl$/);
    assert.equal(datasets[0].triples, 9, "the union of the default graph and both named graphs");
    await page.getByText("room-102").first().waitFor();


    // 4. Deselecting a graph leaves it out of the union.
    await page.locator("#instance-file-input").setInputFiles(DATA);
    await picker.waitFor();
    await rooms.uncheck();
    assert.ok(await checks.nth(0).isChecked());
    assert.equal(await rooms.isChecked(), false);
    await page.locator("#trig-confirm").click();
    await page.waitForFunction(() => window.__semanticLoom.instances().datasets.length === 2);
    datasets = await datasetsInPage();
    const partial = datasets[datasets.length - 1];
    const full = datasets[0];
    assert.ok(partial.triples < full.triples, "the unchecked graph's statements are missing");
    assert.equal(full.triples - partial.triples, 2, "room-102 has a type and a label");

    // 5. The imported dataset is an ordinary one: edit an instance, then export the dataset as Turtle.

    const subject = page.locator('.instance-subject[aria-label="https://example.org/onto#room-101"]');
    await subject.click();
    const field = page.locator("#instance-inspector").getByLabel("Value of ex:label", { exact: true });
    await field.fill("Room 101 (edited)");
    await page.locator("#instance-inspector .editor-actions .btn.primary").click();

    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export", exact: true }).click();
    await page.getByRole("menuitem", { name: /^Instance data · ABox/ }).first().click();
    const dl = await download;
    assert.match(dl.suggestedFilename(), /\.ttl$/);
    const out = path.join(OUT, dl.suggestedFilename());
    await dl.saveAs(out);
    const text = fs.readFileSync(out, "utf8");
    assert.match(text, /Room 101 \(edited\)/);
    assert.doesNotMatch(text, /room-102/, "the deselected graph is not exported");

    // 6. Open project with a mixed .trig: ontology and instances go through the mixed-file preview.
    const fresh = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    fresh.on("pageerror", (e) => errors.push(e.message));
    fresh.setDefaultTimeout(10000);
    await fresh.goto(process.env.BASE_URL);
    await fresh.setInputFiles("#file-input", MIXED);
    await fresh.locator("#trig-picker").waitFor();
    const mixedRows = await fresh.locator("#trig-picker tbody tr").count();
    assert.equal(mixedRows, 4);
    await fresh.locator("#trig-confirm").click();
    const preview = fresh.getByRole("dialog", { name: /^Import building-mixed.*\.trig$/ });
    await preview.waitFor();
    const counts = await preview.locator("tbody tr").evaluateAll((trs) => trs.map((tr) => tr.innerText.trim().split(/\s+/).slice(-1)[0]));
    assert.ok(counts.length >= 3, "ontology, shapes and instance parts are listed");
    assert.match(await preview.innerText(), /Ontology · TBox/);
    assert.match(await preview.innerText(), /Instance data · ABox/);
    await preview.getByRole("button", { name: "Import" }).click();
    await fresh.getByText("room-101").first().waitFor();
    const project = await fresh.evaluate(() => window.__semanticLoom.project);
    assert.equal(project.node_shapes.length, 1);
    assert.deepEqual(project.classes.map((c) => c.id), ["ex:Room", "ex:Sensor"]);
    assert.ok((await fresh.evaluate(() => window.__semanticLoom.instances())).datasets.length >= 1);
    // #73: scope a view, restore all graphs, edit into the data graph and inspect origins.
    const bar = fresh.locator("#graph-panel");
    const store = () => fresh.evaluate(() => ({ visible: window.__semanticLoom.project.rdf.store.visible, write: window.__semanticLoom.project.rdf.store.write }));
    const before = await store();
    assert.equal(before.visible.length, 4, "all four graphs start visible");
    // One-time hint under the row: where new edits go, and how to change it.
    const hint = bar.locator(".gp-bubble");
    await hint.waitFor();
    assert.match(await hint.innerText(), /New edits go to ✎ .+\. Click another graph's name to write there\./);
    assert.equal(await hint.getByRole("button", { name: "Dismiss" }).count(), 1);
    await hint.getByRole("button", { name: "Dismiss" }).click();
    await hint.waitFor({ state: "detached" });
    assert.equal(await fresh.evaluate(() => localStorage.getItem("loom.graphWriteHintSeen")), "1", "dismissal is remembered");
    // The write target chip carries a pen and says so; no write picker or static label in the bar.
    const target = bar.locator(".gp-chip.target");
    assert.equal(await target.count(), 1);
    assert.equal(await target.locator("svg.gp-pen").count(), 1, "pen marker on the write target");
    assert.equal(await target.locator(".gp-name").getAttribute("title"), "New edits go to this graph");
    assert.match(await target.locator(".gp-name").getAttribute("aria-label"), /, write target$/);
    assert.equal(await bar.locator('[data-act="writepick"], .gp-write, .gp-static').count(), 0, "the Write to picker left the bar");
    // A click on a name writes there and leaves every graph's visibility as it is.
    const other = before.write === "g1" ? "g2" : "g1";
    const otherChip = bar.locator(`[data-id="${other}"]`);
    assert.match(await otherChip.locator(".gp-name").getAttribute("title"), /^Write new edits to /);
    await otherChip.locator(".gp-name").click();
    await fresh.waitForFunction((id) => window.__semanticLoom.project.rdf.store.write === id, other);
    assert.deepEqual((await store()).visible, before.visible, "other graphs stay visible");
    assert.equal(await bar.locator(".gp-chip.target").getAttribute("data-id"), other);
    // Writing to a hidden graph shows it; the rest stay as they were.
    const third = before.visible.find((id) => id !== other);
    await bar.locator(`[data-id="${third}"] [data-act="toggle"]`).click();
    await fresh.waitForFunction(() => window.__semanticLoom.project.rdf.store.visible.length === 3);
    await bar.locator(`[data-id="${third}"] .gp-name`).click();
    await fresh.waitForFunction((id) => { const s = window.__semanticLoom.project.rdf.store; return s.visible.length === 4 && s.write === id; }, third);
    // "Show only" is in the chip's context menu (right-click).
    await bar.locator('[data-id="g1"] .gp-name').click({ button: "right" });
    const menu = fresh.getByRole("menu");
    assert.deepEqual(await menu.getByRole("menuitem").allInnerTexts(), ["Write new edits here", "Show only this graph", "Hide", "Rename…"]);
    await fresh.keyboard.press("ArrowDown");
    await fresh.keyboard.press("Escape");
    await menu.waitFor({ state: "detached" });
    assert.ok(await fresh.evaluate(() => document.activeElement?.matches('[data-id="g1"] .gp-name')), "Escape returns focus to the chip name");
    // The keyboard opens it too.
    await fresh.keyboard.press("Shift+F10");
    await menu.waitFor();
    await fresh.keyboard.press("Escape");
    await bar.locator('[data-id="g1"] .gp-name').click({ button: "right" });
    await menu.getByRole("menuitem", { name: "Show only this graph" }).click();
    await fresh.waitForFunction(() => window.__semanticLoom.project.rdf.store.visible.length === 1);
    assert.deepEqual((await store()).visible, ["g1"]);
    assert.equal((await fresh.evaluate(() => window.__semanticLoom.instances())).datasets.length, 0);
    assert.equal(await bar.locator('[data-act="writepick"], .gp-static').count(), 0);
    await bar.locator('[data-act="all"]').click();
    await fresh.waitForFunction(() => window.__semanticLoom.project.rdf.store.visible.length === 4);
    // The searchable Write to picker is the inspector's (it opens from the ABox statements).
    const gpDialog = fresh.locator(".gp-dialog");
    await fresh.evaluate(() => window.renderGraphPanel.openWrite());
    await gpDialog.getByRole("searchbox", { name: "Search graphs" }).fill("data");
    assert.equal(await gpDialog.locator(".gp-entry").count(), 1);
    await gpDialog.locator('[data-id="g2"] [data-act="write"]').click();
    await fresh.waitForFunction(() => window.__semanticLoom.project.rdf.store.write === "g2");
    await gpDialog.waitFor({ state: "hidden" });
    assert.match(await bar.locator(".gp-chip.target").innerText(), /data/);

    // Manage graphs marks the write target in text; the pencil only renames and Escape cancels it.
    await bar.getByRole("button", { name: "Manage graphs" }).click();
    assert.equal(await gpDialog.locator(".gp-target").count(), 1);
    assert.equal(await gpDialog.locator('[data-id="g2"] .gp-target').innerText(), "Write target");
    assert.equal(await gpDialog.locator('[data-id="g2"]').getAttribute("aria-current"), "true");
    assert.equal(await gpDialog.locator('[data-id="g0"] [data-act="edit"]').count(), 0, "the default graph cannot be renamed");
    await gpDialog.getByRole("button", { name: /^Rename .*schema/ }).click();
    const renameInput = gpDialog.locator(".gp-rename input");
    assert.equal(await renameInput.inputValue(), "https://example.org/graphs/schema");
    assert.ok(await renameInput.evaluate((i) => i === document.activeElement));
    await fresh.keyboard.press("Escape");
    assert.equal(await renameInput.count(), 0);
    assert.ok(await gpDialog.evaluate((d) => d.open), "Escape leaves rename, not the dialog");
    assert.equal(await fresh.evaluate(() => window.__semanticLoom.project.rdf.store.write), "g2", "renaming does not move the write target");
    await gpDialog.getByRole("button", { name: "Done" }).click();

    // The graph picker toggles visibility in place and keeps keyboard focus on the toggled row.
    await bar.locator(".gp-count").click();
    await gpDialog.locator('[data-id="g3"] [data-act="toggle"]').click();
    await fresh.waitForFunction(() => window.__semanticLoom.project.rdf.store.visible.length === 3);
    assert.equal(await gpDialog.locator('[data-id="g3"] [data-act="toggle"]').getAttribute("aria-pressed"), "false");
    assert.ok(await gpDialog.locator('[data-id="g3"] [data-act="toggle"]').evaluate((b) => b === document.activeElement));
    await fresh.keyboard.press("Enter");
    await fresh.waitForFunction(() => window.__semanticLoom.project.rdf.store.visible.length === 4);
    await fresh.keyboard.press("Escape");
    await gpDialog.waitFor({ state: "hidden" });
    await fresh.click("#view-instances");
    await fresh.locator('.instance-subject[aria-label="https://example.org/onto#room-101"]').click();
    await fresh.locator("#instance-inspector").getByLabel("Value of rdfs:label", { exact: true }).fill("Studio");
    await fresh.locator("#instance-inspector .editor-actions .btn.primary").click();
    await bar.locator('[data-act="inspect"]').click();
    await fresh.locator(".gp-stmts li").filter({ hasText: "Studio" }).waitFor();
    await fresh.locator('.gp-dialog [data-act="close"]').click();

    // The inspector says where Apply writes, and explains a removal that the write graph cannot make.
    const insp = fresh.locator("#instance-inspector");
    assert.match(await insp.locator(".write-link").innerText(), /Writes to/);
    assert.match(await insp.locator(".write-to").innerText(), /^to ✎\s/);
    await insp.locator(".write-link").click();
    await gpDialog.getByRole("searchbox", { name: "Search graphs" }).waitFor();
    await fresh.keyboard.press("Escape");
    await gpDialog.waitFor({ state: "hidden" });
    const room = "https://example.org/onto#room-101";
    const [holder, elsewhere] = await fresh.evaluate((iri) => {
      const st = window.__semanticLoom.project.rdf.store;
      const h = st.graphs.find((g) => g.triples.some((t) => t[0] === iri)).id;
      return [h, st.graphs.find((g) => g.id !== h).id];
    }, room);
    await bar.locator(`[data-id="${elsewhere}"] .gp-name`).click();
    await fresh.waitForFunction((id) => window.__semanticLoom.project.rdf.store.write === id, elsewhere);
    await fresh.locator(`.instance-subject[aria-label="${room}"]`).click();
    const applyLabel = await insp.locator(".editor-apply").innerText();
    // A removal the write graph cannot make creates no draft: the row explains it and offers the switch.
    await insp.locator(".erow-x").first().click();
    const note = insp.locator(".erow-msg.warn:not([hidden])").first();
    await note.waitFor();
    assert.match(await note.innerText(), /^This statement is in .+\. Switch to .+ to remove it\.$/);
    assert.equal(await insp.locator(".erow.removed").count(), 0, "no removal draft");
    assert.equal(await insp.locator(".editor-apply").innerText(), applyLabel);
    const sw = note.getByRole("button", { name: /^Switch to / });
    assert.notEqual(await sw.getAttribute("aria-disabled"), "true");
    // With an unapplied edit the write graph is locked: chip name, context menu, inspector button, picker and the Switch button.
    const lockText = "Apply or discard your edits first";
    await insp.getByLabel("Value of rdfs:label", { exact: true }).fill("Locked");
    const name = bar.locator(`[data-id="${holder}"] .gp-name`);
    await fresh.waitForFunction((t) => document.querySelector('#graph-panel .gp-chip:not(.target) .gp-name')?.title === t, lockText);
    assert.equal(await name.getAttribute("aria-disabled"), "true");
    assert.equal(await name.getAttribute("title"), lockText);
    await name.click({ force: true });  // aria-disabled controls stay clickable for the user; Playwright needs force
    assert.equal(await fresh.evaluate(() => window.__semanticLoom.project.rdf.store.write), elsewhere, "the write target stays");
    await name.click({ button: "right", force: true });
    assert.equal(await fresh.locator(".gp-menu").getByRole("menuitem", { name: "Write new edits here" }).getAttribute("aria-disabled"), "true");
    await fresh.keyboard.press("Escape");
    assert.equal(await insp.locator(".write-link").getAttribute("aria-disabled"), "true");
    assert.equal(await insp.locator(".write-link").getAttribute("title"), lockText);
    await insp.locator(".write-link").click({ force: true });
    assert.equal(await gpDialog.evaluate((d) => d.open), false, "the picker stays closed");
    await fresh.evaluate(() => window.renderGraphPanel.openWrite());
    assert.equal(await gpDialog.locator('[data-act="write"]').first().getAttribute("aria-disabled"), "true");
    await gpDialog.locator('[data-act="write"]').first().click({ force: true });
    assert.ok(await gpDialog.evaluate((d) => d.open) && (await fresh.evaluate(() => window.__semanticLoom.project.rdf.store.write)) === elsewhere);
    await fresh.keyboard.press("Escape");
    await gpDialog.waitFor({ state: "hidden" });
    // Visibility stays usable, and the Switch button carries the same lock.
    assert.notEqual(await bar.locator(`[data-id="${holder}"] [data-act="toggle"]`).getAttribute("aria-disabled"), "true");
    assert.equal(await note.getByRole("button", { name: /^Switch to / }).getAttribute("aria-disabled"), "true");
    assert.equal(await note.getByRole("button", { name: /^Switch to / }).getAttribute("title"), lockText);
    await note.getByRole("button", { name: /^Switch to / }).click({ force: true });
    assert.equal(await fresh.evaluate(() => window.__semanticLoom.project.rdf.store.write), elsewhere);
    // Discard lifts the lock at once; the chip name then switches the write graph.
    await insp.getByRole("button", { name: "Discard" }).click();
    await fresh.waitForFunction(() => !document.querySelector('#graph-panel [aria-disabled="true"].gp-name'));
    await name.click();
    await fresh.waitForFunction((id) => window.__semanticLoom.project.rdf.store.write === id, holder);
    await bar.locator(`[data-id="${elsewhere}"] .gp-name`).click();
    await fresh.waitForFunction((id) => window.__semanticLoom.project.rdf.store.write === id, elsewhere);
    await fresh.locator(`.instance-subject[aria-label="${room}"]`).click();
    // The Switch button does the same, and the removal then becomes a draft that applies.
    await insp.locator(".erow-x").first().click();
    await insp.locator(".erow-msg.warn:not([hidden])").first().getByRole("button", { name: /^Switch to / }).click();
    await fresh.waitForFunction((id) => window.__semanticLoom.project.rdf.store.write === id, holder);
    await fresh.locator(`.instance-subject[aria-label="${room}"]`).click();
    await insp.locator(".erow-x").first().click();
    await insp.locator(".erow.removed").first().waitFor();
    assert.equal(await insp.locator(".erow-msg.warn:not([hidden])").count(), 0);
    await insp.locator(".editor-apply").click();
    await fresh.locator("#toast", { hasText: /^Applied 1 change/ }).waitFor();

    // TriG export should open again with the three roles in separate named graphs.
    const exported = fresh.waitForEvent("download");
    await fresh.click("#export-menu-btn");
    await fresh.click("#trig-btn");
    const trig = await exported;
    assert.match(trig.suggestedFilename(), /\.trig$/);
    const snapshot = path.join(OUT, trig.suggestedFilename());
    await trig.saveAs(snapshot);
    assert.match(fs.readFileSync(snapshot, "utf8"), /Studio/);
    await fresh.setInputFiles("#file-input", snapshot);
    const exportedRows = fresh.locator("#trig-picker tbody tr");
    await exportedRows.first().waitFor();
    assert.equal(await exportedRows.count(), 4);
    for (const role of ["schema", "rules", "data"]) {
      assert.equal(await exportedRows.filter({ hasText: "/graphs/" + role }).count(), 1);
    }
    await fresh.locator("#trig-picker").getByRole("button", { name: "Cancel" }).click();

    // A backup must carry the working copy into a browser with no access to the source file.
    const backup = fresh.waitForEvent("download");
    await fresh.click("#export-menu-btn");
    await fresh.click("#backup-btn");
    const filename = path.join(OUT, "project.loom.zip");
    await (await backup).saveAs(filename);
    const restored = await browser.newPage();
    restored.setDefaultTimeout(10000);
    restored.on("pageerror", (e) => errors.push(e.message));
    await restored.goto(process.env.BASE_URL);
    const chooser = restored.waitForEvent("filechooser");
    await restored.click("#open-menu-btn");
    await restored.click("#restore-btn");
    await (await chooser).setFiles(filename);
    await restored.waitForFunction(() => window.__semanticLoom.instances().datasets.length === 1);
    await restored.click("#view-shapes");
    await restored.click("#shapes-validate");
    await restored.locator("#validate-dialog").getByRole("button", { name: "Validate", exact: true }).click();
    await restored.locator(".report .verdict.ok").waitFor();

    // #78: a single-graph project offers "+ Graph" in the workspace bar, ahead of the reasoning control.
    const layout = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    layout.setDefaultTimeout(10000);
    layout.on("pageerror", (e) => errors.push(e.message));
    await layout.goto(process.env.BASE_URL);
    const panel = layout.locator("#graph-panel");
    await panel.getByRole("button", { name: "Add a named graph" }).waitFor();
    assert.ok(await panel.evaluate((el) => el.parentNode.matches(".workspace-bar") && el.nextElementSibling?.matches(".reasoning-entry")));
    assert.ok(await layout.evaluate(() => {
      const bar = document.querySelector(".workspace-bar"), holder = document.createElement("div");
      holder.append(document.getElementById("run-reasoning"));
      bar.append(holder);
      window.renderGraphPanel({ graphs: [{ id: "g0", name: "", triples: [] }], visible: ["g0"], write: "g0", prefixes: {} }, {});
      return document.getElementById("graph-panel").nextElementSibling === holder;
    }));
    await panel.getByRole("button", { name: "Add a named graph" }).click();
    assert.ok(await layout.locator(".gp-create input").evaluate((i) => i === document.activeElement));
    await layout.keyboard.press("Escape");

    // Fifty long graph names: chips fill the available width, the rest stay behind +N and the picker.
    await layout.evaluate(() => {
      const graphs = [{ id: "g0", name: "", triples: [] }];
      for (let i = 1; i < 50; i++) graphs.push({ id: "g" + i, name: `https://example.org/campus/buildings/${String(i).padStart(2, "0")}/heating-ventilation-air-conditioning-sensors`, triples: [] });
      let store = { graphs, visible: graphs.map((g) => g.id), write: "g37", prefixes: {} };
      const cb = { select: async (visible, write) => { store = { ...store, visible, write }; window.renderGraphPanel(store, cb); } };
      window.renderGraphPanel(store, cb);
      window.__gpStore = () => store;
    });
    const fits = () => panel.evaluate((el) => {
      const scope = el.querySelector(".gp-scope"), right = el.querySelector(".gp-tools").getBoundingClientRect().right;
      return { chips: scope.children.length, more: el.querySelector(".gp-more").textContent, overflow: scope.scrollWidth > scope.clientWidth,
        height: el.getBoundingClientRect().height, inView: right <= innerWidth + 1, target: !!scope.querySelector('[data-id="g37"]') };
    });
    let state = await fits();
    assert.ok(state.chips > 1 && state.chips < 50, JSON.stringify(state));
    assert.equal(state.more, "+" + (50 - state.chips));
    assert.ok(!state.overflow && state.inView && state.height < 60 && state.target, JSON.stringify(state));
    assert.ok(await panel.locator(".gp-text").first().isVisible());
    await layout.setViewportSize({ width: 768, height: 900 });
    await layout.waitForFunction((n) => document.querySelector("#graph-panel .gp-scope").children.length < n, state.chips);
    state = await fits();
    assert.ok(!state.overflow && state.inView && state.height < 60 && state.target, JSON.stringify(state));
    assert.equal(state.more, "+" + (50 - state.chips));
    assert.equal(await panel.locator(".gp-text").first().isVisible(), false, "Manage graphs is icon only when narrow");
    await panel.getByRole("button", { name: "Manage graphs" }).waitFor();
    await panel.getByRole("button", { name: "Inspect statements" }).waitFor();
    await panel.locator(".gp-more").click();
    const many = layout.locator(".gp-dialog");
    assert.equal(await many.locator(".gp-entry").count(), 50);
    await layout.keyboard.type("buildings/42");
    assert.equal(await many.locator(".gp-entry").count(), 1);
    await many.locator('[data-id="g42"] [data-act="isolate"]').click();
    await many.waitFor({ state: "hidden" });
    assert.deepEqual(await layout.evaluate(() => [window.__gpStore().visible, window.__gpStore().write]), [["g42"], "g42"]);
    await panel.locator('.gp-chip.target[data-id="g42"]').waitFor();

    // #78: a long file name with fifty graphs: Ask, the depth options, zoom and the view switch counts do not overlap.
    const long = path.join(OUT, "building-mixed-long-name-to-test-the-header.trig");
    const extra = [];
    for (let i = 1; i <= 46; i++) extra.push(`<https://example.org/campus/buildings/${String(i).padStart(2, "0")}/heating-ventilation-air-conditioning-sensors> {\n  ex:room-${200 + i} a ex:Room ; rdfs:label "Room ${200 + i}" ; ex:near ex:room-101 .\n}\n`);
    fs.writeFileSync(long, fs.readFileSync(MIXED, "utf8") + "\n" + extra.join("\n"));
    const wide = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    wide.setDefaultTimeout(10000);
    wide.on("pageerror", (e) => errors.push(e.message));
    await wide.goto(process.env.BASE_URL);
    await wide.setInputFiles("#file-input", long);
    await wide.locator("#trig-confirm").click();
    await wide.getByRole("dialog", { name: /^Import / }).getByRole("button", { name: "Import" }).click();
    await wide.getByText("room-101").first().waitFor();
    await wide.click("#view-instances");
    // Boxes of the shown canvas's bars, whether each control is the topmost element at its centre, and the view switch.
    const boxes = (tbox) => wide.evaluate((tbox) => {
      const box = (el) => { if (!el || !el.getClientRects().length) return null; const r = el.getBoundingClientRect(); return { l: r.left, t: r.top, r: r.right, b: r.bottom }; };
      const q = (s) => document.querySelector(s);
      const hit = (el) => { const r = el.getBoundingClientRect(), top = document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2); return !!top && el.contains(top); };
      const host = tbox ? "#canvas" : "#instance-canvas";
      const els = tbox ? { ask: q("#model-btn"), add: q("#tool-add"), layout: q("#tool-layout"), fit: q("#zoom-fit") }
        : { ask: q("#model-btn"), hops: q("#instance-hops"), validate: q("#instance-validate"), chip: q(".target-chip"), more: q("#instance-more"), fit: q("#instance-center") };
      const out = { w: innerWidth, hit: {}, box: { canvas: box(q(host)), tools: box(q(host + " > .toolbar")), zoom: box(q(host + " > .zoombar")) } };
      for (const [k, el] of Object.entries(els)) { out.box[k] = box(el); out.hit[k] = !!out.box[k] && hit(el); }
      const target = q("#instance-target");
      out.stacked = !!q(host + " > .toolbar")?.classList.contains("stacked");
      out.chipCut = target.scrollWidth > target.clientWidth;
      out.switch = ["#view-canvas", "#view-instances", "#view-shapes"].map((s) => {
        const b = q(s), c = b.querySelector(".view-count"), r = b.getBoundingClientRect(), cr = c?.getBoundingClientRect();
        return { text: b.textContent.trim(), fits: b.scrollWidth <= b.clientWidth + 1, inside: !c?.textContent || (cr.left >= r.left - 0.5 && cr.right <= r.right + 0.5) };
      });
      return out;
    }, tbox);
    const apart = (a, b) => a.r <= b.l || b.r <= a.l || a.b <= b.t || b.b <= a.t;
    const within = (a, c) => a.l >= c.l - 0.5 && a.r <= c.r + 0.5 && a.t >= c.t - 0.5 && a.b <= c.b + 0.5;
    const checkLayout = async (label, tbox = false) => {
      const s = await boxes(tbox), why = label + " " + JSON.stringify(s);
      for (const k of ["ask", "tools", "zoom"]) assert.ok(s.box[k] && within(s.box[k], s.box.canvas), `${k} in the canvas: ${why}`);
      for (const [a, b] of [["ask", "tools"], ["ask", "zoom"], ["tools", "zoom"]]) assert.ok(apart(s.box[a], s.box[b]), `${a} clear of ${b}: ${why}`);
      // Bottom row: the toolbar, Ask and the zoom bar are all 40 px high and share one bottom edge.
      for (const k of ["ask", "tools", "zoom"]) assert.ok(Math.abs(s.box[k].b - s.box[k].t - 40) < 1, `${k} is 40 px high: ${why}`);
      // Only a canvas too narrow for the toolbar beside Ask rests it one step above the row.
      assert.ok(Math.abs(s.box.ask.b - s.box.zoom.b) < 1 && (s.stacked ? s.box.tools.b <= s.box.ask.t : Math.abs(s.box.tools.b - s.box.zoom.b) < 1), `bottom row aligned: ${why}`);
      for (const [k, v] of Object.entries(s.hit)) {
        // In a narrow canvas the depth, Validate and the dataset name leave the bar for the "⋯" menu.
        if (!s.box[k] && ["hops", "validate", "chip"].includes(k)) assert.ok(s.hit.more, `${k} sits behind ⋯: ${why}`);
        else if (k !== "more" || s.box.more) assert.ok(v, `${k} can be clicked: ${why}`);
      }
      for (const b of s.switch) assert.ok(b.fits && b.inside, `view switch fits: ${why}`);
      return s;
    };
    let s = await checkLayout("1440");
    assert.ok(s.chipCut, "the long dataset name is cut short");
    assert.match(await wide.locator("#instance-target").getAttribute("title"), /building-mixed-long-name-to-test-the-header/);
    assert.ok(Math.abs(s.box.chip.t - s.box.hops.t) < 1 && Math.abs(s.box.ask.t + s.box.ask.b - s.box.zoom.t - s.box.zoom.b) < 2,
      "with room, the bar stays on one row and Ask level with the zoom bar: " + JSON.stringify(s));
    assert.deepEqual(s.switch.map((b) => b.text), ["TBox", "ABox 1", "Shapes 2"]);
    // Depth and Ask still work where they are.
    await wide.selectOption("#instance-hops", "2");
    assert.equal(await wide.locator("#instance-hops").inputValue(), "2");
    await wide.click("#model-btn");
    assert.equal(await wide.locator("#model-btn").getAttribute("aria-expanded"), "true");
    await wide.click("#model-btn");
    assert.equal(await wide.locator("#model-btn").getAttribute("aria-expanded"), "false");
    // Large counts stay inside their buttons, with every label.
    await wide.evaluate(() => { document.getElementById("instances-count").textContent = "1234"; document.getElementById("shapes-count").textContent = "9876"; dispatchEvent(new Event("resize")); });
    s = await checkLayout("1440 large counts");
    assert.deepEqual(s.switch.map((b) => b.text), ["TBox", "ABox 1234", "Shapes 9876"]);
    for (const w of [1100, 900, 768]) {
      await wide.setViewportSize({ width: w, height: 900 });
      await wide.waitForTimeout(150);
      s = await checkLayout(String(w));
      if (s.box.more) {
        await wide.click("#instance-more");
        const more = wide.getByRole("menu", { name: "More actions" });
        assert.ok((await more.getByRole("menuitem").allInnerTexts()).includes("Validate"), `Validate in the ⋯ menu at ${w}px`);
        if (!s.box.hops) assert.ok((await more.getByRole("menuitem").allInnerTexts()).some((t) => /hop/.test(t)), `depth in the ⋯ menu at ${w}px`);
        await wide.keyboard.press("Escape");
        await more.waitFor({ state: "detached" });
      } else assert.ok(w >= 1100 && s.box.hops && s.box.validate, `${w}px: nothing moved yet`);
    }
    await wide.setViewportSize({ width: 1440, height: 900 });
    await wide.waitForTimeout(150);
    await wide.selectOption("#instance-hops", "1");
    assert.equal(await wide.locator("#instance-hops").inputValue(), "1");
    // With a validation report open, the bars sit above it and stay clear of each other.
    for (const w of [1440, 768]) {
      await wide.setViewportSize({ width: w, height: 900 });
      if (!await wide.locator("#instance-report .report").count()) await wide.click("#instance-validate");
      const report = await wide.locator("#instance-report .report").boundingBox();
      await wide.waitForTimeout(150);
      s = await checkLayout(w + " report");
      for (const k of ["ask", "tools", "zoom"]) assert.ok(s.box[k].b <= report.y + 0.5, `${k} above the report: ${JSON.stringify(s)}`);
    }
    // The TBox canvas bars too.
    await wide.click("#view-canvas");
    for (const w of [1440, 768]) {
      await wide.setViewportSize({ width: w, height: 900 });
      await wide.waitForTimeout(150);
      await checkLayout("TBox " + w, true);
    }
    assert.deepEqual(errors, []);
    console.log("trig: ok");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
