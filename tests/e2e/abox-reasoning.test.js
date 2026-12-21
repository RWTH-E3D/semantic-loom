"use strict";
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");

const EX = "https://example.org/family#";
const prefix = `@prefix ex: <${EX}> .\n`;
const far = "https://example.org/" + "d".repeat(700) + "#";
const targets = Array.from({ length: 10 }, (_, i) => `far:item${i}`);
const limit = Number(process.env.UPLOAD_LIMIT);
const source = (prefix + `@prefix far: <${far}> .\n` +
  `ex:alice a ex:Guardian ; ex:links ${targets.join(",")} .\n[] a ex:Guardian .\n#`).padEnd(limit, '"');

function reasonParts(page) {
  return page.evaluate(async () => {
    const { headers, body } = window.reasonRequest;
    const end = Number(headers["X-Ontology-Project-Bytes"]);
    return {
      project: JSON.parse(await body.slice(0, end).text()),
      turtle: await body.slice(end).text(),
      mode: headers["X-Ontology-Blank-Nodes"],
      size: body.size,
    };
  });
}

/** Start a run from the shared entry: data with the active dataset, or the TBox alone. */
async function reason(page, mode = "data") {
  await page.locator("#run-reasoning").click();
  const dialog = page.getByRole("dialog", { name: "Run reasoning" });
  await dialog.getByLabel("OWL 2 RL").selectOption(mode);
  await dialog.getByRole("button", { name: /^Run/ }).click();
  await dialog.waitFor({ state: "detached" });
}

function hold(page) {
  return page.evaluate(() => {
    window.reasonGate = new Promise((resolve) => { window.releaseReasoning = resolve; });
  });
}

async function bind(page, name, text) {
  await page.locator("#instance-file-input").setInputFiles({
    name, mimeType: "text/turtle", buffer: Buffer.from(text),
  });
  await page.locator(`[data-dataset="${name}"][aria-current="true"]`).waitFor();
}

const BUILDING = "https://example.org/building#";
const building = (title, extra = []) => ({
  metadata: { ontoIRI: BUILDING, defaultPrefix: "ex", prefixes: [`ex=${BUILDING}`], title },
  classes: [{ id: "ex:Site" }, { id: "ex:Building", parent: "ex:Site" }, { id: "ex:Library", parent: "ex:Building" }, ...extra],
});

