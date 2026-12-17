"use strict";
// #63. A portable backup must work without the source browser's IndexedDB.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");

const project = {
  metadata: { ontoIRI: "https://example.org/social", defaultPrefix: "ex", prefixes: ["ex=https://example.org/social#"] },
  classes: [{ id: "ex:Person" }],
  data_properties: [{ id: "ex:name" }],
  node_shapes: [{ id: "ex:PersonShape", targetClass: ["ex:Person"] }],
  property_shapes: [{ shape: "ex:PersonShape", path: "ex:name", minCount: "1" }],
};
const prefix = "@prefix ex: <https://example.org/social#> .";
const file = (name, text) => ({ name, mimeType: "text/turtle", buffer: Buffer.from(text) });
const state = (p) => p.evaluate(() => {
  const app = window.__semanticLoom;
  return { docs: app.docs(), project: app.project, data: app.instances() };
});
async function backup(page) {
  await page.locator("#export-menu-btn").click();
  await page.locator("#backup-btn").click();
}
async function restore(page, input) {
  const picker = page.waitForEvent("filechooser");
  await page.locator("#open-menu-btn").click();
  await page.locator("#restore-btn").click();
  await (await picker).setFiles(input);
}
const person = '.instance-subject[aria-label="https://example.org/social#Alice"]';
const edit = (page) => page.locator("#instance-inspector").getByLabel("Value of ex:name", { exact: true });

(async () => {
  const browser = await chromium.launch();
  try {
    const errors = [];
    async function fresh() {
      const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
      page.on("pageerror", (e) => errors.push(e.message));
      page.setDefaultTimeout(10000);
      await page.goto(process.env.BASE_URL);
      await page.evaluate((raw) => window.__semanticLoom.open(raw, "social.json"), project);
      return page;
    }
    const source = await fresh();
    await source.locator("#instance-file-input").setInputFiles(file("people.ttl",
      prefix + ' ex:Alice a ex:Person ; ex:name "Alice"@zh .'));
    await source.locator(person).click();
    await edit(source).fill("小明");
    await backup(source);
    await source.locator("#toast", { hasText: /apply or discard/i }).waitFor();
    await source.locator("#instance-inspector .editor-actions .btn.primary").click();
    await source.locator("#instance-drafts").waitFor({ state: "hidden" });
    await source.locator("#add-dataset-btn").click();
    await source.locator('[data-dataset="people.ttl"]').click();
    await source.locator("#rules-file-input").setInputFiles(file("external.ttl", prefix + `
      @prefix sh: <http://www.w3.org/ns/shacl#> .
      ex:External a sh:NodeShape ; sh:targetClass ex:Person ;
        sh:property [ sh:path ex:email ; sh:minCount 1 ; sh:message "External email check" ] .`));
    await source.locator("#toast", { hasText: "Bound external.ttl" }).waitFor();
    const before = await state(source);
    const download = source.waitForEvent("download");
    await backup(source);
    const zip = await download;
    assert.equal(zip.suggestedFilename(), "social.loom.zip");
    const filename = path.join(process.env.OUT_DIR, zip.suggestedFilename());
    await zip.saveAs(filename);
    assert.deepEqual((await state(source)).docs, before.docs, "backup leaves the original open and unchanged");
    await source.close();

    const dest = await fresh();
    const original = (await state(dest)).docs[0].docId;
    await restore(dest, { name: "broken.loom.zip", mimeType: "application/zip", buffer: Buffer.from("broken") });
    await dest.locator("#toast", { hasText: /could not restore/i }).waitFor();
    assert.equal((await state(dest)).docs.length, 1);
    await restore(dest, filename);
    await dest.waitForFunction(() => window.__semanticLoom.instances().datasets.length === 2);
    const after = await state(dest);
    assert.equal(after.docs.length, 2);
    assert.equal(after.docs[1].dirty, true);
    const closeWarning = dest.waitForEvent("dialog");
    const closing = dest.evaluate(() => window.__semanticLoom.close(1));
    const warning = await closeWarning;
    assert.equal(warning.type(), "confirm");
    await warning.dismiss();
    await closing;
    assert.equal((await state(dest)).docs.length, 2);
    assert.equal(after.docs[0].docId, original);
    assert.notEqual(after.docs[1].docId, before.docs[0].docId);
    for (const key of ["classes", "node_shapes", "property_shapes", "bound_rules"])
      assert.deepEqual(after.project[key], before.project[key], key);
    assert.equal(after.data.active, 0);
    assert.deepEqual(after.data.datasets.map((d) => d.triples), [2, 0]);
    assert.deepEqual(after.data.datasets.map((d) => d.name), before.data.datasets.map((d) => d.name));
    await dest.evaluate(() => window.__semanticLoom.setView("instances"));
    await dest.locator(person).click();
    assert.equal(await edit(dest).inputValue(), "小明");
    await dest.reload();
    await dest.locator(person).waitFor();
    assert.equal((await state(dest)).data.datasets.length, 2);
    await dest.locator("#instance-validate").click();
    await dest.locator("#instance-report tbody tr", { hasText: "external.ttl" }).waitFor();
    assert.deepEqual(errors, []);
  } finally { await browser.close(); }
})().catch((e) => { console.error(e); process.exit(1); });
