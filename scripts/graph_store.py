"""A TriG dataset as a JSON graph store the editor can show and change (#74).

Store shape, shared with the GUI::

    {"graphs": [{"id": "g0", "name": "", "triples": [[s, p, o], ...]}, ...],
     "prefixes": {prefix: namespace}, "visible": ["g0"], "write": "g0"}

``g0`` is always the default graph, named ``""``; other names are an absolute IRI
or ``_:label``. A subject, predicate or resource object is an absolute IRI or
``_:label``, without angle brackets. A literal object is its full N3 form,
starting with a double quote, with an absolute datatype IRI:
``"1.50"^^<http://www.w3.org/2001/XMLSchema#decimal>``, ``"Hall"@en``, ``"x"``.

Blank node labels are scoped to the whole store, as in TriG: one label in two
graphs is one node. Every function takes the already loaded generator module
``gen`` and is pure: a store passed in is never changed.
"""

from __future__ import annotations

import copy
import re
from collections import defaultdict
from io import BytesIO

from rdflib import BNode, Dataset, Graph, Literal, URIRef
from rdflib.namespace import RDF, SH
from rdflib.plugins.serializers.trig import TrigSerializer
from rdflib.plugins.stores.memory import Memory

DEFAULT_ID = "g0"
_LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"(?:@([A-Za-z]+(?:-[A-Za-z0-9]+)*)|\^\^<([^<>"{}|^`\\\s]*)>)?',
                      re.DOTALL)
_ESCAPES = {"t": "\t", "b": "\b", "n": "\n", "r": "\r", "f": "\f", '"': '"', "'": "'", "\\": "\\"}
_WRITE_ESCAPES = str.maketrans({"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t",
                                "\b": "\\b", "\f": "\\f"})
_ESCAPE = re.compile(r"\\(?:u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|(.))", re.DOTALL)


# ---- terms ----

def term_text(term) -> str:
    """A term as the store writes it."""
    if isinstance(term, Literal):
        text = '"' + str(term).translate(_WRITE_ESCAPES) + '"'
        if term.language:
            return f"{text}@{term.language}"
        return f"{text}^^<{term.datatype}>" if term.datatype else text
    if isinstance(term, BNode):
        return f"_:{term}"
    return str(term)


def _unescape(match: re.Match) -> str:
    code = match[1] or match[2]
    if code:
        return chr(int(code, 16))
    if match[3] not in _ESCAPES:
        raise ValueError(f"Unknown escape \\{match[3]} in a literal")
    return _ESCAPES[match[3]]


def text_term(text, position: str = "object"):
    """The RDF term a store string stands for; literals keep their lexical form."""
    if not isinstance(text, str) or not text:
        raise ValueError(f"A {position} must be a non-empty string, not {text!r}")
    if text.startswith('"'):
        if position != "object":
            raise ValueError(f"A literal can only be an object, not a {position}: {text}")
        match = _LITERAL.fullmatch(text)
        if not match:
            raise ValueError(f"Not a literal in N3 form: {text}")
        lexical = _ESCAPE.sub(_unescape, match[1])
        datatype = text_term(match[3], "predicate") if match[3] is not None else None
        return Literal(lexical, lang=match[2], datatype=datatype, normalize=False)
    if text.startswith("_:"):
        if position == "predicate" or not re.fullmatch(r"_:[\w\u00C0-\uFFFF][\w.\-\u00B7-\uFFFF]*", text) or text.endswith("."):
            raise ValueError(f"Not a valid {position}: {text}")
        return BNode(text[2:])
    if not re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", text) or re.search(r"[\s\x00-\x1f]", text) or any(c in text for c in '<>" {}|\\^`'):
        raise ValueError(f"A {position} must be an absolute IRI or _:label, not {text!r}")
    return URIRef(text)


