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

    // Each action is one undo step: undo removes Room102 with its location; the label stays.
    await page.locator("#undo-btn").click();
    await page.locator('.instance-subject[aria-label="https://example.org/building/id/Room102"]').waitFor({ state: "detached" });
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
