"use strict";
// Issue #51: property paths in the Shapes view: edit, live checks, rename, validate. Run through tests/test_e2e.py.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const os = require("os");
const path = require("path");

const DATA = `@prefix ex: <https://example.org/onto#> .
@prefix bot: <https://w3id.org/bot#> .
ex:door a ex:Element .
ex:wall a ex:Element .
ex:i1 bot:interfaceOf ex:door .
ex:i2 bot:interfaceOf ex:wall . ex:i3 bot:interfaceOf ex:wall .
`;
const PROJECT = {
  format: "semantic-loom/1",
  metadata: { ontoIRI: "https://example.org/onto", defaultPrefix: "ex",
    prefixes: ["ex=https://example.org/onto#", "bot=https://w3id.org/bot#"] },
  classes: [{ id: "ex:Element" }, { id: "ex:Interface" }],
  object_properties: [{ id: "bot:interfaceOf" }, { id: "ex:partOf" }],
  node_shapes: [{ id: "ex:ElementShape", targetClass: ["ex:Element"] }],
  property_shapes: [{ shape: "ex:ElementShape", path: "^bot:interfaceOf", minCount: "2",
    message_en: "An element needs two interfaces." }],
};

(async () => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), "shacl-paths-e2e-"));
  const dataFile = path.join(out, "elements.ttl");
  fs.writeFileSync(dataFile, DATA);
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    await page.evaluate(() => { try { localStorage.clear(); } catch { /* ignore */ } });
    await page.reload();
    const project = () => page.evaluate(() => window.__semanticLoom.project);
    const lintErrors = async () => (await page.evaluate(() => window.__semanticLoom.lint())).filter((m) => m.sev === "error").map((m) => m.msg);
    await page.evaluate((p) => window.__semanticLoom.load(p), PROJECT);
    assert.deepEqual(await lintErrors(), []);

    // The card shows the path as written; its inspector edits it, with live checks naming the term.
    await page.click("#view-shapes");
    const row = page.locator(".shape-card .shape-table tbody tr").first();
    assert.match(await row.innerText(), /\^bot:interfaceOf/);
    await row.click();
    const pathField = page.locator('[data-f="path"]');
    assert.equal(await pathField.inputValue(), "^bot:interfaceOf");
    const setPath = async (v) => { await pathField.fill(v); await pathField.press("Enter"); };
    await setPath("^ex:Element");
    assert.ok((await lintErrors()).some((m) => /path ex:Element is a class, not a property/.test(m)), await lintErrors());
    await setPath("bot:interfaceOf /");
    assert.ok((await lintErrors()).some((m) => /path: the path ends where a property is expected/.test(m)), await lintErrors());
    await setPath("ex:partOf / (bot:interfaceOf | ex:partOf)*");
    assert.deepEqual(await lintErrors(), []);
    await setPath("^bot:interfaceOf");

    // Validation names the path and the shape the way the path column writes them.
    await page.getByRole("button", { name: "Validate data…" }).click();
    await page.setInputFiles("#validate-file", dataFile);
    await page.locator("#validate-dialog").getByRole("button", { name: "Validate", exact: true }).click();
    await page.locator(".report").waitFor();
    const report = await page.evaluate(() => window.__semanticLoom.report());
    assert.deepEqual(report.results.map((r) => [r.focusNode, r.path, r.constraint]), [["ex:door", "^bot:interfaceOf", "MinCount"]]);
    const cells = await page.locator(".report tbody tr").first().locator("td").allInnerTexts();
    assert.ok(cells.includes("^bot:interfaceOf"), cells.join(" | "));
    assert.ok(cells.some((c) => c.startsWith("ex:ElementShape › ^bot:interfaceOf")), cells.join(" | "));

    // Renaming a property renames it inside paths too.
    await setPath("ex:partOf / ^bot:interfaceOf");
    await page.click("#view-canvas");
    await page.locator("#term-lists .term", { hasText: /^bot:interfaceOf$/ }).click();
    await page.fill('[data-f="id"]', "bot:isInterfaceOf");
    await page.press('[data-f="id"]', "Enter");
    assert.equal((await project()).property_shapes[0].path, "ex:partOf / ^bot:isInterfaceOf");
    assert.deepEqual(await lintErrors(), []);

    assert.deepEqual(errors, []);
    console.log("shacl-paths: ok");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
