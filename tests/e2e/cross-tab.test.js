"use strict";
// Issue #28: one proposal changes two open projects that import each other.
// Each is checked against the other's proposed state; one failing operation
// blocks both; applying changes both, kept together as one batch. A batch left
// half-written is finished at the next start; a pending proposal outlives a
// reload and is checked again; a manual edit makes it stale. Env: BASE_URL, OUT_DIR.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");

// BASE defines the space; BUILDING imports BASE and refines it.
const BASE = {
  metadata: { ontoIRI: "https://example.org/base", defaultPrefix: "base", prefixes: ["base=https://example.org/base#"] },
  classes: [{ id: "base:Space", label_en: "Space" }],
  object_properties: [{ id: "base:Hall" }],  // a mistake the proposal fixes: a hall is a class
};
const BUILDING = {
  metadata: { ontoIRI: "https://example.org/building", defaultPrefix: "ex", prefixes: ["ex=https://example.org/building#", "base=https://example.org/base#"],
    importsOnto: ["https://example.org/base"] },
  classes: [{ id: "ex:Room", parent: ["base:Space"] }],
};

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    await page.evaluate(([a, b]) => { window.__semanticLoom.open(a, "base.json"); window.__semanticLoom.open(b, "building.json"); }, [BASE, BUILDING]);
    const docs = () => page.evaluate(() => window.__semanticLoom.docs());
    const [base, building] = await docs();
    assert.equal(building.active, true);
    // A project's classes, read from its kept draft (any tab, shown or not).
    const classes = (doc) => page.evaluate((id) => JSON.parse(localStorage.getItem(`semantic-loom:draft:${id}`)).project.classes.map((c) => c.id), doc);
    const settle = () => page.waitForTimeout(700);  // the draft of the shown tab is written 400 ms after an edit

    // Pair a client.
    await page.locator("#model-btn").click();
    await page.locator("#panel-connections").click();
    const dialog = page.locator("#model-dialog");
    await dialog.getByRole("button", { name: "Make token" }).click();
    const url = await page.locator("#model-url").inputValue();
    const token = await page.locator("#model-token").inputValue();
    await dialog.getByRole("button", { name: "Connect this page" }).click();
    await dialog.getByRole("button", { name: "Turn off" }).waitFor();
    await dialog.getByRole("button", { name: "Close" }).click();
    let rid = 0;
    const call = async (name, args = {}) => {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ jsonrpc: "2.0", id: ++rid, method: "tools/call", params: { name, arguments: args } }) });
      const body = await res.json();
      if (body.result.isError) return { error: body.result.content[0].text };
      return body.result.structuredContent;
    };
    const settled = async (p) => call("proposal", { id: p.id, wait_seconds: 30 });
    const hall = [{ project: base.docId, op: "delete", sheet: "object_properties", id: "base:Hall", action: "Make a hall a class" },
      { project: base.docId, op: "create", sheet: "classes", id: "base:Hall", action: "Make a hall a class" }];
    const lobby = { project: building.docId, op: "create", sheet: "classes", id: "ex:Lobby", fields: { parent: ["base:Hall"] }, action: "Add a lobby" };

    // Alone, the building's lobby takes a property of its import for a class: blocked.
    let p = await settled(await call("propose", { instruction: "a lobby", ops: [lobby] }));
    assert.equal(p.phase, "blocked", JSON.stringify(p));
    assert.ok(p.newProblems?.some((m) => /base:Hall is an? object property, not a class/.test(m)), JSON.stringify(p.newProblems));

    // With the hall in the imported project, both are checked against each other's proposed state: ready.
    p = await settled(await call("propose", { instruction: "a hall and a lobby", ops: [...hall, lobby] }));
    assert.equal(p.phase, "ready", JSON.stringify(p));
    assert.deepEqual(p.projects.map((x) => x.project), [base.docId, building.docId]);
    const panel = page.locator("#command-panel");
    assert.deepEqual(await panel.locator(".cp-group").allTextContents(), ["Project · base", "Project · building"]);

    // One operation that cannot be planned blocks the whole proposal: neither project changes.
    p = await settled(await call("propose", { replace: true, instruction: "a hall and a bad delete", ops: [...hall, { project: building.docId, op: "delete", sheet: "classes", id: "ex:Nothing" }] }));
    assert.equal(p.phase, "blocked");
    assert.equal(p.errors[0].op, 2, "the error names the operation in the whole list");
    assert.equal(await page.locator("#proposal-apply").isDisabled(), true);
    assert.deepEqual(await classes(base.docId), ["base:Space"]);

    // A pending proposal outlives a reload: planned and checked again from the restored drafts.
    p = await settled(await call("propose", { instruction: "a hall and a lobby", ops: [...hall, lobby] }));
    assert.equal(p.phase, "ready");
    await page.reload();
    await page.locator("#command-panel .cp-phase", { hasText: "Rebuilt" }).waitFor();
    await page.locator("#command-panel .gate.confirm", { hasText: "The page was reloaded" }).waitFor();
    await page.locator("#proposal-apply:not([disabled])").waitFor();
    assert.equal((await docs()).length, 2);

    // A manual edit in one of the projects makes it stale: rebuilt, to be checked again.
    const reopened = await call("proposal", {});
    assert.match(reopened.note, /reloaded/);
    // Switch to the base project and add a class there by hand.
    await page.evaluate((id) => window.__semanticLoom.activate(window.__semanticLoom.docs().findIndex((d) => d.docId === id)), base.docId);
    await page.locator('.list-head button.add-btn[aria-label="Add class"]').click();
    await page.waitForFunction(() => /Rebuilt/.test(document.querySelector("#command-panel .cp-phase")?.textContent || "") &&
      window.__semanticLoom.model().proposal?.note?.includes("workspace changed"));
    await page.locator("#proposal-apply:not([disabled])").waitFor();

    // Apply: both projects change at once, each with its own undo step.
    await page.locator("#proposal-apply").click();
    await panel.locator(".cp-phase", { hasText: "Applied" }).waitFor();
    await settle();
    assert.ok((await classes(base.docId)).includes("base:Hall"));
    assert.ok((await classes(building.docId)).includes("ex:Lobby"));
    const store = () => page.evaluate(() => new Promise((resolve) => {
      const req = indexedDB.open("semantic-loom-abox");
      req.onsuccess = () => {
        const db = req.result, tx = db.transaction("batches");
        tx.objectStore("batches").getAll().onsuccess = (e) => { const out = e.target.result; db.close(); resolve(out); };
      };
    }));
    assert.deepEqual(await store(), [], "the batch record is gone once the drafts are written");
    assert.equal(await page.evaluate(() => Object.keys(localStorage).filter((k) => k.startsWith("semantic-loom:batch:")).length), 0);

    // A page that stopped after the batch transaction but before the drafts: the next start finishes it, once.
    const draft = await page.evaluate((id) => JSON.parse(localStorage.getItem(`semantic-loom:draft:${id}`)), base.docId);
    const later = { ...draft, savedAt: draft.savedAt + 60000, batch: "p-test", project: { ...draft.project, classes: [...draft.project.classes, { id: "base:Atrium" }] } };
    await page.evaluate((d) => new Promise((resolve) => {
      localStorage.setItem("semantic-loom:batch:p-test", "1");
      const req = indexedDB.open("semantic-loom-abox");
      req.onsuccess = () => {
        const db = req.result, tx = db.transaction("batches", "readwrite");
        tx.objectStore("batches").put({ id: "p-test", at: Date.now(), drafts: [d] }, "p-test");
        tx.oncomplete = () => { db.close(); resolve(); };
      };
    }), later);
    await page.reload();
    await page.waitForFunction(() => !Object.keys(localStorage).some((k) => k.startsWith("semantic-loom:batch:")));
    assert.ok((await classes(base.docId)).includes("base:Atrium"), "the batch's draft was written");
    assert.deepEqual(await store(), []);
    // The tabs come back in the order their drafts were kept: find the base project's.
    await page.evaluate((id) => window.__semanticLoom.activate(window.__semanticLoom.docs().findIndex((d) => d.docId === id)), base.docId);
    assert.ok((await page.evaluate(() => window.__semanticLoom.project.classes.map((c) => c.id))).includes("base:Atrium"), "and is shown");

    assert.deepEqual(errors, []);
    console.log("PASS cross-tab proposals: checked against each other, all or nothing, one batch, recovered, kept across a reload, made stale by edits");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