def _triples(graph_entry: dict) -> list[tuple]:
    triples = graph_entry.get("triples")
    if not isinstance(triples, list):
        raise ValueError(f"Graph {graph_entry.get('id')!r} needs a list of triples")
    result = []
    for triple in triples:
        if not isinstance(triple, (list, tuple)) or len(triple) != 3:
            raise ValueError(f"A triple must be [subject, predicate, object], not {triple!r}")
        s, p, o = (text_term(t, pos) for t, pos in zip(triple, ("subject", "predicate", "object")))
        result.append((s, p, o))
    return result


def _graphs(store: dict) -> dict[str, dict]:
    graphs = store.get("graphs") if isinstance(store, dict) else None
    if not isinstance(graphs, list) or not graphs:
        raise ValueError("The store needs a non-empty list of graphs")
    by_id = {}
    for entry in graphs:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise ValueError("Every graph needs an id")
        if entry["id"] in by_id:
            raise ValueError(f"Graph id {entry['id']!r} is used twice")
        by_id[entry["id"]] = entry
    if graphs[0]["id"] != DEFAULT_ID or graphs[0].get("name", "") != "":
        raise ValueError("The first graph must be the default graph g0, named \"\"")
    names = [text_term(entry.get("name"), "graph name") for entry in graphs[1:]]
    if len(set(names)) != len(names):
        raise ValueError("Duplicate named graph")
    return by_id


def _select(store: dict, ids) -> list[dict]:
    by_id = _graphs(store)
    if not isinstance(ids, (list, tuple)):
        raise ValueError("Graph ids must be a list")
    for graph_id in ids:
        if graph_id not in by_id:
            raise ValueError(f"There is no graph {graph_id!r}")
    return [by_id[graph_id] for graph_id in dict.fromkeys(ids)]


def _bind(graph: Graph, prefixes: dict) -> None:
    for prefix, namespace in (prefixes or {}).items():
        graph.bind(prefix, namespace, override=True, replace=True)


# ---- parse ----

def parse(gen, data, indices=None) -> dict:
    """A store of the selected graphs of a TriG document; all graphs when ``indices`` is None.

    The default graph is always ``g0``, empty when not selected. Graph ``n`` of the
    document keeps the id ``g<n>``. Blank nodes keep their source labels; unlabelled
    ones get ``b1``, ``b2``, ... in order of appearance, so the same bytes give the
    same store.
    """
    text = data.decode("utf-8-sig") if isinstance(data, bytes) else data
    dataset = Dataset()
    order: dict = {}

    class Sink(gen._TrigSink):  # records statements in source order: the store iterates sets
        def makeStatement(self, quadruple, why=None):
            super().makeStatement(quadruple, why)
            _, predicate, subject, obj = quadruple
            predicate = RDF.type if isinstance(predicate, tuple) else predicate
            order.setdefault((subject, predicate, obj), len(order))

    sink = Sink(dataset)
    parser = gen._TrigParser(sink, baseURI="https://example.invalid/", turtle=True)
    try:
        parser.loadBuf(text)
    except Exception:
        gen.parse_trig(text)  # the same parser: raises the generator's ValueError
        raise ValueError("Could not parse TriG")
    labels = {node: label for label, node in parser._anonymousNodes.items()}
    taken = set(labels.values())
    counters = {"g": 0, "b": 0}

    def label(node: BNode, stem: str) -> str:
        if node not in labels:
            counters[stem] += 1
            while f"{stem}{counters[stem]}" in taken:
                counters[stem] += 1
            labels[node] = f"{stem}{counters[stem]}"
            taken.add(labels[node])
        return labels[node]

    names = [""]
    for identifier in sink.contexts:  # blank graph names as parse_trig names them
        names.append(f"_:{label(identifier, 'g')}" if isinstance(identifier, BNode) else str(identifier))
    keys = [sink.graph.identifier, *(graph.identifier for graph in sink.contexts.values())]
    if indices is None:
        indices = range(len(keys))
    indices = list(indices)
    if not indices:
        raise ValueError("Select at least one graph")
    for index in indices:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(keys):
            raise ValueError(f"There is no graph {index!r}: the dataset has {len(keys)} graphs")
    chosen = sorted(set(indices) | {0})

    def show(term) -> str:
        return f"_:{label(term, 'b')}" if isinstance(term, BNode) else term_text(term)

    graphs = []
    for index in chosen:
        found = sorted(dataset.graph(keys[index]), key=lambda t: order.get(t, len(order)))
        triples = [] if index not in indices else [[show(t) for t in triple] for triple in found]
        graphs.append({"id": f"g{index}", "name": names[index], "triples": triples})
    visible = [f"g{index}" for index in chosen if index in indices]
    write = next((graph_id for graph_id in visible if graph_id != DEFAULT_ID), visible[0])
    return {"graphs": graphs, "prefixes": {str(p): str(n) for p, n in sink.prefixes.items()},
            "visible": visible, "write": write}


