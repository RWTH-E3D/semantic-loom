"use strict";
// Issue #27: a deterministic MCP client pairs with the open page, reads the active
// draft, proposes ordered operations and observes the user's confirmation. A
// violating proposal is blocked, a revised one applied as history entries, a stale
// one rebuilt; nothing changes before the user applies. Env: BASE_URL, OUT_DIR.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const OUT = process.env.OUT_DIR;
fs.mkdirSync(OUT, { recursive: true });
const DATA = path.join(OUT, "building.ttl");
fs.writeFileSync(DATA, `@prefix ex: <https://example.org/building#> .
@prefix inst: <https://example.org/building/id/> .
inst:Room101 a ex:Room ;
  ex:location "Floor 1" .
`);
const PROJECT = {
  metadata: { ontoIRI: "https://example.org/building", defaultPrefix: "ex", prefixes: ["ex=https://example.org/building#"] },
  classes: [{ id: "ex:Room", label_en: "Room" }, { id: "ex:Window", label_en: "Window" }],
  data_properties: [{ id: "ex:location", domain: ["ex:Room"] }],
  node_shapes: [{ id: "ex:RoomShape", targetClass: ["ex:Room"] }],
  property_shapes: [{ shape: "ex:RoomShape", path: "ex:location", minCount: "1", message: "A room has a location." }],
};

