"use strict";
const assert = require("node:assert/strict");
const q = require("../../gui/graph-queries.js");
const base = { graphs: [{ id: "g0", name: "", triples: [] }], visible: ["g0"], write: "g0",
  prefixes: { ex: "https://example.org/" } };
const link = { s: "ex:a", p: "ex:links", o: "ex:b" };
const first = q.edit(base, [
  { op: "add", ...link },
  { op: "create_graph", name: "urn:one", id: "g1" },
  { op: "add", graph: "g1", ...link },
  { op: "add", graph: "g1", s: "ex:b", p: "ex:label", o: { value: "B", lang: "en" } },
]);
assert.equal(base.graphs.length, 1);
assert.deepEqual(q.read(first, { id: "ex:a" }).statements[0].graphs, ["g0","g1"]);
assert.equal(q.read(first, { graph: "g0" }).total, 1);
assert.equal(q.read(first, { iri: "ex:a", hops: 2, literals: true }, "neighbors").total, 2);
assert.equal(q.read(first, { query: "ex:label" }, "search").statements[0].o, '"B"@en');
assert.throws(() => q.edit(first, [{ op: "remove", ...link }]), /Specify graph/);
assert.throws(() => q.edit(first, [{ op: "delete_graph", graph: "g0" }]), /default/);
assert.throws(() => q.edit(first, [{ op: "move", graph: "g1", to: "g0", ...link }]), /already/);
assert.throws(() => q.read(first, { graphs: ["other"] }), /Unknown/);
const second = q.edit(first, [
  { op: "remove", graph: "g0", ...link },
  { op: "move", graph: "g1", to: "g0", ...link },
  { op: "rename_graph", graph: "g1", name: "urn:two" },
]);
assert.equal(q.graph(second, "g1").name, "urn:two");
assert.deepEqual(q.read(second, { id: "ex:a" }).statements[0].graphs, ["g0"]);
const last = q.edit({ ...second, write: "g1", visible: ["g1"] }, [{ op: "delete_graph", graph: "g1" }]);
assert.deepEqual(last.visible, ["g0"]);
assert.equal(last.write, "g0");
assert.equal(first.graphs[1].triples.length, 2);