# ---- serialize and project ----

def project(gen, store: dict, ids, *, check_hidden=False) -> Graph:
    """The union of the graphs ``ids``, with the store's prefixes, as the editor shows it."""
    union = Graph()
    _bind(union, store.get("prefixes"))
    for entry in _select(store, ids):
        for triple in _triples(entry):
            union.add(triple)
    if check_hidden:
        visible = set(ids)
        for entry in store["graphs"]:
            if entry["id"] not in visible:
                _triples(entry)
    return union


def add_graph(store: dict, target: str, source: Graph, prefixes: dict) -> dict:
    """Add an RDF union to one destination, with fresh document-scoped blank nodes."""
    result = copy.deepcopy(store)
    dest = _select(result, [target])[0]
    existing = {tuple(t) for t in dest["triples"]}
    taken = {term for g in result["graphs"] for t in g["triples"] for term in t if term.startswith("_:")}
    taken.update(g["name"] for g in result["graphs"])
    labels = {}
    counter = 0

    def show(term):
        nonlocal counter
        if not isinstance(term, BNode):
            return term_text(term)
        if term not in labels:
            counter += 1
            while f"_:import{counter}" in taken:
                counter += 1
            labels[term] = f"_:import{counter}"
        return labels[term]

    for triple in source:
        row = tuple(map(show, triple))
        if row not in existing:
            dest["triples"].append(list(row))
    result["prefixes"] = {**prefixes, **result["prefixes"]}
    if target not in result["visible"]:
        result["visible"].append(target)
    result["write"] = target
    return result


def _trig_serializer(gen) -> type:
    """TriG that keeps lexical forms, labels blank nodes shared between graphs and writes empty graphs."""

    class StoreTrigSerializer(TrigSerializer, gen._LexicalTurtleSerializer):
        def preprocess(self) -> None:
            graphs = defaultdict(set)
            for context in self.contexts:
                self.store = context
                if len(context):
                    self.get_pname(context.identifier, False)
                self._subjects = {}
                for triple in context:
                    self.preprocessTriple(triple)
                    for node in triple:
                        if isinstance(node, BNode):
                            graphs[node].add(context.identifier)
                self._contexts[context] = ([], self._subjects)
            for node, names in graphs.items():
                if len(names) > 1:
                    self._references[node] += 2
            for context, (_, subjects) in self._contexts.items():
                self.store, self._subjects = context, subjects
                self._contexts[context] = (self.orderSubjects(), subjects)

        def serialize(self, stream, base=None, encoding=None, spacious=None, **kwargs) -> None:
            self.reset()
            self.stream = stream
            self.preprocess()
            self.startDocument()
            for context, (ordered, subjects) in self._contexts.items():
                default = context.identifier == self.default_context
                if default and not ordered:
                    continue
                self._serialized, self.store, self._subjects = {}, context, subjects
                if default:
                    self.write("\n{")
                elif isinstance(context.identifier, BNode):
                    self.write(f"\n{context.identifier.n3()} {{")
                else:
                    self.write(f"\n{self.get_pname(context.identifier, False) or context.identifier.n3()} {{")
                self.depth += 1
                for subject in ordered:
                    if not self.isDone(subject) and self.statement(subject):
                        self.write("\n")
                self.depth -= 1
                self.write("}\n")
            self.endDocument()
            stream.write(b"\n")

    return StoreTrigSerializer