/** Two or more open projects: each run belongs to the tab active at launch (#72). */
async function projectTabs(page) {
  page.on("dialog", (d) => d.accept());
  const run = page.locator("#run-reasoning");
  const status = page.locator("#reasoning-status");
  const tab = (name) => page.locator(".tab").filter({ has: page.getByText(name, { exact: true }) });
  const familyName = await page.locator(".tab.active .tab-name").textContent();
  const familyStatus = await status.textContent();
  const longName = "Campus district energy and maintenance ontology for every building";

  await page.evaluate((p) => window.__semanticLoom.open(p, "Building.json"), building("Building"));
  await page.locator("#view-canvas").click();
  assert.equal(await run.getAttribute("aria-label"), "Run reasoning for Building");
  assert.equal(await status.textContent(), "", "a new project shows no other project's results");

  // TBox only, by keyboard, while the reply is held.
  await hold(page);
  await run.focus();
  await page.keyboard.press("Enter");
  const scope = page.getByRole("dialog", { name: "Run reasoning" });
  assert.deepEqual(await scope.getByLabel("OWL 2 RL").locator("option").allTextContents(), ["TBox only"]);
  await scope.getByRole("button", { name: "Run" }).focus();
  await page.keyboard.press("Enter");
  await scope.waitFor({ state: "detached" });
  assert.equal(await page.evaluate(() => document.activeElement.id), "run-reasoning");
  await tab("Building").locator(".tab-reasoning.pending").waitFor();

  // Switching tabs during the run: the other project keeps its own state.
  await tab(familyName).click();
  assert.equal(await run.getAttribute("aria-label"), `Reasoning results for ${familyName}`);
  assert.equal(await status.textContent(), familyStatus);
  await page.evaluate(() => window.releaseReasoning());
  await tab("Building").locator(".tab-reasoning.done").waitFor();
  assert.equal(await status.textContent(), familyStatus, "a reply for another tab leaves this one alone");
  assert.equal(await run.getAttribute("data-state"), "done");

  await tab("Building").click();
  await status.getByText("1 inferred subclass relation", { exact: true }).waitFor();
  assert.equal(await run.getAttribute("aria-label"), "Reasoning results for Building");
  for (const view of ["#view-instances", "#view-shapes", "#view-canvas"]) {
    await page.locator(view).click();
    assert.ok(await run.isVisible(), `${view} shows the entry`);
    assert.equal(await status.textContent(), "1 inferred subclass relation");
  }
  await run.click();
  await scope.getByText("ex:Library ⊑ ex:Site", { exact: true }).waitFor();
  assert.deepEqual(await scope.getByLabel("OWL 2 RL").locator("option").allTextContents(), ["TBox only"]);
  await page.keyboard.press("Escape");

  // TBox-only runs report classes that cannot have instances.
  await page.evaluate(([p, name]) => window.__semanticLoom.open(p, name), [building(longName, [
    { id: "ex:Meter", disjointWith: ["ex:Site"] }, { id: "ex:SmartLibrary", parent: "ex:Library;ex:Meter" }]), `${longName}.json`]);
  await reason(page, "tbox");
  await status.getByText(/1 unsatisfiable class/).waitFor();
  assert.equal(await run.getAttribute("data-state"), "conflict");
  await run.click();
  await scope.getByText("ex:SmartLibrary ⊑ ex:Meter ⊓ ex:Site, disjoint").waitFor();
  await page.keyboard.press("Escape");

  // Closing a tab during its run discards the late reply.
  await tab("Building").click();
  await hold(page);
  await reason(page, "tbox");
  await tab("Building").locator(".tab-reasoning.pending").waitFor();
  await tab("Building").getByRole("button", { name: "Close Building" }).click();
  await tab("Building").waitFor({ state: "detached" });
  await page.evaluate(() => window.releaseReasoning());
  await page.waitForTimeout(100);
  assert.equal(await page.locator(".tab-reasoning.pending").count(), 0);
  assert.equal(await run.getAttribute("aria-label"), `Reasoning found conflicts for ${longName}`);

  // Narrow: an icon with its accessible name, clear of every tab's close target.
  for (const width of [1440, 600]) {
    await page.setViewportSize({ width, height: 800 });
    const box = await run.boundingBox();
    assert.ok(box && box.x + box.width <= width, `${width}: the entry is on screen`);
    assert.equal(await page.locator("#reasoning-label").isVisible(), width > 720);
    const strip = await page.locator("#tabs").boundingBox();
    assert.ok(strip.x + strip.width <= box.x - 4, `${width}: tab close targets stay clear of the entry`);
    assert.ok(box.height >= 24 && box.width >= 24, `${width}: the entry is a usable target`);
  }
  assert.equal(await run.getAttribute("aria-label"), `Reasoning found conflicts for ${longName}`);
  await page.setViewportSize({ width: 1440, height: 900 });
}

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await page.addInitScript(() => {
      const fetch = window.fetch;
      window.fetch = async (url, options) => {
        if (url !== "api/reason") return fetch(url, options);
        window.reasonRequest = options;
        const gate = window.reasonGate;
        window.reasonGate = null;
        const response = await fetch(url, options);
        if (gate) await gate;
        return response;
      };
    });
    await page.goto(process.env.BASE_URL);
    await page.evaluate((iri) => window.__semanticLoom.load({
      metadata: { ontoIRI: iri, defaultPrefix: "ex", prefixes: [`ex=${iri}`], title: "Família 家族" },
      classes: [{ id: "ex:Parent", equivalentTo: ["ex:Guardian"] }, { id: "ex:Guardian" }, { id: "ex:Person" }],
    }), EX);
    await bind(page, "family.ttl", source);
    const run = page.locator("#run-reasoning");
    const status = page.locator("#reasoning-status");
    const inferred = page.locator("#inferred-types");
    const parent = inferred.getByRole("button", { name: "ex:Parent", exact: true });
    const alice = page.locator(`.instance-subject[aria-label="${EX}alice"]`);
    const type = page.getByLabel("Value of rdf:type", { exact: true });

    // The entry names the project and the dialog shows the scope before running.
    const tabName = await page.locator(".tab.active .tab-name").textContent();
    assert.equal(await run.getAttribute("aria-label"), `Run reasoning for ${tabName}`);
    assert.equal(await run.getAttribute("title"), `Run reasoning for ${tabName}`);
    await run.click();
    const scope = page.getByRole("dialog", { name: "Run reasoning" });
    assert.equal(await scope.locator(".reasoning-project").textContent(), tabName);
    assert.deepEqual(await scope.getByLabel("OWL 2 RL").locator("option").allTextContents(), ["TBox only", "TBox + family.ttl"]);
    assert.equal(await scope.getByLabel("OWL 2 RL").inputValue(), "data");
    await page.keyboard.press("Escape");
    await scope.waitFor({ state: "detached" });

    for (let i = 0; i < 2; i++) {
      await reason(page);
      await parent.waitFor();
      const snapshot = await reasonParts(page);
      assert.equal(snapshot.mode, "source");
      assert.equal(snapshot.turtle, source);
      assert.ok(snapshot.size > limit, "the project has its own byte budget");
      assert.equal(snapshot.project.metadata.title, "Família 家族");
      assert.equal(await status.textContent(), "2 inferred type assignments");
      assert.equal(await parent.count(), 1);
      assert.deepEqual(await type.evaluateAll((fields) => fields.map((f) => f.value)), ["ex:Guardian"]);
    }
    assert.ok(await page.locator("#undo-btn").isDisabled());
    await page.locator('.instance-subject[aria-label^="_:"]').click();
    await parent.waitFor();
    await alice.click();
    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export", exact: true }).click();
    await page.getByRole("menuitem", { name: /^Instance data · ABox/ }).click();
    assert.equal(await fs.readFile(await (await download).path(), "utf8"), source);

    // A reply keeps the dataset it read: another dataset does not show it, and
    // switching back to the dataset does.
    await hold(page);
    const stale = page.waitForResponse("**/api/reason");
    await reason(page);
    await status.getByText("Running OWL 2 RL reasoning…").waitFor();
    assert.equal(await run.getAttribute("data-state"), "pending");
    await run.click();
    assert.ok(await scope.getByRole("button", { name: "Run" }).isDisabled(), "one run per project at a time");
    await page.keyboard.press("Escape");
    await bind(page, "other.ttl", prefix + "ex:eve a ex:Person .\n");
    assert.ok((await stale).ok());
    await page.evaluate(() => window.releaseReasoning());
    await status.getByText("2 inferred type assignments", { exact: true }).waitFor();
    await page.locator('.instance-subject[aria-label$="eve"]').click();
    assert.ok(await inferred.isHidden());
    await page.locator('[data-dataset="family.ttl"]').click();
    await alice.click();
    await parent.waitFor();

    await reason(page);
    await parent.waitFor();
    await type.fill("ex:Person");
    assert.ok(await inferred.isVisible(), "unapplied edits do not change the reasoning inputs");
    await page.getByRole("button", { name: "Apply 1" }).click();
    assert.equal(await status.textContent(), "Outdated · 2 inferred type assignments");
    assert.equal(await run.getAttribute("data-state"), "outdated");
    assert.ok(await inferred.isHidden());
    await run.click();
    await scope.locator(".reasoning-outdated").waitFor();
    await page.keyboard.press("Escape");
    await reason(page);
    await status.getByText("1 inferred type assignment", { exact: true }).waitFor();
    const edited = await reasonParts(page);
    assert.equal(edited.mode, "labels");
    assert.ok(edited.turtle.includes(`ex:links ${targets.join(",")}`));
    assert.ok(edited.turtle.length < limit);
    assert.ok(await inferred.isHidden(), "Alice no longer has an inferred type");
    await page.locator('.instance-subject[aria-label^="_:"]').click();
    await parent.waitFor();
    await alice.click();

    await page.locator("#view-canvas").click();
    await page.locator(".edge-label.eq").click();
    await page.getByRole("button", { name: "Remove equivalence" }).click();
    await page.locator("#view-instances").click();
    assert.equal(await status.textContent(), "Outdated · 1 inferred type assignment");
    await reason(page);
    await status.getByText("No new types or links inferred.", { exact: true }).waitFor();

    await page.route("**/api/reason", (route) => route.fulfill({
      status: 500, json: { error: "Test reasoner error." },
    }), { times: 1 });
    await reason(page);
    await status.getByText("Reasoning failed. Test reasoner error.").waitFor();
    assert.ok(await run.isEnabled());
    assert.ok(await inferred.isHidden());
    assert.equal(await type.inputValue(), "ex:Person");

    const family = JSON.parse(await fs.readFile("../fixtures/family-reasoning.json", "utf8"));
    await page.evaluate((project) => window.__semanticLoom.load(project), family);
    await bind(page, "grandchildren.ttl", await fs.readFile("../fixtures/family-reasoning.ttl", "utf8"));
    await page.locator(`.instance-subject[aria-label="${EX}Elena"]`).click();
    await reason(page);
    await page.locator(".inode-type.inferred").filter({ hasText: "ex:Parent" }).first().waitFor();
    const grandchild = page.locator(`.iedge.inferred[data-from="${EX}Elena"][data-to="${EX}Leo"]`);
    await grandchild.waitFor({ state: "attached" });
    assert.equal(await grandchild.getAttribute("marker-end"), "url(#imk-inferred)");
    assert.ok(await page.locator(".elabel.inferred").filter({ hasText: "ex:hasGrandchild" }).isVisible());
    const inverse = page.locator(`.iedge.inferred[data-from="${EX}Leo"][data-to="${EX}Elena"]`);
    const straight = /^M[-.\d ]+ L[-.\d ]+$/;
    const curve = /^M([^Q]+) Q([^ ]+ [^ ]+) (.+)$/;
    const forward = (await grandchild.getAttribute("d")).match(curve);
    const reverse = (await inverse.getAttribute("d")).match(curve);
    assert.equal(forward[1], reverse[3]);
    assert.equal(forward[3], reverse[1]);
    const [start, control, end] = forward.slice(1).map(pair => pair.split(" ").map(Number));
    const opposite = reverse[2].split(" ").map(Number);
    assert.ok(Math.hypot(control[0] - opposite[0], control[1] - opposite[1]) > 1);
    for (const axis of [0, 1]) {
      assert.ok(Math.abs(control[axis] + opposite[axis] - start[axis] - end[axis]) < 1e-8);
    }
    assert.match(await page.locator("path.iedge:not(.inferred):not(.fold)[marker-end]").first().getAttribute("d"), straight);
    delete family.object_properties.find((p) => p.id === "ex:hasGrandchild").inverseOf;
    await page.evaluate((project) => window.__semanticLoom.load(project), family);
    await bind(page, "one-way.ttl", await fs.readFile("../fixtures/family-reasoning.ttl", "utf8"));
    await page.locator(`.instance-subject[aria-label="${EX}Elena"]`).click();
    await reason(page);
    await grandchild.waitFor({ state: "attached" });
    assert.match(await grandchild.getAttribute("d"), straight);
    // Switching views in the same project keeps the results, and the ABox depth control still works.
    await page.locator("#view-shapes").click();
    assert.equal(await run.getAttribute("data-state"), "done");
    await page.locator("#view-instances").click();
    await grandchild.waitFor({ state: "attached" });
    await page.locator("#instance-hops").selectOption("2");
    await page.locator("#instance-hops").selectOption("all");
    await grandchild.waitFor({ state: "attached" });

    await projectTabs(page, browser);
  } finally {
    await browser.close();
  }
})().catch((error) => { console.error(error); process.exitCode = 1; });
