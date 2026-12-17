"use strict";
// The model's tools on nested SHACL shapes (#55): a `_:` row is addressed by its
// id, rules shows what uses it, one action creates the members and sets the
// parent's `or`, and deleting the parent deletes its `_:` members.
// Env: BASE_URL.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");

const PROJECT = {
  metadata: { ontoIRI: "https://example.org/building", defaultPrefix: "ex", prefixes: ["ex=https://example.org/building#"] },
  classes: [{ id: "ex:Person" }, { id: "ex:Address" }],
  object_properties: [{ id: "ex:contact" }],
  node_shapes: [{ id: "ex:PersonShape", targetClass: ["ex:Person"] }],
};

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 760 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    await page.evaluate((raw) => window.__semanticLoom.load(raw), PROJECT);
    await page.locator("#model-btn").click();
    await page.locator("#panel-connections").click();
    await page.getByRole("button", { name: "Make token" }).click();
    const url = await page.locator("#model-url").inputValue();
    const token = await page.locator("#model-token").inputValue();
    await page.getByRole("button", { name: "Connect this page" }).click();
    await page.getByRole("button", { name: "Turn off" }).waitFor();
    await page.locator("#model-dialog").getByRole("button", { name: "Close", exact: true }).click();
    let rid = 0;
    const call = async (name, args = {}) => {
      const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ jsonrpc: "2.0", id: ++rid, method: "tools/call", params: { name, arguments: args } }) });
      const body = await res.json();
      if (body.result.isError) return { error: body.result.content[0].text };
      return body.result.structuredContent;
    };
    const project = () => page.evaluate(() => window.__semanticLoom.project);
    const apply = async (ops, instruction) => {
      let r = await call("propose", { instruction, ops });
      assert.ok(!r.error && !(r.errors || []).length, JSON.stringify(r));
      r = await call("proposal", { id: r.id, wait_seconds: 30 });
      assert.equal(r.phase, "ready", JSON.stringify(r));
      const done = call("proposal", { id: r.id, wait_seconds: 30, until: "decided" });
      await page.locator("#proposal-apply").click();
      assert.equal((await done).phase, "applied");
    };

    // One action: two anonymous node shapes, and a property shape whose `or` lists them.
    await apply([
      { op: "create", sheet: "node_shapes", id: "_:contact-or-1", fields: { datatype: "xsd:string", pattern: "@" }, action: "Allow an email or an address" },
      { op: "create", sheet: "node_shapes", id: "_:contact-or-2", fields: { class: ["ex:Address"] }, action: "Allow an email or an address" },
      { op: "create", sheet: "property_shapes", fields: { shape: "ex:PersonShape", path: "ex:contact", or: ["_:contact-or-1", "_:contact-or-2"] },
        action: "Allow an email or an address" }], "contact is an email or an address");
    let p = await project();
    assert.deepEqual(p.node_shapes.map((s) => s.id), ["ex:PersonShape", "_:contact-or-1", "_:contact-or-2"]);
    assert.deepEqual(p.property_shapes[0].or, ["_:contact-or-1", "_:contact-or-2"]);
    await page.locator("#undo-btn").click();
    assert.equal((await project()).node_shapes.length, 1, "one undo removes the whole action");
    await page.locator("#redo-btn").click();
    assert.equal((await project()).node_shapes.length, 3);

    // rules and read: the `_:` rows are addressed by id and say what uses them.
    const rules = await call("rules");
    const anon = rules.node_shapes.find((s) => s.id === "_:contact-or-2");
    assert.deepEqual(anon.usedBy, [{ sheet: "property_shapes", id: "ex:PersonShape|ex:contact", column: "or" }]);
    assert.equal(rules.node_shapes.find((s) => s.id === "ex:PersonShape").usedBy, undefined);
    const read = (await call("read", { items: [{ sheet: "node_shapes", id: "_:contact-or-1" }] })).items[0];
    assert.equal(read.id, "_:contact-or-1");
    assert.equal(read.fields.pattern, "@");
    assert.equal(read.usedBy[0].column, "or");

    // set an anonymous row by its id, and a third member through the parent's `or`.
    await apply([{ op: "set", sheet: "node_shapes", id: "_:contact-or-1", field: "pattern", from: "@", to: "@.+", action: "Stricter email" }], "stricter email");
    assert.equal((await project()).node_shapes[1].pattern, "@.+");
    await apply([
      { op: "create", sheet: "node_shapes", id: "_:contact-or-3", fields: { nodeKind: "sh:IRI" }, action: "Allow an IRI" },
      { op: "set", sheet: "property_shapes", id: "ex:PersonShape|ex:contact", field: "or", from: ["_:contact-or-1", "_:contact-or-2"],
        to: ["_:contact-or-1", "_:contact-or-2", "_:contact-or-3"], action: "Allow an IRI" }], "also an IRI");
    assert.equal((await project()).property_shapes[0].or.length, 3);

    // Deleting a member also removes its reference; deleting the parent removes the rest.
    await apply([{ op: "delete", sheet: "node_shapes", id: "_:contact-or-3", action: "Drop the IRI" }], "drop the IRI");
    p = await project();
    assert.deepEqual(p.property_shapes[0].or, ["_:contact-or-1", "_:contact-or-2"]);
    await apply([{ op: "delete", sheet: "property_shapes", id: "ex:PersonShape|ex:contact", action: "Drop the contact rule" }], "drop the rule");
    p = await project();
    assert.deepEqual(p.node_shapes.map((s) => s.id), ["ex:PersonShape"]);
    assert.equal(p.property_shapes.length, 0);

    // A named node shape holding an anonymous one through `not`: deleting it deletes the member too.
    await apply([
      { op: "create", sheet: "node_shapes", id: "_:not-1", fields: { class: ["ex:Address"] }, action: "Not an address" },
      { op: "set", sheet: "node_shapes", id: "ex:PersonShape", field: "not", from: "", to: "_:not-1", action: "Not an address" }], "not an address");
    assert.equal((await project()).node_shapes[0].not, "_:not-1");
    await apply([{ op: "delete", sheet: "node_shapes", id: "ex:PersonShape", action: "Drop the shape" }], "drop it");
    assert.deepEqual((await project()).node_shapes, []);

    assert.deepEqual(errors, []);
    console.log("PASS nested shapes tools: create _: rows with the parent's or, rules usedBy, set, delete cascade");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