def serialize(gen, store: dict, ids, fmt: str = "trig") -> str:
    """The graphs ``ids`` as TriG, keeping names, empty graphs and shared blank nodes; or their union as Turtle."""
    if fmt == "turtle":
        return gen.serialize_turtle(project(gen, store, ids), lexical=True)
    if fmt != "trig":
        raise ValueError(f"Unknown format {fmt!r}: use trig or turtle")
    selected = _select(store, ids)
    memory = Memory()
    default_key = BNode()  # private: never a name a user can write
    contexts = []
    for entry in selected:
        name = entry.get("name", "")
        if entry["id"] == DEFAULT_ID:
            key = default_key
        else:
            key = text_term(name, "graph name") if isinstance(name, str) and name else None
            if key is None or isinstance(key, Literal):
                raise ValueError(f"Graph {entry['id']!r} needs an IRI or _:label name")
        graph = Graph(store=memory, identifier=key, bind_namespaces="none")
        for triple in _triples(entry):
            graph.add(triple)
        contexts.append(graph)
    first = contexts[0] if contexts else Graph(store=memory, identifier=default_key, bind_namespaces="none")
    _bind(first, store.get("prefixes"))
    serializer = _trig_serializer(gen)(first)
    serializer.contexts, serializer.default_context = contexts, default_key
    stream = BytesIO()
    serializer.serialize(stream)
    return stream.getvalue().decode("utf-8")


# ---- validate ----

SEVERITY_ORDER = {"Violation": 0, "Warning": 1, "Info": 2}


def validate(gen, store: dict, data_ids, shape_ids) -> dict:
    """Validate the union of ``data_ids`` against the shapes in ``shape_ids`` with pySHACL, offline.

    Results name terms as the store writes them; a complex path is written as the
    shapes path column writes it.
    """
    if not shape_ids:
        raise ValueError("Select at least one shapes graph")
    data, shapes = project(gen, store, data_ids), project(gen, store, shape_ids)
    if not any(shapes.subjects(RDF.type, SH.NodeShape)) and not any(shapes.subjects(RDF.type, SH.PropertyShape)) \
            and not any(shapes.subject_objects(SH.path)):
        raise ValueError("The selected shapes graphs have no SHACL shapes")
    try:
        from pyshacl import validate as shacl_validate
    except ImportError as error:
        raise RuntimeError("SHACL validation needs pySHACL: `pip install pyshacl`") from error
    conforms, report, _ = shacl_validate(
        data, shacl_graph=shapes, inference="none", abort_on_first=False, meta_shacl=False,
        advanced=False, do_owl_imports=False, allow_imports=False)

    def show(term) -> str:
        return "" if term is None else term_text(term)

    def path(term) -> str:
        if not isinstance(term, BNode):
            return show(term)
        try:
            return gen.path_text(report, term, lambda t: f"<{t}>" if isinstance(t, URIRef) else show(t))[0]
        except ValueError:
            return show(term)

    results = []
    for result in report.subjects(RDF.type, SH.ValidationResult):
        severity = report.value(result, SH.resultSeverity)
        component = show(report.value(result, SH.sourceConstraintComponent))
        messages = sorted(str(m) for m in report.objects(result, SH.resultMessage))
        results.append({
            "severity": str(severity).rsplit("#", 1)[-1] if severity else "Violation",
            "focusNode": show(report.value(result, SH.focusNode)),
            "path": path(report.value(result, SH.resultPath)),
            "value": show(report.value(result, SH.value)),
            "message": messages[0] if messages else "",
            "constraint": component.rsplit("#", 1)[-1].removesuffix("ConstraintComponent"),
            "shape": show(report.value(result, SH.sourceShape)),
        })
    results.sort(key=lambda r: (SEVERITY_ORDER.get(r["severity"], 3), r["focusNode"], r["path"],
                                r["constraint"], r["value"]))
    counts = {name: sum(r["severity"] == name for r in results) for name in SEVERITY_ORDER}
    return {"conforms": bool(conforms), "results": results, "total": len(results), "counts": counts,
            "dataTriples": len(data)}


