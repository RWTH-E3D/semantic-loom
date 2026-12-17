"use strict";
// Issue #50: SHACL the shape sheets cannot hold is imported as a bound rule file; validation
// uses it, and its results show the rule file's prefixes. Run through tests/test_e2e.py.
// Env: BASE_URL, OUT_DIR (downloads).
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const ROOT = path.resolve(__dirname, "..", "..");
const FIXTURE = path.join(ROOT, "tests", "fixtures", "unsupported-shacl.ttl");
const OUT = process.env.OUT_DIR;
fs.mkdirSync(OUT, { recursive: true });

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    const project = () => page.evaluate(() => window.__semanticLoom.project);

    // 1. The preview names the rule file the unsupported shape goes to.
    await page.setInputFiles("#file-input", FIXTURE);
    const preview = page.getByRole("dialog", { name: "Import unsupported-shacl.ttl" });
    await preview.waitFor();
    const rows = await preview.locator("tbody tr").evaluateAll((trs) => trs.map((tr) => [...tr.children].map((c) => c.innerText.trim())));
    const kept = rows.find((r) => r[0] === "Shapes · SHACL, not editable");
    assert.ok(kept, JSON.stringify(rows));
    assert.match(kept[2], /unsupported-shacl\.unsupported-shacl\.ttl/);
    assert.equal(rows.find((r) => r[0] === "Unassigned")[1], "0");
    await preview.getByRole("button", { name: "Import" }).click();
    await page.getByText("door").first().waitFor();

    // 2. The project keeps the mapped shape and binds the rule file.
    const p = await project();
    assert.deepEqual(p.property_shapes.map((r) => r.path), ["ex:name"]);
    assert.deepEqual(p.bound_rules.map((r) => r.name), ["unsupported-shacl.unsupported-shacl.ttl"]);

    // 3. The Shapes view lists it; Download saves the text with the source prefixes.
    await page.click("#view-shapes");
    const ruleRow = page.locator(".rule-row", { hasText: "unsupported-shacl.unsupported-shacl.ttl" });
    await ruleRow.waitFor();
    const download = page.waitForEvent("download");
    await ruleRow.getByRole("button", { name: "Download" }).click();
    const dl = await download;
    assert.equal(dl.suggestedFilename(), "unsupported-shacl.unsupported-shacl.ttl");
    const saved = path.join(OUT, dl.suggestedFilename());
    await dl.saveAs(saved);
    const text = fs.readFileSync(saved, "utf8");
    assert.match(text, /@prefix bot: <https:\/\/w3id\.org\/bot#>/);
    assert.match(text, /sh:inversePath bot:interfaceOf/);

    // 4. Validating the dataset runs the rule file; the path shows with its prefix.
    await page.click("#shapes-validate");
    const validate = page.locator("#validate-dialog");
    await validate.getByRole("button", { name: "Validate", exact: true }).click();
    const report = page.locator(".report");
    await report.getByText("An element needs two interfaces.").waitFor();
    const row = report.locator("tbody tr", { hasText: "An element needs two interfaces." });
    const cells = await row.locator("td").allInnerTexts();
    assert.equal(cells[2], "^bot:interfaceOf", cells.join(" | "));
    assert.match(cells[5], /^ex:ElementShape › \^bot:interfaceOf/);

    // 5. Exports put the kept SHACL wherever the shapes go (#34): in the shapes file and the
    //    combined file, not in the ontology file of a project that exports shapes separately.
    const exported = async (item) => {
      await page.keyboard.press("Escape");
      await page.click("#export-menu-btn");
      const download = page.waitForEvent("download");
      await page.click(item);
      const dl = await download;
      const file = path.join(OUT, `export-${dl.suggestedFilename()}`);
      await dl.saveAs(file);
      return fs.readFileSync(file, "utf8");
    };
    assert.match(await ruleRow.innerText(), /exported with the shapes/);
    const shapes = await exported("#shapes-ttl-btn");
    assert.match(shapes, /sh:inversePath bot:interfaceOf/);
    assert.match(shapes, /sh:message "An element needs two interfaces\."/);
    assert.match(shapes, /@prefix bot: <https:\/\/w3id\.org\/bot#>/);
    assert.equal((shapes.match(/sh:path ex:name/g) || []).length, (text.match(/sh:path ex:name/g) || []).length + 1,
      "the mapped ex:name shape once, beside the rule file's own");
    assert.doesNotMatch(await exported("#ttl-btn"), /sh:inversePath/);
    assert.match(await exported("#combined-ttl-btn"), /sh:inversePath bot:interfaceOf/);

    assert.deepEqual(errors, []);
    console.log("unsupported-shacl: ok");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
