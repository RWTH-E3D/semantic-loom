"use strict";
// Issue #42: instance data has its own namespace by default. A new dataset declares
// inst: = {ontoIRI}/id/, editable until an instance uses it; opened files keep their
// IRIs, and instances in the ontology's namespace get an info entry in Problems.
// Env: BASE_URL, OUT_DIR.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const OUT = process.env.OUT_DIR;
fs.mkdirSync(OUT, { recursive: true });
const SHARED = path.join(OUT, "shared.ttl");
fs.writeFileSync(SHARED, `@prefix ex: <https://example.org/building#> .
ex:Room101 a ex:Room .
ex:Room102 a ex:Room .
`);
const OWN = path.join(OUT, "own.ttl");
fs.writeFileSync(OWN, `@prefix ex: <https://example.org/building#> .
@prefix b1: <https://data.example.org/b1/> .
b1:Room101 a ex:Room .
`);
const PROJECT = {
  metadata: { ontoIRI: "https://example.org/building", defaultPrefix: "ex", prefixes: ["ex=https://example.org/building#"] },
  classes: [{ id: "ex:Room", label_en: "Room" }],
};

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "building.json"), PROJECT);
    await page.evaluate(() => window.__semanticLoom.setView("instances"));

    const problems = async () => {
      await page.locator("#problems-btn").click();
      const text = await page.locator("#problems-panel").innerText();
      await page.locator("#problems-btn").click();
      return text;
    };
    const openData = async (file) => {
      const chooser = page.waitForEvent("filechooser");
      await page.getByRole("button", { name: "Open", exact: true }).click();
      await page.getByRole("menuitem", { name: /^Open instance data/ }).click();
      await (await chooser).setFiles(file);
      await page.locator(".dataset", { hasText: path.basename(file) }).waitFor();
    };

    // 1. A new dataset: inst: = {ontoIRI}/id/, changed before the first instance.
    await page.getByRole("button", { name: "New dataset" }).click();
    await page.locator("#new-instance-btn").click();
    assert.equal(await page.locator("#new-instance-iri").inputValue(), "inst:");
    const ns = page.locator("#new-instance-ns");
    assert.equal(await ns.inputValue(), "https://example.org/building/id/");
    await ns.fill("not a namespace");
    await ns.press("Tab");
    assert.match(await page.locator(".new-instance .erow-msg").innerText(), /ending in \/ or #/);
    assert.equal(await ns.inputValue(), "https://example.org/building/id/", "an invalid namespace is not kept");
    await ns.fill("https://data.example.org/b2/");
    await ns.press("Tab");
    await page.locator("#new-instance-iri").fill("inst:Room1");
    await page.locator("#new-instance-class").fill("ex:Room");
    await page.locator("#new-instance-class").press("Enter");
    await page.locator('.instance-subject[aria-label="https://data.example.org/b2/Room1"]').waitFor();
    await page.locator("#new-instance-btn").click();
    assert.equal(await page.locator("#new-instance-ns").getAttribute("readonly"), "", "in use: the namespace stays");
    await page.keyboard.press("Escape");
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export", exact: true }).click();
    await page.getByRole("menuitem", { name: /^Instance data · ABox/ }).click();
    const file = path.join(OUT, "new.ttl");
    await (await download).saveAs(file);
    const ttl = fs.readFileSync(file, "utf8");
    assert.match(ttl, /@prefix inst: <https:\/\/data\.example\.org\/b2\/> \./);
    assert.match(ttl, /inst:Room1 a ex:Room/);
    assert.doesNotMatch(await problems(), /share the ontology's namespace|shares the ontology's namespace/);

    // 2. A file with its own instance namespace: nothing to say.
    await openData(OWN);
    assert.doesNotMatch(await problems(), /namespace ex:/);

    // 3. A file whose instances sit in the ontology's namespace: kept, with one info entry.
    await openData(SHARED);
    await page.locator('.instance-subject[aria-label="https://example.org/building#Room101"]').waitFor();
    assert.match(await problems(), /shared\.ttl: 2 instances share the ontology's namespace ex: \(https:\/\/example\.org\/building#\)\. Instance data usually has its own namespace\./);

    assert.deepEqual(errors, []);
    console.log("PASS instance namespace: new dataset inst:, editable until used, files kept, shared namespace noted");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