# ---- diff ----

def _signature(graph: Graph, node: BNode) -> tuple:
    """A blank node's statements with no other blank node in them, to recognise it after a reparse."""
    out = sorted((p, o) for p, o in graph.predicate_objects(node) if not isinstance(o, BNode))
    into = sorted((s, p) for s, p in graph.subject_predicates(node) if not isinstance(s, BNode))
    return tuple(out), tuple(into)


def _align(before: Graph, after: Graph) -> dict:
    """Map blank nodes of ``after`` to those of ``before`` when the editor relabelled them all.

    Only when the two graphs share no blank node: each new node maps to the old node
    with the same statements, if exactly one has them. Unmatched nodes stay new.
    """
    old = {t for triple in before for t in triple if isinstance(t, BNode)}
    new = {t for triple in after for t in triple if isinstance(t, BNode)}
    if not old or not new or old & new:
        return {}
    by_signature = defaultdict(list)
    for node in old:
        by_signature[_signature(before, node)].append(node)
    mapping, used = {}, set()
    for node in new:
        candidates = by_signature.get(_signature(after, node), [])
        if len(candidates) == 1 and candidates[0] not in used:
            mapping[node] = candidates[0]
            used.add(candidates[0])
    return mapping


def diff(gen, store: dict, before: Graph, after: Graph, write: str) -> dict:
    """The store with the editor's change from ``before`` to ``after`` applied to graph ``write``.

    Statements removed in the editor are deleted from the write graph only; added ones
    are added there. Every other graph stays as it is. An edit that the write graph
    alone cannot make is rejected with ValueError: removing a statement that is not
    in the write graph, or that another visible graph would still show.
    Blank nodes match by label; when the editor relabelled every blank node, they
    are matched by their statements where that is unambiguous.
    """
    by_id = _graphs(store)
    if write not in by_id:
        raise ValueError(f"There is no graph {write!r} to write to")
    mapping = _align(before, after)
    after_triples = {tuple(mapping.get(t, t) for t in triple) for triple in after}
    before_triples = set(before)
    removed, added = before_triples - after_triples, after_triples - before_triples
    if not removed and not added:
        return copy.deepcopy(store)
    others = [graph_id for graph_id in store.get("visible", []) if graph_id in by_id and graph_id != write]
    elsewhere = {graph_id: set(_triples(by_id[graph_id])) for graph_id in others}
    target = _triples(by_id[write])
    present = set(target)
    problems = []
    for triple in sorted(removed, key=lambda t: [term_text(x) for x in t]):
        shown = " ".join(term_text(t) for t in triple)
        holders = [graph_id for graph_id, triples in elsewhere.items() if triple in triples]
        if triple not in present:
            where = f"it is in {', '.join(holders)}" if holders else "no visible graph has it"
            problems.append(f"Cannot remove {shown}: it is not in the write graph {write} ({where})")
        elif holders:
            problems.append(f"Cannot remove {shown}: {', '.join(holders)} would still show it")
    if problems:
        raise ValueError("; ".join(problems))
    # A new blank node must not take the label of a node in a graph it was not meant to join.
    known = {t for triple in before_triples for t in triple if isinstance(t, BNode)}
    hidden = {t for graph_id, entry in by_id.items() if graph_id not in others and graph_id != write
              for triple in _triples(entry) for t in triple if isinstance(t, BNode)}
    clashes = sorted({str(t) for triple in added for t in triple if isinstance(t, BNode) and t in hidden - known})
    if clashes:
        raise ValueError(f"Blank node labels {', '.join('_:' + c for c in clashes)} are already used "
                         "in graphs that are not shown: rename them")
    kept = [triple for triple in target if triple not in removed]
    seen = set(kept)
    new = [t for t in sorted(added, key=lambda t: [term_text(x) for x in t]) if t not in seen]
    result = copy.deepcopy(store)
    for entry in result["graphs"]:
        if entry["id"] == write:
            entry["triples"] = [[term_text(t) for t in triple] for triple in kept + new]
    return result
