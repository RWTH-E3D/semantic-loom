// Terms from projects currently open in the ontology editor, and TriG graph selection helpers.
"use strict";
(() => {
  const SHEETS = [
    ["classes", "class"], ["object_properties", "op"],
    ["data_properties", "dp"], ["annotation_properties", "ap"],
  ];
  const derivedNamespace = (iri) => /[#/:]$/.test(iri) ? iri : iri + "#";

  /** Prefix declarations in the same order as app.js knownPrefixes(). */
  function knownPrefixes(metadata, options) {
    const m = metadata || {};
    const ns = { ...(options && options.builtins || {}) };
    if (m.prefix) ns[m.prefix] = derivedNamespace(m.ontoIRI);
    for (const entry of [...(m.externalPrefixes || []), ...(m.prefixes || []), ...(m.importsOnto || [])]) {
      const i = entry.indexOf("=");
      if (i > 0 && !/^[A-Za-z][A-Za-z0-9+.-]*:\/\//.test(entry) && !/^urn:/i.test(entry))
        ns[entry.slice(0, i).trim()] = entry.slice(i + 1).trim();
    }
    if (m.defaultPrefix && m.ontoIRI && !Object.prototype.hasOwnProperty.call(ns, m.defaultPrefix))
      ns[m.defaultPrefix] = derivedNamespace(m.ontoIRI);
    return ns;
  }

  /** Resolve a CURIE, bracketed IRI, or bare IRI as app.js does. */
  function resolveIri(value, ns) {
    if (!value) return "";
    if (value.startsWith("<") && value.endsWith(">")) return value.slice(1, -1).trim();
    const i = value.indexOf(":");
    if (i > 0 && Object.prototype.hasOwnProperty.call(ns, value.slice(0, i))) {
      return ns[value.slice(0, i)] + value.slice(i + 1);
    }
    return value;
  }

  /** Use the consumer's longest matching namespace, like /api/imports. */
  function asCurie(iri, ns) {
    let best = "", prefix = "";
    for (const [p, namespace] of Object.entries(ns)) {
      if (namespace && iri.startsWith(namespace) && iri !== namespace &&
          (namespace.length > best.length || namespace.length === best.length && p > prefix)) {
        best = namespace;
        prefix = p;
      }
    }
    return best ? `${prefix}:${iri.slice(best.length)}` : iri;
  }

  /** First non-empty label from a string or list. */
  function firstLabel(value) {
    for (const item of Array.isArray(value) ? value.flat(Infinity) : [value]) {
      if (item != null && String(item).trim()) return String(item).trim();
    }
    return "";
  }

  /** Ontology and optional version IRI of a project. */
  function answersTo(project, options) {
    const m = project.metadata || {};
    const onto = m.ontoIRI || "";
    if (!onto) return [];
    const version = firstLabel(m.versionInfo);
    const versionIri = m.versionIRI || (version ? `${onto.replace(/[/#]+$/, "")}/${version}` : "");
    return versionIri && versionIri !== onto ? [onto, versionIri] : [onto];
  }

  /** Describe source terms using the consumer's prefixes. */
  function termsOfProject(sourceProject, consumerMetadata, options) {
    const sourceNs = knownPrefixes(sourceProject.metadata, options);
    const consumerNs = knownPrefixes(consumerMetadata, options);
    const terms = [];
    for (const [sheet, kind] of SHEETS) {
      for (const row of sourceProject[sheet] || []) {
        if (!row.id) continue;
        const label = firstLabel(row.label_en) || firstLabel(row.label) ||
          Object.keys(row).filter((key) => key.startsWith("label_")).map((key) => firstLabel(row[key])).find(Boolean) || "";
        const parents = (Array.isArray(row.parent) ? row.parent : [row.parent])
          .filter(Boolean).map((parent) => asCurie(resolveIri(parent, sourceNs), consumerNs)).sort();
        terms.push({ id: asCurie(resolveIri(row.id, sourceNs), consumerNs), kind, label, parents });
      }
    }
    return terms.sort((a, b) => a.kind < b.kind ? -1 : a.kind > b.kind ? 1 :
      a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
  }

  /** Walk open imports in breadth-first order, up to five levels. */
  function resolveOpenImports(activeDoc, openDocs, options) {
    const metadata = activeDoc.project.metadata;
    const consumerNs = knownPrefixes(metadata, options);
    const byIri = {};
    for (const [prefix, iri] of Object.entries(consumerNs)) byIri[iri] = prefix;
    const sources = new Map();
    for (const doc of openDocs) {
      if (doc === activeDoc || doc.docId === activeDoc.docId) continue;
      for (const iri of answersTo(doc.project, options)) if (!sources.has(iri)) sources.set(iri, doc);
    }
    const parse = (entry) => {
      const i = entry.indexOf("=");
      return i > 0 && !/^[A-Za-z][A-Za-z0-9+.-]*:\/\//.test(entry) && !/^urn:/i.test(entry)
        ? [entry.slice(0, i).trim(), entry.slice(i + 1).trim()] : ["", entry];
    };
    const queue = (metadata.importsOnto || []).map((entry) => {
      const [prefix, iri] = parse(entry);
      return { prefix, iri, via: null, depth: 1 };
    });
    const seen = new Set();
    const extraSeen = new Set();
    const entries = [], extraImports = [];
    for (let head = 0; head < queue.length; head++) {
      const { prefix, iri, via, depth } = queue[head];
      if (seen.has(iri)) continue;
      seen.add(iri);
      const doc = sources.get(iri);
      if (!doc) continue;
      entries.push({ iri, prefix: prefix || byIri[iri] || "", status: "open",
        source: `${doc.fileName || "Untitled"} (open in editor)`, via, message: "",
        terms: termsOfProject(doc.project, metadata, options), docId: doc.docId });
      const imports = doc.project.metadata.importsOnto || [];
      for (const entry of imports) {
        if (!extraSeen.has(entry)) { extraSeen.add(entry); extraImports.push(entry); }
        if (depth < 5) {
          const [nextPrefix, nextIri] = parse(entry);
          if (!seen.has(nextIri)) queue.push({ prefix: nextPrefix, iri: nextIri,
            via: doc.project.metadata.ontoIRI, depth: depth + 1 });
        }
      }
    }
    return { entries, extraImports };
  }

  window.OpenImports = { answersTo, termsOfProject, resolveOpenImports };

  // ---- TriG input (#68): the server splits a .trig file into its graphs,
  // the user picks some, and their union opens as a Turtle working copy.
  const COUNTS = ["ontology", "shapes", "instances", "total"];

  const isTrig = (name) => /\.trig$/i.test(String(name || ""));

  /** File name of the Turtle working copy made from a TriG file. */
  const turtleName = (name) => String(name || "graphs.trig").replace(/\.trig$/i, "") + ".ttl";

  /** Check a POST /api/trig preview and normalise its graph list. */
  function parseGraphs(data) {
    const graphs = data && Array.isArray(data.graphs) ? data.graphs : null;
    if (!graphs) throw new Error("The server did not list the graphs of this TriG file.");
    if (!graphs.length) throw new Error("This TriG file has no graphs.");
    return graphs.map((g, index) => {
      const out = { index, name: g && typeof g.name === "string" ? g.name : "" };
      for (const key of COUNTS) {
        const n = Number(g && g[key]);
        out[key] = Number.isFinite(n) && n >= 0 ? Math.floor(n) : 0;
      }
      return out;
    });
  }

  /** Row label of a graph: the default graph comes first and may have no name. */
  const graphLabel = (graph) => graph.name || (graph.index === 0 ? "Default graph" : `Graph ${graph.index + 1}`);

  /** Query string selecting graphs by their position, in file order. */
  function selectQuery(indices) {
    const list = [...new Set((indices || []).map(Number))].filter((i) => Number.isInteger(i) && i >= 0).sort((a, b) => a - b);
    if (!list.length) throw new Error("Select at least one graph.");
    return `select=${list.join(",")}`;
  }

  /** Check a POST /api/trig?select=… reply and return its Turtle. */
  function parseTurtle(data) {
    if (!data || typeof data.turtle !== "string") throw new Error("The server did not return Turtle for the selected graphs.");
    return data.turtle;
  }

  window.TrigImport = { isTrig, turtleName, parseGraphs, graphLabel, selectQuery, parseTurtle };
})();
