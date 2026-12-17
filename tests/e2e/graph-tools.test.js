"use strict";
// The model's graph tools on a real page, over MCP: search filters instances by
// type (subclasses included), has and lacks; neighbors returns a 1- or 2-step
// neighbourhood in one call, by direction and property, and stops at its limit.
// Env: BASE_URL, OUT_DIR.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const OUT = process.env.OUT_DIR;
fs.mkdirSync(OUT, { recursive: true });
const DATA = path.join(OUT, "building.ttl");
fs.writeFileSync(DATA, `@prefix ex: <https://example.org/building#> .
@prefix inst: <https://example.org/building/id/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
inst:Floor1 a ex:Storey ; rdfs:label "Ground floor" .
inst:Floor2 a ex:Storey .
inst:Room101 a ex:Room ; ex:area "20" ; ex:onStorey inst:Floor1 .
inst:Room102 a ex:Office ; ex:onStorey inst:Floor1 .
inst:Hall1 a ex:Space ; ex:onStorey inst:Floor1 ; ex:adjacentTo inst:Room101 .
inst:Room201 a ex:Room ; ex:area "30" ; ex:onStorey inst:Floor2 .
`);
const PROJECT = {
  metadata: { ontoIRI: "https://example.org/building", defaultPrefix: "ex", prefixes: ["ex=https://example.org/building#"] },
  classes: [{ id: "ex:Space" }, { id: "ex:Room", parent: ["ex:Space"] }, { id: "ex:Office", parent: ["ex:Room"] }, { id: "ex:Storey" }],
  object_properties: [{ id: "ex:onStorey" }, { id: "ex:adjacentTo" }],
  data_properties: [{ id: "ex:area" }],
};

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 760 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "building.json"), PROJECT);
    const chooser = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "Open", exact: true }).click();
    await page.getByRole("menuitem", { name: /^Open instance data/ }).click();
    await (await chooser).setFiles(DATA);
    await page.locator(".instance-subject").first().waitFor();

    await page.locator("#model-btn").click();
    await page.locator("#panel-connections").click();
    await page.getByRole("button", { name: "Make token" }).click();
    const url = await page.locator("#model-url").inputValue();
    const token = await page.locator("#model-token").inputValue();
    await page.getByRole("button", { name: "Connect this page" }).click();
    await page.getByRole("button", { name: "Turn off" }).waitFor();
    let rid = 0;
    const call = async (name, args = {}) => {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ jsonrpc: "2.0", id: ++rid, method: "tools/call", params: { name, arguments: args } }) });
      const body = await res.json();
      if (body.result.isError) return { error: body.result.content[0].text };
      return body.result.structuredContent;
    };
    const ids = (r) => r.matches.map((m) => m.id).sort();

    // search: by type, subclasses included, without a query.
    assert.deepEqual(ids(await call("search", { type: "ex:Room" })), ["inst:Room101", "inst:Room102", "inst:Room201"]);
    assert.deepEqual(ids(await call("search", { type: "Space" })), ["inst:Hall1", "inst:Room101", "inst:Room102", "inst:Room201"]);
    // has / lacks, with a type and a query.
    assert.deepEqual(ids(await call("search", { type: "ex:Room", lacks: ["ex:area"] })), ["inst:Room102"]);
    assert.deepEqual(ids(await call("search", { has: ["ex:area", "ex:onStorey"] })), ["inst:Room101", "inst:Room201"]);
    assert.deepEqual(ids(await call("search", { query: "20", type: "ex:Room" })), ["inst:Room201"]);
    assert.deepEqual(ids(await call("search", { lacks: ["a"] })), []);
    // Plain search is unchanged; a filter without instances in kinds is refused.
    assert.deepEqual(ids(await call("search", { query: "room", kinds: ["class"] })), ["ex:Room"]);
    assert.match((await call("search", { type: "ex:Room", kinds: ["class"] })).error, /filter instances/);
    assert.match((await call("search", {})).error, /Give a query/);

    // neighbors: one step both ways from Floor1.
    let n = await call("neighbors", { iri: "inst:Floor1" });
    assert.equal(n.root, "inst:Floor1");
    assert.deepEqual(n.nodes.map((x) => x.id).sort(), ["inst:Floor1", "inst:Hall1", "inst:Room101", "inst:Room102"]);
    assert.equal(n.edges.length, 3);
    assert.deepEqual(n.nodes.find((x) => x.id === "inst:Floor1").literals, [{ p: "rdfs:label", o: { value: "Ground floor" } }]);
    assert.equal(n.nodes.find((x) => x.id === "inst:Room101").literals, undefined, "literals only for the start node by default");
    // Two steps out from Room101 along onStorey only; then everything within two steps.
    n = await call("neighbors", { iri: "Room101", direction: "out", properties: ["ex:onStorey"], hops: 2 });
    assert.deepEqual(n.nodes.map((x) => [x.id, x.hops]), [["inst:Room101", 0], ["inst:Floor1", 1]]);
    n = await call("neighbors", { iri: "inst:Room101", hops: 2, literals: true });
    assert.deepEqual(n.nodes.map((x) => x.id).sort(), ["inst:Floor1", "inst:Hall1", "inst:Room101", "inst:Room102"]);
    assert.ok(n.edges.some((e) => e.s === "inst:Hall1" && e.p === "ex:adjacentTo" && e.o === "inst:Room101"));
    assert.deepEqual(n.nodes.find((x) => x.id === "inst:Room101").literals, [{ p: "ex:area", o: { value: "20" } }]);
    // The limit stops it and says so; bad arguments are named.
    n = await call("neighbors", { iri: "inst:Floor1", limit: 2 });
    assert.equal(n.nodes.length, 2);
    assert.equal(n.truncated, true);
    assert.match((await call("neighbors", { iri: "inst:Nope" })).error, /not in/);
    assert.match((await call("neighbors", { iri: "inst:Floor1", hops: 3 })).error, /hops is 1 or 2/);

    // kinds: sheet names and plurals are understood; an unknown kind is refused, not silently empty.
    assert.deepEqual(ids(await call("search", { query: "room", kinds: ["classes"] })), ["ex:Room"]);
    assert.match((await call("search", { query: "room", kinds: ["rooms"] })).error, /Unknown kind "rooms"\. Kinds: class,/);

    // The project's first shape: the proposal is checked (from no results), not failed for want of rules.
    let p = await call("propose", { instruction: "every room has an area", ops: [
      { op: "create", sheet: "node_shapes", id: "ex:RoomShape", fields: { targetClass: ["ex:Room"] }, action: "Room shape" },
      { op: "create", sheet: "property_shapes", fields: { shape: "ex:RoomShape", path: "ex:area", minCount: "1" }, action: "Room shape" }] });
    p = await call("proposal", { id: p.id, wait_seconds: 30 });
    assert.ok(!p.error, JSON.stringify(p));
    assert.equal(p.phase, "ready", JSON.stringify(p));
    assert.ok(JSON.stringify(p).includes("Room102"), `the new rule's results on the data are listed: ${JSON.stringify(p).slice(0, 400)}`);
    await call("discard", { id: p.id });

    assert.deepEqual(errors, []);
    console.log("PASS graph tools: search by type (with subclasses), has, lacks; neighbors by hops, direction, property, limit");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
