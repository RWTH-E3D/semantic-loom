"use strict";
// Issue #55: edit nested shapes and check their references using project JSON.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");

const valueId = "_:contact-or-1";
const propertyId = "_:contact-or-2";
const nestedId = "_:contact-or-1-not-1";
const fixture = {
  format: "semantic-loom/1",
  metadata: { ontoIRI: "https://example.org/people", defaultPrefix: "ex", prefixes: ["ex=https://example.org/people#"] },
  classes: [{ id: "ex:Person" }],
  node_shapes: [
    { id: "ex:PersonShape", targetClass: ["ex:Person"], and: ["ex:NamedShape"] },
    { id: valueId, datatype: "xsd:string", pattern: "@", not: nestedId },
    { id: nestedId, hasValue: '"unknown"' },
    { id: "ex:NamedShape", nodeKind: "sh:IRI" },
  ],
  property_shapes: [
    { shape: "ex:PersonShape", path: "ex:contact", or: `${valueId}; ${propertyId}` },
    { id: propertyId, path: "ex:street", minCount: "1" },
    { id: "ex:NameShape", path: "ex:name", targetClass: ["ex:Person"] },
  ],
};

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);
    const project = () => page.evaluate(() => window.__semanticLoom.project);
    const lint = () => page.evaluate(() => window.__semanticLoom.lint());
    const load = (p) => page.evaluate((pr) => window.__semanticLoom.load(pr), p);
    const inspector = page.locator(".inspector");
    const person = page.getByRole("region", { name: "Node shape ex:PersonShape" });
    const contact = person.locator("tbody tr", { hasText: "ex:contact" });
    const logic = (name) => inspector.getByRole("group", { name, exact: true });
    const breadcrumb = inspector.getByRole("navigation", { name: "Shape breadcrumb" });
    const add = async (label, kind, value) => {
      await logic(label).getByRole("button", { name: "+ Add", exact: true }).click();
      const dialog = page.getByRole("dialog", { name: `Add to ${label}` });
      await dialog.getByLabel("Condition").selectOption(kind);
      if (kind === "property") await dialog.getByLabel("Path").fill(value);
      if (kind === "existing") await dialog.getByLabel("Node shape").selectOption(value);
      await dialog.getByRole("button", { name: "Add", exact: true }).click();
    };

    await load(fixture);
    await page.click("#view-shapes");
    const original = await project();
    assert.deepEqual(original.property_shapes[0].or, [valueId, propertyId]);
    assert.equal(original.node_shapes[1].not, nestedId);
    assert.deepEqual(await lint(), []);

    // The generator builds the _: rows and pySHACL runs the logic: a contact is an e-mail other than
    // "unknown" or a node with a street. ex:NamedShape (sh:and) asks every person to be an IRI.
    const API = { "X-Semantic-Loom": "1", "Content-Type": "application/json" };
    const post = (endpoint, body) => page.evaluate(async ([e, b, h]) =>
      (await fetch(e, { method: "POST", headers: h, body: JSON.stringify(b) })).json(), [endpoint, body, API]);
    assert.ok((await post("api/validate", original)).ok);
    const data = `@prefix ex: <https://example.org/people#> .
      ex:ann a ex:Person ; ex:contact "ann@example.org" .
      ex:bob a ex:Person ; ex:contact [ ex:street "Main St" ] .
      ex:cid a ex:Person ; ex:contact "unknown" .
      ex:dan a ex:Person ; ex:contact "no address" .`;
    const shacl = await post("api/validate-shacl", { project: original, data, format: "ttl", includeOntology: false });
    assert.deepEqual(shacl.results.map((r) => [r.focusNode, r.constraint]).sort(), [["ex:cid", "Or"], ["ex:dan", "Or"]],
      JSON.stringify(shacl));
    assert.equal(await page.locator(".shape-card").count(), 2);
    assert.match(await person.innerText(), /All of \(1\)/);
    assert.match(await contact.innerText(), /Any of \(2\)/);
    assert.doesNotMatch(await page.locator("#term-lists").innerText(), /_:|ex:street/);
    assert.deepEqual(await page.locator("#dl-nodeshapes option").evaluateAll((options) => options.map((o) => o.value)),
      ["ex:PersonShape", "ex:NamedShape"]);
    assert.deepEqual(await page.locator(".shared-row .mono").first().innerText(), "ex:NameShape");
    assert.equal(await page.locator(".shared-row").count(), 1);
    await person.getByRole("button", { name: "Reuse a shared shape…" }).click();
    assert.deepEqual(await page.locator("#reuse-id option").evaluateAll((options) => options.map((o) => o.value)), ["ex:NameShape"]);
    await page.getByRole("button", { name: "Cancel", exact: true }).click();

    await contact.click();
    const anyOf = logic("Any of");
    assert.deepEqual(await anyOf.locator(".logic-member > span").allTextContents(), ["xsd:string · matches @ · Not", "ex:street · 1..*"]);
    await anyOf.getByRole("button", { name: "Open", exact: true }).nth(1).click();
    assert.equal(await inspector.locator(".insp-title").innerText(), "ex:street");
    assert.match(await breadcrumb.innerText(), /ex:PersonShape\s*›\s*ex:contact\s*›\s*any of\s*›\s*2/);
    await breadcrumb.getByRole("button", { name: "ex:contact" }).click();
    await anyOf.getByRole("button", { name: "Open", exact: true }).first().click();
    assert.equal(await inspector.locator(".insp-title").innerText(), valueId);
    await logic("Not").getByRole("button", { name: "Open", exact: true }).click();
    assert.match(await breadcrumb.innerText(), /ex:PersonShape\s*›\s*ex:contact\s*›\s*any of\s*›\s*1\s*›\s*not\s*›\s*1/);
    await breadcrumb.getByRole("button", { name: "ex:contact" }).click();

    await add("Any of", "value");
    assert.deepEqual((await project()).property_shapes[0].or, [valueId, propertyId, "_:contact-or-3"]);
    await anyOf.getByRole("button", { name: "Remove _:contact-or-3", exact: true }).click();
    assert.deepEqual((await project()).node_shapes, original.node_shapes);
    await add("Exactly one of", "property", "ex:address");
    let p = await project();
    assert.deepEqual(p.property_shapes[0].xone, ["_:contact-xone-1"]);
    assert.deepEqual([p.property_shapes.at(-1).id, p.property_shapes.at(-1).shape, p.property_shapes.at(-1).path],
      ["_:contact-xone-1", "", "ex:address"]);
    await add("All of", "existing", "ex:NamedShape");
    await add("Not", "existing", "ex:NamedShape");
    await add("Any of", "existing", "ex:NamedShape");
    await add("Exactly one of", "existing", "ex:NamedShape");
    await logic("Not").getByRole("button", { name: "Open", exact: true }).click();
    assert.match(await breadcrumb.innerText(), /ex:contact\s*›\s*not\s*›\s*1/);
    const id = inspector.locator('[data-f="id"]');
    await id.fill("ex:RenamedShape");
    await id.press("Enter");
    p = await project();
    assert.deepEqual(p.node_shapes[0].and, ["ex:RenamedShape"]);
    assert.deepEqual([p.property_shapes[0].or.at(-1), p.property_shapes[0].and[0], p.property_shapes[0].xone.at(-1), p.property_shapes[0].not],
      ["ex:RenamedShape", "ex:RenamedShape", "ex:RenamedShape", "ex:RenamedShape"]);
    await breadcrumb.getByRole("button", { name: "ex:contact" }).click();
    await logic("Not").getByRole("button", { name: "Remove ex:RenamedShape", exact: true }).click();
    assert.equal((await project()).property_shapes[0].not, "");
    assert.equal((await project()).node_shapes.at(-1).id, "ex:RenamedShape");
    assert.deepEqual(await lint(), []);

    // Both tree edits are atomic, including the value condition's nested Not.
    await load(original);
    await page.click("#view-shapes");
    await contact.click();
    await anyOf.getByRole("button", { name: `Remove ${valueId}`, exact: true }).click();
    p = await project();
    assert.deepEqual(p.property_shapes[0].or, [propertyId]);
    assert.deepEqual(p.node_shapes.map((n) => n.id), ["ex:PersonShape", "ex:NamedShape"]);
    await page.keyboard.press("Control+z");
    assert.deepEqual(await project(), original);
    await person.locator(".shape-card-head").click();
    await inspector.getByRole("button", { name: "Delete node shape", exact: true }).click();
    p = await project();
    assert.deepEqual(p.node_shapes.map((n) => n.id), ["ex:NamedShape"]);
    assert.deepEqual(p.property_shapes.map((ps) => ps.id), ["ex:NameShape"]);
    await page.keyboard.press("Control+z");
    assert.deepEqual(await project(), original);

    // A qualified value shape and sh:node can each own an anonymous member.
    const referenced = structuredClone(original);
    referenced.node_shapes.push({ id: "_:node-member" }, { id: "_:qualified-member" });
    referenced.property_shapes[1].node = ["_:node-member"];
    referenced.property_shapes[1].qualifiedValueShape = "_:qualified-member";
    referenced.property_shapes[1].qualifiedMinCount = "1";
    await load(referenced);
    assert.deepEqual(await lint(), []);
    await page.click("#view-shapes");
    await contact.click();
    await anyOf.getByRole("button", { name: "Open", exact: true }).nth(1).click();
    await inspector.getByRole("button", { name: "Open qualified value shape" }).click();
    assert.equal(await inspector.locator(".insp-title").innerText(), "_:qualified-member");
    await breadcrumb.getByRole("button", { name: "2", exact: true }).click();
    await inspector.getByRole("button", { name: "Delete constraint", exact: true }).click();
    assert.deepEqual((await project()).node_shapes, original.node_shapes);
    assert.deepEqual((await project()).property_shapes[0].or, [valueId]);
    await page.keyboard.press("Control+z");
    assert.deepEqual((await project()).node_shapes.slice(-2).map((n) => n.id), ["_:node-member", "_:qualified-member"]);

    // Owner, property, node, qualified shape and logical edges can all take part in a cycle.
    const invalid = structuredClone(original);
    invalid.node_shapes[0].property = ["ex:BridgeShape"];
    invalid.node_shapes[1].minCount = 0;
    invalid.node_shapes[1].targetClass = ["ex:Person"];
    invalid.node_shapes[2].node = ["ex:PersonShape"];
    invalid.property_shapes[0].or.push(valueId);
    invalid.property_shapes[1].xone = ["_:missing"];
    invalid.property_shapes.push({ id: "ex:BridgeShape", path: "ex:bridge", qualifiedValueShape: "ex:NamedShape", qualifiedMinCount: "1" });
    invalid.node_shapes[3].node = ["ex:PersonShape"];
    invalid.node_shapes.push({ id: "_:unused" });
    await load(invalid);
    const problems = await lint();
    const report = (sev, message) => assert.ok(problems.some((p) => p.sev === sev && message.test(p.msg)), JSON.stringify(problems));
    report("error", /^_:contact-or-1: .*cannot have targets/);
    report("error", /^_:contact-or-1: .*used 2 times/);
    report("error", /^_:contact-or-1: minCount is not allowed/);
    report("error", /^_:contact-or-2: xone _:missing is not a shape/);
    report("error", /cycle: ex:PersonShape → ex:PersonShape › ex:contact → _:contact-or-1 → _:contact-or-1-not-1 → ex:PersonShape/);
    report("error", /cycle: ex:PersonShape → ex:BridgeShape → ex:NamedShape → ex:PersonShape/);
    report("warning", /^_:unused: .*checks nothing/);
    assert.ok(!problems.some((p) => p.sev === "warning" && p.msg.startsWith(propertyId)));
    assert.deepEqual(errors, []);
    console.log("PASS  nested SHACL shapes view");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
