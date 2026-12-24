"use strict";
// Issue #83: the icon rail and the side panels. A level icon shows only that level, the list stays
// open after a selection, both panels close by hand, and the state survives a reload.
// Run through tests/test_e2e.py. Env: BASE_URL, OUT_DIR (optional screenshots).
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const EXAMPLE = JSON.parse(fs.readFileSync(path.join(ROOT, "data", "example.json"), "utf8"));
EXAMPLE.data_properties.find((p) => p.id === "ex:identifier").range_datatype = "ex:RoomCode";   // so that a datatype has something to highlight
const FIXTURES = path.join(ROOT, "tests", "fixtures");
const OUT = process.env.OUT_DIR;

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.setDefaultTimeout(8000);
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("dialog", (d) => d.accept());
    const shot = async (name) => { if (OUT) { fs.mkdirSync(OUT, { recursive: true }); await page.waitForTimeout(300); await page.screenshot({ path: path.join(OUT, name) }); } };
    const level = (key) => page.locator(`#rail-levels [data-level="${key}"]`);
    const heads = () => page.locator("#term-lists .list-head:visible .section-title").allTextContents();
    const terms = () => page.locator("#term-lists .term:visible .id").allTextContents();
    const canvasBox = () => page.locator("#canvas").boundingBox();
    const nodeX = (id) => page.locator(".node", { hasText: id }).first().evaluate((el) => Math.round(el.getBoundingClientRect().x));
    await page.goto(process.env.BASE_URL);
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "example.json"), EXAMPLE);
    await page.locator(".term", { hasText: "ex:Building" }).waitFor();
    await page.click("#zoom-fit");

    // 1. At first every level is listed; an icon shows only its own level, with the panel at the same width.
    assert.equal((await heads()).length, 7, "all levels at first");
    assert.equal(await level("*").getAttribute("aria-pressed"), "true");
    const wide = await canvasBox();
    assert.match(await page.locator("#legend").innerText(), /subClassOf[^]*external/, "the legend keeps its names at 1440 px");
    await level("classes").click();
    assert.deepEqual(await heads(), ["Classes · 5"]);
    assert.deepEqual(await terms(), ["ex:Building", "ex:Storey", "ex:Space", "ex:Room", "ex:Window"]);
    assert.deepEqual(await canvasBox(), wide, "switching levels does not move the canvas");
    assert.equal(await page.locator("#search").getAttribute("placeholder"), "Search classes");

    // 2. A selection highlights the term on the canvas and leaves the list open.
    await page.locator("#term-lists .term", { hasText: "ex:Window" }).click();
    assert.equal(await page.locator(".node.selected", { hasText: "ex:Window" }).count(), 1, "class highlighted");
    assert.deepEqual(await heads(), ["Classes · 5"], "the list stays open");
    await shot("side-classes.png");
    // Selecting with Enter keeps the focus on the term, although the list is rebuilt.
    await page.locator("#term-lists").getByRole("button", { name: "ex:Room", exact: true }).focus();
    await page.keyboard.press("Enter");
    assert.equal(await page.evaluate(() => document.activeElement.textContent), "ex:Room");
    assert.equal(await level("classes").getAttribute("aria-label"), "C 5 · Classes", "the name has the visible text");
    await level("object_properties").click();
    await page.locator("#term-lists .term", { hasText: "ex:hasSpace" }).click();
    assert.ok(await page.locator(".node.hub.selected, .edge-label.selected").count() > 0, "object property highlighted");
    await level("data_properties").click();
    await page.locator("#term-lists .term", { hasText: "ex:area" }).click();
    assert.ok(await page.locator(".node-row.selected").count() > 0, "data property highlighted");
    await level("datatypes").click();
    await page.locator("#term-lists .term", { hasText: "ex:RoomCode" }).click();
    assert.equal(await page.locator(".node-row.selected").count(), await page.locator(".node-row", { hasText: "identif" }).count(), "the properties with this datatype highlighted");

    // 3. The shown icon again, or the arrow, closes the list; the drawing keeps its place and the canvas gains the room.
    const x = await nodeX("ex:Room");
    await level("datatypes").click();
    assert.equal(await page.locator("#ontology-terms").isVisible(), false, "closed by its icon");
    assert.equal((await canvasBox()).width, wide.width + 248);
    assert.equal(await nodeX("ex:Room"), x, "the drawing did not move");
    await page.click("#side-toggle");
    assert.deepEqual(await heads(), ["Datatypes · 1"], "the arrow brings the same level back");
    await page.click("#side-toggle");

    // 4. The inspector follows its arrow only: neither a selection nor a new class opens it.
    await page.click("#inspector-toggle");
    assert.equal(await page.locator("#inspector").isVisible(), false);
    assert.equal((await canvasBox()).width, wide.width + 248 + 344);
    await shot("side-both-closed.png");
    await page.locator(".node", { hasText: "ex:Room" }).first().click();
    await page.click("#tool-add");
    assert.equal(await page.locator("#inspector").isVisible(), false, "a new class leaves it closed");
    await page.click("#undo-btn");

    // 5. Both states survive a reload.
    await page.keyboard.press("Control+s");
    await page.reload();
    await page.locator(".node", { hasText: "ex:Building" }).first().waitFor();
    assert.equal(await page.locator("#ontology-terms").isVisible() || await page.locator("#inspector").isVisible(), false, "still closed");
    // "Ontology settings" asks for the inspector, so it opens it.
    await page.click("#ontology-btn");
    assert.ok(await page.locator("#inspector").isVisible());

    // 6. Search: a level without a match says so and leads to the others; the icon keeps the focus while levels are redrawn.
    await level("object_properties").focus();
    await page.keyboard.press("Enter");
    assert.equal(await page.evaluate(() => document.activeElement.dataset.level), "object_properties");
    await page.locator("#search").fill("Building");
    assert.match(await page.locator(".no-match").innerText(), /No match for “Building” in object properties\./);
    await page.locator(".no-match button", { hasText: "Show 1 term in other levels" }).click();
    assert.deepEqual(await terms(), ["ex:Building"]);
    assert.equal(await page.locator(".no-match").count(), 0);
    await page.locator("#search").fill("nothing");
    assert.match(await page.locator(".no-match").innerText(), /^No match for “nothing”\.$/);
    await page.locator("#search").fill("");

    // 6b. The name beside an icon: the pointer can move onto it, a click on it does nothing, Escape hides it.
    await level("classes").click();
    await level("data_properties").hover();
    const tip = level("data_properties").locator(".level-tip");
    await tip.waitFor();
    await tip.hover();
    await tip.click();
    assert.ok(await tip.isVisible(), "still there under the pointer");
    assert.deepEqual(await heads(), ["Classes · 5"]);
    await page.keyboard.press("Escape");
    assert.equal(await tip.isVisible(), false);
    await level("datatypes").hover();
    assert.ok(await level("datatypes").locator(".level-tip").isVisible(), "the next icon shows its name again");

    // 6c. A new term is in the list, also from another level and with a search that would hide it.
    await page.locator("#search").fill("Room");
    await level("object_properties").click();
    await page.click("#tool-add");
    assert.equal(await level("classes").getAttribute("aria-pressed"), "true", "the new class's level");
    assert.equal(await page.locator("#term-lists .term.selected:visible").count(), 1);
    await page.click("#undo-btn");

    // 6d. A shape picked in the TBox opens the Shapes view with the same list.
    await level("node_shapes").click();
    await page.locator("#term-lists .term:visible").first().click();
    assert.equal(await page.locator("#crumb-view").textContent(), "Shapes");
    assert.deepEqual(await heads(), ["Node shapes · 1"]);
    await page.click("#view-canvas");
    await level("classes").click();

    // 6e. The arrows can be hit 24 px wide.
    for (const [id, dx] of [["side-toggle", 22], ["inspector-toggle", -6]]) {
      const b = await page.locator(`#${id}`).boundingBox();
      assert.equal(await page.evaluate(([x, y]) => document.elementFromPoint(x, y).id, [b.x + dx, b.y + b.height / 2]), id);
    }

    // 7. A level with a problem is marked, also while the panel is closed.
    assert.equal(await level("classes").locator(".level-dot").count(), 0);
    const broken = structuredClone(EXAMPLE);
    broken.classes[1].parent = ["ex:Missing thing"];
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "broken.json"), broken);
    await level("classes").locator(".level-dot").waitFor();

    // 8. ABox: datasets and instances are its levels; each view keeps its own.
    await page.locator("#instance-file-input").setInputFiles(path.join(FIXTURES, "shacl-rooms.ttl"));
    await page.locator(".instance-subject").first().waitFor();
    await level("instances").click();
    assert.equal(await page.locator("#dataset-list").isVisible(), false);
    await page.locator(".instance-subject", { hasText: "room-12" }).click();
    assert.equal(await page.locator(".inode.selected", { hasText: "room-12" }).count(), 1, "instance highlighted");
    assert.ok(await page.locator("#instance-subject-list").isVisible(), "the list stays open");
    await shot("side-abox.png");
    await page.locator(".instance-subject", { hasText: "room-12" }).focus();
    await page.keyboard.press("Enter");
    assert.match(await page.evaluate(() => document.activeElement.getAttribute("aria-label")), /room-12/);
    await level("datasets").click();
    assert.ok(await page.locator("#dataset-list").isVisible() && !await page.locator("#instance-search").isVisible());
    // The form of a new instance is in the inspector, so asking for one opens it: from the list and from the canvas.
    await level("instances").click();
    for (const ask of [() => page.click("#new-instance-btn"), () => page.locator("#instance-canvas").dblclick({ position: { x: 90, y: 200 } })]) {
      await page.click("#inspector-toggle");
      assert.equal(await page.locator("#instance-inspector").isVisible(), false);
      await ask();
      await page.locator("#instance-inspector").getByRole("button", { name: "Create" }).waitFor();
      assert.ok(await page.evaluate(() => document.querySelector("#instance-inspector").contains(document.activeElement)), "its first field has the focus");
      await page.locator("#instance-inspector").getByRole("button", { name: "Cancel" }).click();
    }
    await page.click("#view-canvas");
    assert.deepEqual(await heads(), ["Classes · 5"], "the TBox kept its level");

    // 9. A narrow window: the list is closed and opens over the view.
    await page.setViewportSize({ width: 800, height: 760 });
    await page.locator("#ontology-terms").waitFor({ state: "hidden" });
    const narrow = await canvasBox();
    await level("classes").click();
    assert.ok(await page.locator("#ontology-terms").isVisible());
    assert.deepEqual(await canvasBox(), narrow, "over the canvas, not beside it");
    await page.keyboard.press("Escape");   // the icon's name
    await page.keyboard.press("Escape");
    assert.equal(await page.locator("#ontology-terms").isVisible(), false, "Escape closes the list");
    await level("classes").click();
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForFunction(() => getComputedStyle(document.querySelector("#ontology-terms")).position !== "absolute");
    await page.locator("#ontology-terms").waitFor();   // the wide window keeps its own state

    // 9b. Large numbers stay inside the rail; the icon's name keeps the exact one.
    const many = structuredClone(EXAMPLE);
    many.datatypes = Array.from({ length: 12345 }, (_, i) => ({ id: `ex:D${i}` }));
    many.annotation_properties = Array.from({ length: 1234 }, (_, i) => ({ id: `ex:a${i}` }));
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "many.json"), many);
    await level("datatypes").locator(".level-count", { hasText: "12K" }).waitFor();
    assert.equal(await level("annotation_properties").locator(".level-count").innerText(), "1234");
    assert.match(await level("datatypes").getAttribute("aria-label"), /^DT 12K · Datatypes · 12345/);
    assert.ok(await page.locator("#rail .level-count, #rail .view-switch span:not([hidden])").evaluateAll((els) => {
      const rail = document.querySelector("#rail").getBoundingClientRect();
      return els.every((el) => { const r = el.getBoundingClientRect(); return r.left >= rail.left && r.right <= rail.right; });
    }), "every number and label inside the rail");
    await shot("side-many.png");

    // 10. Named graphs share one merged dataset, so the ABox has no datasets level.
    await page.locator("#file-input").setInputFiles(path.join(FIXTURES, "building-graphs.trig"));
    await page.click("#trig-confirm");
    await page.getByRole("dialog", { name: /^Import building-graphs/ }).getByRole("button", { name: "Import", exact: true }).click();
    await page.locator(".gp-chip").first().waitFor();
    await page.click("#view-instances");
    assert.equal(await level("datasets").count(), 0);
    assert.equal(await level("instances").count(), 1);
    await level("*").click();
    if (!await page.locator("#instance-subject-list").isVisible()) await level("*").click();
    assert.equal(await page.locator("#dataset-list").isVisible(), false, "All does not list the merged dataset");
    await shot("side-graphs.png");

    assert.deepEqual(errors, []);
    console.log("PASS side panels: levels, highlight, closing, inspector, reload, ABox, narrow, named graphs");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
