"use strict";
// RDF drops preview the file and let the user choose its destination.
// Run through tests/test_e2e.py. Env: BASE_URL.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const ABOX = path.join(ROOT, "tests", "fixtures", "abox-roundtrip.ttl");
const TBOX = path.join(ROOT, "tests", "fixtures", "tbox.ttl");
const MIXED_TRIG = path.join(ROOT, "tests", "fixtures", "building-mixed.trig");
const MIXED_TTL = path.join(ROOT, "tests", "fixtures", "mixed-building.ttl");
const EX = "https://example.org/building#";
const GRAPHS = "https://example.org/graphs/";

/** Drop a file on the page as the browser does: a drop event with its DataTransfer. */
async function drop(page, file) {
  await page.evaluate(([name, text, type]) => {
    const dt = new DataTransfer();
    dt.items.add(new File([text], name, { type }));
    document.body.dispatchEvent(new DragEvent("drop", { dataTransfer: dt, bubbles: true, cancelable: true }));
  }, [path.basename(file), fs.readFileSync(file, "utf8"), file.endsWith(".trig") ? "application/trig" : "text/turtle"]);
}

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.setDefaultTimeout(5000);
    await page.goto(process.env.BASE_URL);

    // The starter tab has no real ontology. Merging must not invent a header or metadata.
    await drop(page, MIXED_TRIG);
    await page.click("#trig-confirm");
    await page.check('#drop-import input[value="add"]');
    await page.click("#drop-import button[type=submit]");
    await page.waitForFunction(() => window.__semanticLoom.project.rdf?.store);
    assert.deepEqual(await page.evaluate(() => window.__semanticLoom.project.rdf.store.graphs.map(g => g.triples.length)), [12]);
    await page.click("#undo-btn");
    assert.equal(await page.evaluate(() => Boolean(window.__semanticLoom.project.rdf)), false);

    // 1. ABox view: the headerless instance file binds as a dataset.
    await page.getByRole("button", { name: "ABox", exact: true }).click();
    await drop(page, ABOX);
    await page.waitForSelector("#drop-import");
    assert.equal(await page.locator("#drop-import input:checked").inputValue(), "instances");
    await page.click("#drop-import button[type=submit]");
    await page.locator(`.instance-subject[aria-label="${EX}room-101"]`).waitFor();
    await page.locator('[data-dataset="abox-roundtrip.ttl"]').waitFor();
    assert.equal(await page.locator(".import-dialog, dialog[open]").count(), 0, "no ontology import error");

    // 2. TBox view: an ontology file still opens as a project in a new tab.
    const before = (await page.evaluate(() => window.__semanticLoom.docs())).length;
    await page.getByRole("button", { name: "TBox", exact: true }).click();
    await drop(page, TBOX);
    await page.waitForSelector("#drop-import");
    assert.equal(await page.locator("#drop-import input:checked").inputValue(), "project");
    await page.click("#drop-import button[type=submit]");
    await page.waitForFunction((n) => window.__semanticLoom.docs().length > n, before);
    const docs = await page.evaluate(() => window.__semanticLoom.docs());
    assert.equal(docs.find((d) => d.active).ontoIRI, "https://example.org/onto/bldg/", JSON.stringify(docs));

    const preview = page.locator("#drop-import");
    const picker = page.locator("#trig-picker");
    const confirm = () => preview.getByRole("button", { name: "Import", exact: true }).click();
    const snapshot = () => page.evaluate(() => ({
      docs: window.__semanticLoom.docs(),
      project: window.__semanticLoom.project,
      instances: window.__semanticLoom.instances(),
    }));

    async function mixedPreview(view, defaultChoice) {
      await page.click(view);
      await drop(page, MIXED_TRIG);
      await picker.getByRole("button", { name: "Open selected graphs" }).click();
      await preview.waitFor();
      assert.deepEqual(await preview.locator("tbody tr").allInnerTexts(), [
        "Ontology · TBox\t3", "Shapes · SHACL\t5", "Instance data · ABox\t4",
      ]);
      assert.equal(await preview.locator("input:checked").inputValue(), defaultChoice);
      assert.equal(await preview.getByRole("radio").count(), 3);
    }

    // Both stages can be canceled without touching the current project or datasets.
    await drop(page, MIXED_TRIG);
    const beforePicker = await snapshot();
    await picker.getByRole("button", { name: "Cancel" }).click();
    await picker.waitFor({ state: "hidden" });
    assert.equal(await preview.count(), 0);
    assert.deepEqual(await snapshot(), beforePicker);
    await mixedPreview("#view-shapes", "project");
    const beforePreview = await snapshot();
    await preview.getByRole("button", { name: "Cancel" }).click();
    await preview.waitFor({ state: "hidden" });
    assert.deepEqual(await snapshot(), beforePreview);

    // In a project without an RDF store, instance-only import binds just the ABox.
    await mixedPreview("#view-instances", "instances");
    const beforeInstances = await snapshot();
    await confirm();
    await page.waitForFunction(() => window.__semanticLoom.instances().datasets.length === 1);
    await page.locator('.instance-subject[aria-label="https://example.org/onto#room-101"]').waitFor();
    const afterInstances = await snapshot();
    assert.equal(afterInstances.docs.length, beforeInstances.docs.length);
    assert.deepEqual(afterInstances.project.classes, beforeInstances.project.classes);
    assert.deepEqual(afterInstances.project.node_shapes, beforeInstances.project.node_shapes);
    assert.equal(afterInstances.instances.datasets[0].triples, 4);

    // The ABox view also offers opening a complete project with the original named graphs.
    await mixedPreview("#view-instances", "instances");
    await preview.getByRole("radio", { name: "Open as new project" }).check();
    await confirm();
    await page.waitForFunction((n) => window.__semanticLoom.docs().length === n + 1, docs.length);
    const opened = await snapshot();
    assert.deepEqual(opened.project.classes.map((c) => c.id).sort(), ["ex:Room", "ex:Sensor"]);
    assert.equal(opened.project.node_shapes.length, 1);
    assert.equal(opened.instances.datasets[0].triples, 4);
    const store = opened.project.rdf.store;
    const namedGraphs = store.graphs.filter((g) => g.name);
    assert.deepEqual(namedGraphs.map((g) => [g.name, g.triples.length]).sort(), [
      [`${GRAPHS}data`, 4], [`${GRAPHS}rules`, 5], [`${GRAPHS}schema`, 3],
    ]);

    // Merge into the explicitly selected graph and undo the whole import.
    await mixedPreview("#view-canvas", "project");
    await preview.getByRole("radio", { name: "Add to current project" }).check();
    const target = namedGraphs.find((g) => g.name === `${GRAPHS}data`);
    await preview.getByRole("combobox", { name: "Target graph" }).selectOption(target.id);
    await confirm();
    await page.waitForFunction((id) =>
      window.__semanticLoom.project.rdf.store.graphs.find((g) => g.id === id).triples.length === 12, target.id);
    const merged = await snapshot();
    assert.equal(merged.docs.length, opened.docs.length);
    assert.deepEqual(merged.project.rdf.store.graphs.filter((g) => g.id !== target.id),
      store.graphs.filter((g) => g.id !== target.id));
    await page.getByRole("button", { name: "Undo", exact: true }).click();
    assert.deepEqual((await snapshot()).project.rdf.store, store);

    // Instance-only import into a new target must not copy TBox or SHACL triples.
    await mixedPreview("#view-instances", "instances");
    await page.selectOption("#drop-target", "");
    await page.fill("#drop-iri", "urn:imported-rooms");
    await confirm();
    await page.waitForFunction(() => window.__semanticLoom.project.rdf.store.graphs.length === 5);
    const extended = (await snapshot()).project.rdf.store;
    assert.deepEqual(extended.graphs.slice(0, 4), store.graphs);
    assert.equal(extended.graphs.at(-1).name, "urn:imported-rooms");
    assert.equal(extended.write, extended.graphs.at(-1).id);
    assert.deepEqual(extended.graphs.at(-1).triples.sort(), target.triples.slice().sort());
    await page.click("#undo-btn");
    assert.deepEqual((await snapshot()).project.rdf.store, store);
    await page.click("#view-canvas");
    // Ordinary mixed Turtle uses the same explicit import choices.
    await drop(page, MIXED_TTL);
    await preview.waitFor();
    assert.equal(await preview.locator("input:checked").inputValue(), "project");
    await confirm();
    await page.waitForFunction(() => window.__semanticLoom.docs().some((d) => d.active && d.fileName === "mixed-building.json"));
    const turtle = await snapshot();
    assert.equal(turtle.project.node_shapes.length, 1);
    assert.equal(turtle.instances.datasets[0].triples, 16);

    assert.deepEqual(errors, []);
    console.log("PASS drop: Turtle and TriG previews support cancel, project import, instance-only import, and merge with undo");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
