"use strict";
// Terms stay expanded in the store. A union row carries every contributing graph ID.
const GraphQueries = (() => {
  function graph(store, id) {
    const found = store.graphs.find(g => g.id === id);
    if (!found) throw new Error("Unknown graph " + id + ". Use list_graphs.");
    return found;
  }
  function scope(store, ids) {
    if (!Array.isArray(ids) || !ids.length) throw new Error("Choose at least one graph.");
    return [...new Set(ids)].map(id => graph(store, id));
  }
  function list(store) {
    return { graphs: store.graphs.map(g => ({ id: g.id, name: g.name, statements: g.triples.length })),
      visible: store.visible, write: store.write, prefixes: store.prefixes };
  }
  function expand(store, s) {
    if (typeof s !== "string" || !s) throw new Error("Expected an IRI or a blank node.");
    if (s === "a") return "http://www.w3.org/1999/02/22-rdf-syntax-ns#type";
    if (s.startsWith("<") && s.endsWith(">")) return s.slice(1, -1);
    const i = s.indexOf(":"), prefix = s.slice(0, i);
    if (i >= 0 && !s.includes("://") && Object.hasOwn(store.prefixes, prefix)) return store.prefixes[prefix] + s.slice(i + 1);
    const common = { rdf: "http://www.w3.org/1999/02/22-rdf-syntax-ns#", rdfs: "http://www.w3.org/2000/01/rdf-schema#",
      owl: "http://www.w3.org/2002/07/owl#", sh: "http://www.w3.org/ns/shacl#", xsd: "http://www.w3.org/2001/XMLSchema#" };
    return i > 0 && Object.hasOwn(common, prefix) ? common[prefix] + s.slice(i + 1) : s;
  }
  function object(store, o) {
    if (typeof o === "string") return expand(store, o);
    if (o?.lang && !/^[a-zA-Z]+(-[a-zA-Z0-9]+)*$/.test(o.lang)) throw new Error("Invalid literal language.");
    if (typeof o?.value !== "string" || (o.lang && o.datatype)) throw new Error("Invalid literal.");
    return JSON.stringify(o.value) + (o.lang ? "@" + o.lang : o.datatype ? "^^<" + expand(store, o.datatype) + ">" : "");
  }
  function read(store, args, mode = "read") {
    const groups = scope(store, args.graphs ?? (args.graph != null ? [args.graph] : store.visible));
    const rows = new Map();
    for (const g of groups) for (const t of g.triples) {
      const key = JSON.stringify(t);
      if (!rows.has(key)) rows.set(key, { s: t[0], p: t[1], o: t[2], graphs: [] });
      rows.get(key).graphs.push(g.id);
    }
    let all = [...rows.values()];
    const iri = v => expand(store, v);
    const ids = args.items?.map(x => iri(typeof x === "string" ? x : x.iri ?? x.id)) ?? (args.id ? [iri(args.id)] : []);
    if (ids.length) all = all.filter(t => ids.includes(t.s));
    if (mode === "rules") all = all.filter(t => t.p.startsWith("http://www.w3.org/ns/shacl#") || t.o.startsWith("http://www.w3.org/ns/shacl#"));
    if (mode === "neighbors") {
      const seen = new Set([iri(args.iri)]), found = new Set(), props = args.properties?.map(iri);
      const hops = args.hops ?? 1;
      if (![1,2].includes(hops)) throw new Error("Choose 1 or 2 hops.");
      for (let i = 0; i < hops; i++) {
        const previous = new Set(seen);
        for (const t of all) {
          if (props && !props.includes(t.p) || !args.literals && t.o.startsWith('"')) continue;
          if ((args.direction !== "in" && previous.has(t.s)) || (args.direction !== "out" && previous.has(t.o))) {
            found.add(t); seen.add(t.s); seen.add(t.o);
          }
        }
      }
      all = [...found];
    }
    if (args.query) {
      const q = iri(args.query).toLowerCase();
      all = all.filter(t => [t.s, t.p, t.o].some(x => x.toLowerCase().includes(q)));
    }
    const limit = args.limit ?? 100, page = args.page ?? 0;
    if (!Number.isInteger(limit) || limit < 1 || limit > 500 || !Number.isInteger(page) || page < 0) throw new Error("Invalid page or limit.");
    const statements = all.slice(page * limit, (page + 1) * limit);
    if (args.include_graph === false) for (const t of statements) delete t.graphs;
    return { page, total: all.length, statements };
  }
  function edit(source, ops) {
    const store = structuredClone(source);
    for (const x of ops) {
      if (x.op === "create_graph" || x.op === "rename_graph") {
        const name = expand(store, x.name);
        if (store.graphs.some(g => g.name === name)) throw new Error("Graph name already exists.");
        if (x.op === "create_graph") {
          const id = x.id ?? crypto.randomUUID();
          if (!/^[\w-]{1,100}$/.test(id) || typeof id !== "string" || store.graphs.some(g => g.id === id)) throw new Error("Invalid or duplicate graph ID.");
          store.graphs.push({ id, name, triples: [] });
          store.visible.push(id);
        } else {
          const g = graph(store, x.graph);
          if (!g.name) throw new Error("Cannot rename the default graph.");
          g.name = name;
        }
        continue;
      }
      if (!x.graph && store.graphs.length > 1) throw new Error("Specify graph for every write in a multi-graph project.");
      const g = graph(store, x.graph ?? store.graphs[0].id);
      if (x.op === "delete_graph") {
        if (!g.name) throw new Error("Cannot delete the default graph.");
        store.graphs.splice(store.graphs.indexOf(g), 1);
        store.visible = store.visible.filter(id => id !== g.id);
        if (!store.visible.length) store.visible.push(store.graphs[0].id);
        if (store.write === g.id) store.write = store.visible[0];
        continue;
      }
      if (!["add","remove","move"].includes(x.op)) throw new Error("Unsupported graph operation " + x.op);
      const t = [expand(store, x.s), expand(store, x.p), object(store, x.o)];
      const match = a => a.every((v, i) => v === t[i]);
      const i = g.triples.findIndex(match);
      if (x.op !== "add") {
        if (i < 0) throw new Error("Statement missing from " + g.id);
        g.triples.splice(i, 1);
      }
      if (x.op !== "remove") {
        const target = x.op === "move" ? graph(store, x.to) : g;
        if (target.triples.some(match)) throw new Error("Statement already exists in " + target.id);
        target.triples.push(t);
      }
    }
    return store;
  }
  return { list, read, edit, scope, graph };
})();
if (typeof module !== "undefined") module.exports = GraphQueries;