(async () => {
  const browser = await chromium.launch();
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "building.json"), PROJECT);
    const chooser = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "Open", exact: true }).click();
    await page.getByRole("menuitem", { name: /^Open instance data/ }).click();
    await (await chooser).setFiles(DATA);
    await page.locator(".instance-subject").first().waitFor();
    const project = () => page.evaluate(() => window.__semanticLoom.project);

    // Make the client token once, then route the client to this page.
    await page.locator("#model-btn").click();
    await page.locator("#command-panel").waitFor();
    await page.locator("#panel-connections").click();
    const dialog = page.locator("#model-dialog");
    await dialog.getByRole("button", { name: "Make token" }).click();
    const url = await page.locator("#model-url").inputValue();
    assert.match(url, /^http:\/\/127\.0\.0\.1:\d+\/mcp$/);
    const token = await page.locator("#model-token").inputValue();
    await dialog.getByRole("button", { name: "Connect this page" }).click();
    await dialog.getByRole("button", { name: "Turn off" }).waitFor();
    let rid = 0;
    const rpc = async (method, params, auth = token) => {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth}` },
        body: JSON.stringify({ jsonrpc: "2.0", id: ++rid, method, params }) });
      return { status: res.status, body: res.status === 200 ? await res.json() : null };
    };
    const call = async (name, args = {}) => {
      const { body } = await rpc("tools/call", { name, arguments: args });
      assert.ok(body.result, JSON.stringify(body));
      if (body.result.isError) return { error: body.result.content[0].text };
      return body.result.structuredContent;
    };
    assert.equal((await rpc("ping", {}, "wrong")).status, 401, "an unpaired client is refused");
    const init = await rpc("initialize", { protocolVersion: "2025-06-18", clientInfo: { name: "deterministic-test" }, capabilities: {} });
    assert.equal(init.body.result.serverInfo.name, "loom");
    await page.locator("#model-status", { hasText: "Connected: deterministic-test" }).waitFor();
    await page.locator("#model-dialog").getByRole("button", { name: "Close" }).click();

    // #58. A dataset starts as a detached candidate, including its namespace and rules.
    await page.evaluate(() => window.__semanticLoom.open({
      metadata: { ontoIRI: "https://example.org/social", defaultPrefix: "ex", prefixes: ["ex=https://example.org/social#"] },
    }, "social.json"));
    assert.match((await call("export_project", { format: "abox" })).error, /No active dataset/);
    assert.match((await call("export_project", { format: "shapes" })).error, /no shapes/);
    assert.match((await call("export_project", { format: "json", path: "other.json" })).error, /Only format/);
    assert.match((await call("save_project", { path: "other.json" })).error, /no arguments/);
    const dataset = "people.ttl";
    const create = { op: "create_dataset", dataset, iri: "https://example.org/people/", action: "Create people" };
    const people = [
      { op: "namespace", target: "dataset", dataset, prefix: "person", iri: create.iri },
      create,
      { op: "namespace", target: "project", prefix: "foaf", iri: "http://xmlns.com/foaf/0.1/" },
      { op: "create", sheet: "classes", id: "foaf:Person", action: "Define people" },
      { op: "create", sheet: "object_properties", id: "foaf:knows", fields: { domain: ["foaf:Person"], range: ["foaf:Person"] }, action: "Define people" },
      { op: "create", sheet: "node_shapes", id: "ex:PersonShape", fields: { targetClass: ["foaf:Person"] }, action: "Define people" },
      { op: "create", sheet: "property_shapes", fields: { shape: "ex:PersonShape", path: "foaf:knows", minCount: "1" }, action: "Define people" },
      ...[["Alice", "a", "foaf:Person"], ["Bob", "a", "foaf:Person"], ["Alice", "foaf:knows", "person:Bob"], ["Bob", "foaf:knows", "person:Alice"]]
        .map(([s, p, o]) => ({ op: "add", dataset, s, p, o, action: "Introduce people" })),
    ];
    const preview = async (ops) => {
      const proposed = await call("propose", { instruction: "Create people", ops });
      return call("proposal", { id: proposed.id, wait_seconds: 30 });
    };
    const countDatasets = () => page.evaluate(() => window.__semanticLoom.instances().datasets.length);
    assert.equal((await preview([create, create])).phase, "blocked");
    const missingLink = await preview(people.slice(0, -1));
    assert.equal(missingLink.phase, "blocked", JSON.stringify(missingLink));
    assert.equal(missingLink.checks[0].blocking.length, 1);
    assert.equal(await countDatasets(), 0);
    const pending = await preview(people);
    assert.equal(pending.phase, "ready", JSON.stringify(pending));
    assert.equal(pending.actions[0].target, dataset);
    assert.match((await call("export_project", { format: "backup" })).error, /^Apply or discard the pending proposal/);
    await call("discard", { id: pending.id });
    assert.equal(await countDatasets(), 0);
    // The same graph can also arrive as a single Turtle snapshot (#60).
    const content = `@prefix foaf: <http://xmlns.com/foaf/0.1/> .
      @prefix person: <https://example.org/people/> .
      person:Alice a foaf:Person ; foaf:knows person:Bob .
      person:Bob a foaf:Person ; foaf:knows person:Alice .`;
    const trig = content.replace("person:Alice a", "person:first { person:Alice a")
      .replace("person:Bob a", "} person:second { person:Bob a") + " }";
    const union = await preview([...people.slice(0, -4), { op: "import_dataset", dataset, format: "trig", content: trig }]);
    assert.equal(union.phase, "ready", JSON.stringify(union));
    await call("discard", { id: union.id });
    const peopleImport = await preview([...people.slice(0, -4), { op: "import_dataset", dataset, content }]);
    assert.equal(peopleImport.phase, "ready", JSON.stringify(peopleImport));
    await page.locator("#proposal-apply").click();
    const applied = await call("session");
    const created = applied.tabs.find((t) => t.active).datasets[0];
    assert.equal(created.id, applied.active.dataset);
    const checked = await call("validate", { dataset: created.id });
    assert.equal(checked.conforms, true, JSON.stringify(checked));
    assert.equal(checked.outOfDate, false);
    assert.equal(created.instanceNamespace.iri, create.iri);
    assert.equal((await call("search", { dataset: created.id, type: "foaf:Person", has: ["foaf:knows"] })).total, 2);
    assert.equal(applied.tabs[0].datasets.length, 1);
    // #62. Save is browser-only. Exports never reuse a writable handle or ask
    // for a file picker, and the MCP response cannot confirm a completed download.
    await page.evaluate(() => {
      window.realStorageSetItem = Storage.prototype.setItem;
      Storage.prototype.setItem = function (...args) {
        if (this === localStorage) throw new DOMException("full", "QuotaExceededError");
        return window.realStorageSetItem.apply(this, args);
      };
    });
    assert.match((await call("save_project")).error, /browser storage/);
    await page.evaluate(() => { Storage.prototype.setItem = window.realStorageSetItem; });
    const saveResult = await call("save_project");
    assert.equal(saveResult.project, applied.active.project);
    assert.equal(saveResult.status, "saved_in_browser");
    assert.equal(saveResult.unsaved, false);
    await page.evaluate(() => { window.showSaveFilePicker = () => { throw new Error("Unexpected file picker"); }; });
    const exported = async (format) => {
      const pendingDownload = page.waitForEvent("download", { timeout: 5000 });
      const result = await call("export_project", { format });
      assert.equal(result.status, "download_requested", JSON.stringify(result));
      assert.equal(result.confirmed, false);
      assert.equal(result.project, applied.active.project);
      const file = await pendingDownload;
      assert.equal(file.suggestedFilename(), result.name);
      return fs.readFileSync(await file.path(), "utf8");
    };
    assert.equal(JSON.parse(await exported("json")).classes[0].id, "foaf:Person");
    assert.match(await exported("ontology"), /Person/);
    assert.match(await exported("shapes"), /PersonShape/);
    assert.match(await exported("abox"), /Alice/);
    // A tab switch while the server generates Turtle must not retarget the download.
    await page.route("**/api/combined", async (route) => {
      await page.evaluate(() => window.__semanticLoom.activate(0));
      await route.continue();
    }, { times: 1 });
    const combined = await exported("combined");
    assert.equal((await call("session")).active.project, applied.tabs[0].project);
    await page.evaluate(() => window.__semanticLoom.activate(1));
    assert.match(combined, /Alice/);
    assert.match(combined, /PersonShape/);
    const snapshot = await exported("trig");
    assert.match(snapshot, /Alice/);
    assert.match(snapshot, /PersonShape/);
    assert.match(await exported("bundle"), /^PK/);
    assert.match(await exported("backup"), /^PK/);
    for (let i = 0; i < 3; i++) await page.locator("#undo-btn").click();
    assert.equal(await countDatasets(), 0);
    for (let i = 0; i < 3; i++) await page.locator("#redo-btn").click();
    await page.waitForFunction(() => window.__semanticLoom.instances().datasets[0]?.triples === 4);
    // A standalone empty dataset uses UI defaults and leaves the active dataset alone.
    const extra = await preview([{ op: "create_dataset", dataset: "notes.ttl" }]);
    assert.equal(extra.phase, "ready", JSON.stringify(extra));
    await page.locator("#proposal-apply").click();
    const afterEmpty = await call("session");
    assert.equal(afterEmpty.active.dataset, created.id);
    assert.deepEqual(afterEmpty.tabs[1].datasets[1].instanceNamespace, { prefix: "inst", iri: "https://example.org/social/id/" });
    assert.equal(afterEmpty.tabs[1].datasets[1].statements, 0);
    await page.locator("#undo-btn").click();
    assert.equal(await countDatasets(), 1);
    // A manual creation using the reserved name forces a fresh check and blocks Apply.
    const stale = await preview([{ op: "create_dataset", dataset: "social-abox.ttl" }]);
    assert.equal(stale.phase, "ready");
    await page.evaluate(() => window.__semanticLoom.setView("instances"));
    await page.locator("#add-dataset-btn").click();
    const rebuilt = await call("proposal", { id: stale.id, wait_seconds: 30 });
    assert.equal(rebuilt.phase, "blocked", JSON.stringify(rebuilt));
    assert.match(rebuilt.errors[0].message, /already exists/);
    await call("discard", { id: stale.id });
    assert.equal(await countDatasets(), 2);
    page.once("dialog", (d) => d.accept());
    await page.evaluate(() => window.__semanticLoom.close(1));

    // Reads.
    const session = await call("session");
    assert.equal(session.tabs.length, 1);
    const ds = session.tabs[0].datasets[0];
    assert.equal(ds.name, "building.ttl");
    assert.deepEqual(ds.instanceNamespace, { prefix: "inst", iri: "https://example.org/building/id/" });
    const found = await call("search", { query: "room", kinds: ["class", "instance"] });
    assert.deepEqual(found.matches.map((m) => m.id), ["ex:Room", "inst:Room101"]);
    const read = await call("read", { items: [{ sheet: "classes", id: "ex:Room" }, { dataset: ds.id, iri: "inst:Room101" }, { sheet: "classes", id: "ex:Nope" }] });
    assert.equal(read.items[0].fields.label_en, "Room");
    assert.deepEqual(read.items[0].shapes, [{ sheet: "node_shapes", id: "ex:RoomShape" }]);
    assert.deepEqual(read.items[0].instances, [{ dataset: ds.id, count: 1 }]);
    assert.deepEqual(read.items[1].statements, [{ p: "a", o: "ex:Room" }, { p: "ex:location", o: { value: "Floor 1" } }]);
    assert.match(read.items[2].error, /No classes row ex:Nope/);
    // Small-context models: an instance IRI in id still reads, a bad sheet names the valid ones,
    // and a search hit without rdfs:label shows a short literal as its label.
    const lenient = await call("read", { items: [{ dataset: ds.id, id: "inst:Room101" }, { sheet: "rooms", id: "x" }] });
    assert.deepEqual(lenient.items[0].statements, read.items[1].statements);
    assert.match(lenient.items[1].error, /Unknown sheet "rooms"\. Sheets: metadata, classes/);
    assert.equal(found.matches.find((m) => m.id === "inst:Room101").label, "Floor 1");

    // Validate without touching the stored reports or opening a proposal.
    const valid = await call("validate", { project: session.active.project, dataset: ds.id });
    assert.equal(valid.complete, true, JSON.stringify(valid));
    assert.equal(valid.conforms, true);
    assert.equal(valid.outOfDate, false);
    assert.equal(valid.revision, ds.revision);
    assert.equal(valid.projectRevision, session.tabs[0].revision);
    assert.equal((await call("problems")).reports[0].report, null);
    assert.match((await call("validate", { dataset: "missing" })).error, /No dataset/);
    assert.deepEqual(await call("session"), session);

    // A structural error is named and nothing is checked.
    let r = await call("propose", { instruction: "rename the room", ops: [{ op: "set", sheet: "classes", id: "ex:Room", field: "label_en", from: "Hall", to: "Space" }] });
    assert.equal(r.phase, "blocked");
    assert.match(r.errors[0].message, /label_en is "Room", not "Hall"/);

    // A proposal whose data breaks a rule is blocked, and nothing changes.
    const ops = [
      { op: "set", sheet: "classes", id: "ex:Room", field: "label_en", from: "Room", to: "Space", action: "label ex:Room Space" },
      { op: "add", dataset: ds.id, s: "Room102", p: "a", o: "ex:Room", action: "create Room102" },
    ];
    r = await call("propose", { instruction: "Call rooms spaces and add room 102", ops });
    r = await call("proposal", { id: r.id, wait_seconds: 30 });
    assert.equal(r.phase, "blocked");
    assert.equal(r.checks[0].blocking.length, 1);
    assert.match(r.checks[0].blocking[0].message, /A room has a location/);
    assert.match(await page.locator("#command-panel").innerText(), /Call rooms spaces and add room 102[\s\S]*1 new violation/);
    assert.ok(await page.locator("#proposal-apply").isDisabled());
    assert.equal((await project()).classes[0].label_en, "Room", "nothing changed");

    // The revision replaces it; it passes and waits for the user.
    ops.push({ op: "add", dataset: ds.id, s: "Room102", p: "ex:location", o: { value: "Floor 2" }, action: "create Room102" });
    r = await call("propose", { instruction: "Call rooms spaces and add room 102 on floor 2", ops });
    r = await call("proposal", { id: r.id, wait_seconds: 30 });
    assert.equal(r.phase, "ready", JSON.stringify(r));
    assert.deepEqual(r.actions.map((a) => [a.label, a.target]), [["label ex:Room Space", "project"], ["create Room102", "building.ttl"]]);

    // A manual edit while it waits: rebuilt from the current drafts, to be confirmed again.
    await page.evaluate(() => window.__semanticLoom.setView("canvas"));
    await page.locator("#term-lists .term", { hasText: /^ex:Window$/ }).click();
    await page.fill('[data-f="label_en"]', "Window pane");
    await page.press('[data-f="label_en"]', "Tab");
    r = await call("proposal", { wait_seconds: 30 });
    assert.equal(r.phase, "ready");
    assert.match(r.note, /rebuilt from the current drafts/);

    // The user applies it; the model sees the decision.
    const waited = call("proposal", { id: r.id, wait_seconds: 60, until: "decided" });
    await page.locator("#proposal-apply").click();
    r = await waited;
    assert.equal(r.phase, "applied");
    assert.equal(r.decidedBy, "user");
    assert.equal((await project()).classes[0].label_en, "Space");
    await page.evaluate(() => window.__semanticLoom.setView("instances"));
    await page.locator('.instance-subject[aria-label="https://example.org/building/id/Room102"]').waitFor();

    // Hold a validation request across Undo. Its report describes the old revision.
    let resume;
    const hold = new Promise((resolve) => { resume = resolve; });
    await page.route("**/api/validate-rules", async (route) => {
      await hold;
      await route.continue();
    }, { times: 1 });
    const requested = page.waitForRequest("**/api/validate-rules");
    const validating = call("validate");
    await requested;

    // Each action is one undo step: undo removes Room102 with its location; the label stays.
    await page.locator("#undo-btn").click();
    await page.locator('.instance-subject[aria-label="https://example.org/building/id/Room102"]').waitFor({ state: "detached" });
    resume();
    assert.equal((await validating).outOfDate, true);
    assert.equal((await project()).classes[0].label_en, "Space");
    await page.locator("#undo-btn").click();
    await page.waitForFunction(() => window.__semanticLoom.project.classes[0].label_en === "Room");

    // Every kind of ontology operation the editor supports, in one proposal.
    r = await call("propose", { instruction: "extend the building ontology", ops: [
      { op: "set", sheet: "metadata", field: "title", from: "", to: "Building", action: "title" },
    ] });
    r = await call("proposal", { id: r.id, wait_seconds: 30 });
    assert.equal(r.phase, "ready", JSON.stringify(r));
    r = await call("propose", { instruction: "also import BOT and edit terms", ops: [
      { op: "set", sheet: "metadata", field: "importsOnto", from: [], to: ["https://w3id.org/bot"], action: "import BOT" },
      { op: "create", sheet: "datatypes", id: "Area", fields: { label_en: "Area" }, action: "datatype Area" },
      { op: "create", sheet: "object_properties", id: "hasWindow", fields: { domain: ["ex:Room"], range: ["ex:Window"] }, action: "hasWindow" },
      { op: "create", sheet: "restrictions", fields: { class_id: "ex:Room", property: "ex:hasWindow", constraint: "owl:minCardinality", value: "1" }, action: "rooms have windows" },
      { op: "set", sheet: "classes", id: "ex:Window", field: "definition_en", from: "", to: "An opening in a wall.", action: "define Window" },
      { op: "set", sheet: "classes", id: "ex:Window", field: "id", from: "ex:Window", to: "ex:Opening", action: "rename Window" },
      { op: "create", sheet: "node_shapes", id: "ex:OpeningShape", fields: { targetClass: ["ex:Opening"] }, action: "opening shape" },
      { op: "create", sheet: "property_shapes", fields: { shape: "ex:OpeningShape", path: "rdfs:label", maxCount: "1" }, action: "opening shape" },
      { op: "delete", sheet: "property_shapes", id: "ex:RoomShape|ex:location", action: "drop the location rule" },
    ] });
    r = await call("proposal", { id: r.id, wait_seconds: 30 });
    assert.equal(r.phase, "ready", JSON.stringify(r));
    assert.ok(r.rulesChanged.includes("ex:OpeningShape"), JSON.stringify(r.rulesChanged));
    assert.deepEqual((await call("session")).proposal.actions, r.actions);
    assert.ok(r.actions.length === 9, "two operations with one label are one action");
    await page.locator("#proposal-apply").click();
    let p = await project();
    assert.equal(p.metadata.title, "Building");
    assert.deepEqual(p.metadata.importsOnto, ["https://w3id.org/bot"]);
    assert.equal(p.datatypes[0].id, "ex:Area");
    assert.deepEqual([p.object_properties[0].id, p.object_properties[0].range], ["ex:hasWindow", ["ex:Opening"]], "the rename reaches references");
    assert.deepEqual([p.restrictions[0].class_id, p.restrictions[0].constraint], ["ex:Room", "owl:minCardinality"]);
    assert.equal(p.classes[1].id, "ex:Opening");
    assert.equal(p.classes[1].definition_en, "An opening in a wall.");
    assert.deepEqual(p.node_shapes.map((n) => n.id), ["ex:RoomShape", "ex:OpeningShape"]);
    assert.deepEqual(p.property_shapes.map((x) => x.path), ["rdfs:label"]);
    for (let i = 0; i < 9; i++) await page.locator("#undo-btn").click();
    p = await project();
    assert.deepEqual([p.metadata.title, p.classes[1].id, p.property_shapes.length], ["", "ex:Window", 1], "each action undoes");

    // Inline Turtle follows ordinary dataset review, validation and undo (#60).
    const turtle = (content) => call("propose", { instruction: "Import a room", ops: [
      { op: "import_dataset", dataset: ds.id, content, action: "Import a room" },
    ] });
    const room = `@prefix b: <https://example.org/building#> .
      @prefix i: <https://example.org/building/id/> .
      i:Room500 a b:Room`;
    assert.match((await turtle("bad turtle")).error, /parse Turtle/);
    assert.match((await turtle("<https://example.org/C> a <http://www.w3.org/2002/07/owl#Class> .")).error, /ontology/);
    assert.match((await turtle("<room> a <Class> .")).error, /absolute IRIs/);
    assert.match((await turtle("界".repeat(22000))).error, /64 KiB/);
    assert.match((await turtle(room + " ; b:location [] .")).error, /blank nodes/);
    assert.match((await turtle(room + " ; b:location " + Array.from({ length: 500 }, (_, i) => i).join(",") + " .")).error, /500 operations/);
    r = await turtle(room + " .");
    assert.equal((await call("proposal", { id: r.id, wait_seconds: 30 })).phase, "blocked");
    const validRoom = room + ' ; b:location "楼上"@zh ; b:door i:Room101 ; b:number 007 .';
    const findRoom = async () => (await call("search", { query: "Room500", kinds: ["instance"] })).total;
    r = await turtle(validRoom);
    r = await call("proposal", { id: r.id, wait_seconds: 30 });
    assert.equal(r.phase, "ready", JSON.stringify(r));
    assert.equal(r.actions[0].changes.length, 4);
    assert.equal(await findRoom(), 0);
    await call("discard", { id: r.id });
    assert.equal(await findRoom(), 0);
    r = await turtle(validRoom);
    assert.equal((await call("proposal", { id: r.id, wait_seconds: 30 })).phase, "ready");
    await page.locator("#proposal-apply").click();
    const imported = (await call("read", { items: [{ dataset: ds.id, iri: "inst:Room500" }] })).items[0];
    const byPredicate = Object.fromEntries(imported.statements.map(({ p, o }) => [p, o]));
    assert.deepEqual(byPredicate["ex:location"], { value: "楼上", lang: "zh" });
    assert.deepEqual(byPredicate["ex:number"], { value: "007", datatype: "xsd:integer" });
    assert.equal(byPredicate["ex:door"], "inst:Room101");
    await page.locator("#undo-btn").click();
    await page.locator('.instance-subject[aria-label="https://example.org/building/id/Room500"]').waitFor({ state: "detached" });
    assert.equal(await findRoom(), 0);

    // Namespaces come first; the model may withdraw its proposal.
    r = await call("propose", { instruction: "add a sensor class", ops: [
      { op: "create", sheet: "classes", id: "sosa:Sensor", fields: { label_en: "Sensor" }, action: "add sosa:Sensor" },
      { op: "namespace", target: "project", prefix: "sosa", iri: "http://www.w3.org/ns/sosa/" },
    ] });
    assert.equal(r.phase, "checking", JSON.stringify(r));
    r = await call("proposal", { id: r.id, wait_seconds: 30 });
    assert.equal(r.phase, "ready");
    r = await call("discard", { id: r.id });
    assert.equal(r.phase, "discarded");
    assert.equal((await project()).classes.length, 2, "a discarded proposal changes nothing");
    await page.locator("#command-panel").getByRole("button", { name: /^Minimize/ }).click();
    assert.ok(await page.locator("#command-panel").isHidden());

    // A real tool still reaches this tab after reload, without any UI action.
    const pageId = await page.evaluate(() => window.__semanticLoom.pageId);
    await page.reload();
    await page.waitForFunction(() => window.__semanticLoom?.model().on);
    assert.equal(await page.evaluate(() => window.__semanticLoom.pageId), pageId);
    assert.equal((await call("session")).tabs[0].project, session.tabs[0].project);
    // A second dataset has more than one page of violations. Check the first
    // dataset again by name without changing the active dataset.
    const invalid = Array.from({ length: 101 }, (_, i) =>
      `<https://example.org/id/${i}> a <https://example.org/building#Room> .`).join("\n");
    const pick = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "Open", exact: true }).click();
    await page.getByRole("menuitem", { name: /^Open instance data/ }).click();
    await (await pick).setFiles({ name: "invalid.ttl", mimeType: "text/turtle", buffer: Buffer.from(invalid) });
    await page.locator(".dataset", { hasText: "invalid.ttl" }).waitFor();
    const bad = await call("validate");
    assert.equal(bad.conforms, false, JSON.stringify(bad));
    assert.equal(bad.counts.Violation, 101);
    assert.equal(bad.results.length, 100);
    assert.equal(bad.results[0].message, "A room has a location.");
    assert.equal((await call("validate", { page: 1 })).results.length, 1);
    assert.equal((await call("validate", { dataset: ds.name })).conforms, true);
    assert.equal((await call("session")).active.dataset, bad.dataset);
    {
    // #73: one quad in two graphs. Applying an edit must preserve the other occurrence.
    await page.setInputFiles("#file-input", path.resolve(__dirname, "../fixtures/building-mixed.trig"));
    await page.click("#trig-confirm");
    await page.locator("#import-preview").getByRole("button", { name: "Import" }).click();
    await page.locator('#graph-panel [data-id="g1"]').waitFor();
    const registry = await call("list_graphs");
    assert.deepEqual(registry.graphs.map(g => g.statements), [0, 3, 4, 5], JSON.stringify(registry));
    // #80. Run on a graph subset without switching the UI, then repeat with the UI inputs.
    const current = (await call("session")).active;
    const owner = current.project;
    const resultOf = async launch => {
      assert.ok(launch.run_id, JSON.stringify(launch));
      for (let i = 0; i < 80; i++) {
        const r = await call("reasoning_status", { project: launch.scope.project, run_id: launch.run_id });
        if (r.state !== "pending") { assert.equal(r.state, "done", JSON.stringify(r)); return r; }
        await page.waitForTimeout(50);
      }
      assert.fail("Reasoning did not finish");
    };
    const tboxArgs = { project: owner, mode: "tbox" };
    assert.equal((await call("reasoning_status", { project: owner })).state, "none");
    assert.match((await call("run_reasoning", tboxArgs)).error, /graphs/);
    assert.match((await call("run_reasoning", { ...tboxArgs, graphs: ["absent"] })).error, /Unknown graph/);
    assert.match((await call("run_reasoning", { ...tboxArgs, graphs: ["g1"], dataset: current.dataset })).error, /dataset/);
    const schemaRun = await resultOf(await call("run_reasoning", { ...tboxArgs, graphs: ["g1"] }));
    assert.equal(schemaRun.scope.mode, "tbox");
    assert.deepEqual(schemaRun.scope.graphs, [{ id: "g1", name: "https://example.org/graphs/schema" }]);
    assert.equal(schemaRun.scope.temporary, true);
    assert.equal(schemaRun.scope.dataset, null);
    const combined = { project: owner, mode: "tbox_abox" };
    const union = await resultOf(await call("run_reasoning", { ...combined, graphs: ["g1", "g2"] }));
    assert.equal(union.scope.mode, "tbox_abox");
    assert.deepEqual((await call("list_graphs")).visible, registry.visible);
    assert.match((await call("reasoning_status", { project: owner, run_id: schemaRun.run_id })).error, /no longer/);
    assert.match((await call("run_reasoning", { ...combined, graphs: registry.visible })).error, /dataset/);
    const visible = await resultOf(await call("run_reasoning", { ...combined, graphs: registry.visible, dataset: current.dataset }));
    assert.equal(visible.scope.dataset.id, current.dataset);
    assert.equal(visible.scope.temporary, false);
    assert.equal(await page.getAttribute("#run-reasoning", "data-state"), "done");
    await page.click("#run-reasoning");
    await page.locator(".reasoning-result").waitFor();
    assert.match(await page.innerText(".reasoning-result"), /TBox \+/);
    await page.keyboard.press("Escape");
    const found = await call("search", { graphs: ["g1"], kinds: ["class"], query: "Room" });
    assert.equal(found.matches[0].id, "ex:Room", JSON.stringify(found));
    assert.deepEqual(found.statements[0].graphs, ["g1"]);
    const byId = await call("read", { graphs: ["g2"], items: [{ iri: "ex:room-101" }] });
    assert.equal(byId.items[0].described, true, JSON.stringify(byId));
    assert.ok(byId.statements.every(row => row.graphs[0] === "g2"));
    assert.equal((await call("rules", { graphs: ["g3"] })).node_shapes.length, 1);
    const graphFile = page.waitForEvent("download");
    const downloaded = await call("export_project", { graphs: ["g2"], format: "turtle" });
    assert.equal(downloaded.status, "download_requested", JSON.stringify(downloaded));
    const turtle = fs.readFileSync(await (await graphFile).path(), "utf8");
    assert.match(turtle, /room-101/);
    assert.doesNotMatch(turtle, /RoomShape/);
    const valid = await call("validate", { data_graphs: ["g2"], shape_graphs: ["g3"] });
    assert.equal(valid.conforms, true, JSON.stringify(valid));
    const triple = { s: "ex:room-101", p: "urn:status", o: { value: "active" } };
    const statusRows = async () => (await call("read_graph", { id: triple.s })).statements.filter(t => t.p === triple.p);
    const change = await preview([
      { op: "create_graph", id: "ops", name: "urn:operations" },
      { op: "add", graph: "ops", ...triple }, { op: "add", graph: "g2", ...triple },
      { op: "create", graph: "g1", sheet: "classes", id: "ex:Office", fields: {} },
    ]);
    assert.equal(change.phase, "ready", JSON.stringify(change));
    assert.deepEqual(await statusRows(), []);
    await page.click("#proposal-apply");
    assert.deepEqual((await statusRows())[0].graphs, ["g2", "ops"]);
    assert.ok((await project()).classes.some(c => c.id === "ex:Office"));
    const edit = await preview([{ op: "rename_graph", graph: "ops", name: "urn:renamed" },
      { op: "remove", graph: "g2", ...triple }]);
    assert.equal(edit.phase, "ready", JSON.stringify(edit));
    await page.click("#proposal-apply");
    assert.deepEqual((await statusRows())[0].graphs, ["ops"]);
    assert.equal((await call("list_graphs")).graphs.at(-1).name, "urn:renamed");
    const scoped = await call("select_graphs", { graphs: ["g2"], write: "g2" });
    assert.deepEqual(scoped.visible, ["g2"], JSON.stringify(scoped));
    assert.deepEqual(await statusRows(), []);
    assert.equal((await call("read_graph", { graph: "ops" })).total, 1);
    const blockedGraph = await preview([{ op: "remove", ...triple }]);
    assert.equal(blockedGraph.phase, "blocked");
    await call("discard", { id: blockedGraph.id });
    // UI and MCP read the same backend findings, including runs on an inactive tab.
    assert.equal((await call("reasoning_status", { project: owner })).state, "outdated");
    const family = JSON.parse(fs.readFileSync(path.resolve(__dirname, "../fixtures/family-reasoning.json"), "utf8"));
    await page.evaluate(raw => window.__semanticLoom.open(raw, "family.json"), family);
    await page.setInputFiles("#instance-file-input", path.resolve(__dirname, "../fixtures/family-reasoning.ttl"));
    await page.locator('[data-dataset="family-reasoning.ttl"]').waitFor();
    const fam = (await call("session")).active;
    const famArgs = { project: fam.project, dataset: fam.dataset, mode: "tbox_abox" };
    const findings = await resultOf(await call("run_reasoning", famArgs));
    assert.ok(findings.findings.some(f => f.kind === "type" && f.terms[1].endsWith("#Parent")), JSON.stringify(findings));
    assert.deepEqual((await call("reasoning_status", { project: fam.project, page: 1 })).findings, []);
    await resultOf(await call("run_reasoning", { ...tboxArgs, graphs: ["g1"] }));
    assert.deepEqual((await call("session")).active, fam);
    assert.equal((await call("reasoning_status", { project: fam.project })).run_id, findings.run_id);
    if (await page.locator("#command-panel").isVisible()) await page.click("#model-btn");
    }
    await page.locator("#model-btn").click();
    await page.locator("#panel-connections").click();
    assert.equal(await page.locator("#model-token").count(), 0, "the token is shown only when made");

    // Even a tab that inherits sessionStorage must explicitly take over.
    const other = await context.newPage();
    await other.addInitScript((id) => sessionStorage.setItem("semantic-loom:page", id), pageId);
    await other.goto(process.env.BASE_URL);
    assert.notEqual(await other.evaluate(() => window.__semanticLoom.pageId), pageId);
    await other.evaluate((raw) => window.__semanticLoom.open(raw, "other.json"), PROJECT);
    await other.locator("#model-btn").click();
    await other.locator("#panel-connections").click();
    await other.locator("#model-status", { hasText: "Another tab has the MCP connection." }).waitFor();
    await other.getByRole("button", { name: "Connect this page" }).click();
    await dialog.getByText("Another tab has the MCP connection.").waitFor();
    await dialog.getByRole("button", { name: "Close" }).click();
    await page.locator("#command-panel").getByText("Another tab has the MCP connection.").waitFor();
    assert.ok((await call("session")).tabs.some((tab) => tab.file === "other.json"));
    await page.locator("#panel-connections").click();
    await dialog.getByRole("button", { name: "Connect this page" }).click();
    await dialog.getByRole("button", { name: "Turn off" }).waitFor();
    await other.close();

    // Rotation invalidates the old token immediately and reveals the replacement once.
    await dialog.getByRole("button", { name: "New token" }).click();
    const newToken = await page.locator("#model-token").inputValue();
    assert.notEqual(newToken, token);
    assert.equal((await rpc("ping", {})).status, 401);
    assert.equal((await rpc("ping", {}, newToken)).status, 200);
    const saved = await page.evaluate(() => JSON.stringify([localStorage, sessionStorage, window.__semanticLoom.project]));
    assert.ok(!saved.includes(token) && !saved.includes(newToken), "tokens stay out of browser storage and projects");

    await dialog.getByRole("button", { name: "Turn off" }).click();
    await dialog.getByRole("button", { name: "Connect this page" }).waitFor();
    assert.equal((await rpc("ping", {}, newToken)).status, 401);
    await dialog.getByRole("button", { name: "Connect this page" }).click();
    await dialog.getByRole("button", { name: "Turn off" }).waitFor();
    assert.equal((await rpc("ping", {}, newToken)).status, 200);

    assert.deepEqual(errors, []);
    console.log("PASS mcp session: tool calls, proposal review, reload, tab takeover, rotation and turning access off");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
