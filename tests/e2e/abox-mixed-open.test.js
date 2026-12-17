"use strict";
// Issue #56: a file opened as instance data that also holds an ontology and shapes asks what to
// open: only its instances (with its shapes as a rule file) or a new project. Run through tests/test_e2e.py.
// Env: BASE_URL.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const FIXTURE = path.join(ROOT, "tests", "fixtures", "unsupported-shacl.ttl");

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    const canvas = (what) => page.evaluate((w) => {
      const c = window.__semanticLoom;
      return w === "project" ? c.project : w === "docs" ? c.docs() : c.instances();
    }, what);

    // 1. Opening the mixed file as instance data shows its parts and the choice.
    await page.locator("#instance-file-input").setInputFiles(FIXTURE);
    const dialog = page.getByRole("dialog", { name: "Open unsupported-shacl.ttl" });
    await dialog.waitFor();
    const rows = await dialog.locator("tbody tr").evaluateAll((trs) => trs.map((tr) => [...tr.children].map((c) => c.innerText.trim())));
    assert.deepEqual(rows, [["Ontology · TBox", "5"], ["Shapes · SHACL", "13"], ["Instance data · ABox", "4"]]);
    assert.ok(await dialog.getByRole("radio", { name: /Add the instance data/ }).isChecked());
    const shapes = dialog.getByRole("checkbox", { name: /Bind the file's shapes/ });
    assert.ok(await shapes.isChecked());
    await dialog.getByRole("radio", { name: /Open as a new project/ }).check();
    assert.ok(await shapes.isDisabled(), "the shapes option belongs to adding the instances");
    await dialog.getByRole("radio", { name: /Add the instance data/ }).check();

    // 2. Adding the instances: a dataset with the instance statements only, the shapes as a rule file.
    await dialog.getByRole("button", { name: "Open", exact: true }).click();
    await page.getByText("door").first().waitFor();
    const abox = await canvas("instances");
    assert.deepEqual(abox.datasets.map((d) => [d.name, d.triples]), [["unsupported-shacl.instances.ttl", 4]]);
    const p = await canvas("project");
    assert.equal(p.classes.length, 0, "the ontology is not merged into this project");
    assert.deepEqual(p.bound_rules.map((r) => r.name), ["unsupported-shacl.shapes.ttl"]);

    // 3. Validate runs the bound shapes, the inverse path included.
    await page.click("#view-shapes");
    await page.click("#shapes-validate");
    await page.locator("#validate-dialog").getByRole("button", { name: "Validate", exact: true }).click();
    const report = page.locator(".report");
    await report.getByText("An element needs two interfaces.").waitFor();

    // 4. The other choice opens a new project, as Open project does.
    await page.locator("#instance-file-input").setInputFiles(FIXTURE);
    await dialog.waitFor();
    await dialog.getByRole("radio", { name: /Open as a new project/ }).check();
    await dialog.getByRole("button", { name: "Open", exact: true }).click();
    const preview = page.getByRole("dialog", { name: "Import unsupported-shacl.ttl" });
    await preview.waitFor();
    await preview.getByRole("button", { name: "Import" }).click();
    await page.waitForFunction(() => window.__semanticLoom.docs().length === 2);
    const imported = await canvas("project");
    assert.deepEqual(imported.classes.map((c) => c.id), ["ex:Element", "ex:Interface"]);
    assert.deepEqual(imported.bound_rules.map((r) => r.name), ["unsupported-shacl.unsupported-shacl.ttl"]);

    // 5. A plain instance file opens at once, as before.
    await page.locator("#instance-file-input").setInputFiles({
      name: "plain.ttl", mimeType: "text/turtle",
      buffer: Buffer.from("@prefix ex: <https://example.org/onto#> .\nex:x ex:name \"X\" .\n"),
    });
    await page.waitForFunction(() => window.__semanticLoom.instances().datasets.some((d) => d.name === "plain.ttl"));
    assert.equal(await page.locator("#schema-choice").count(), 0);

    assert.deepEqual(errors, []);
    console.log("abox-mixed-open: ok");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
