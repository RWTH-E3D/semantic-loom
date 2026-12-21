"""Serve the local GUI and expose ontology generation over HTTP."""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import re
import sys
import traceback
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

from owlrl import DeductiveClosure, OWLRL_Semantics
from owlrl.Namespaces import ERRNS
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS
from rdflib.plugins.parsers.notation3 import BadSyntax, SinkParser

ROOT = Path(__file__).resolve().parent.parent
try:
    import tomllib
    APP_VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
except (OSError, KeyError, ValueError):
    APP_VERSION = "0"
MAX_BODY = 10 * 1024 * 1024
MAX_REASONING_TURTLE = 20 * 1024 * 1024
MAX_BUNDLE_PROJECTS = 50
MAX_BUNDLE_TURTLE = 50 * 1024 * 1024
CATALOG_NAME = "catalog-v001.xml"
BUNDLE_NAME = "ontology-bundle.zip"

_spec = importlib.util.spec_from_file_location("generator", ROOT / "scripts/generator.py")
generator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(generator)


def _load_sibling(name: str):
    # Tests also load this server by file path, without scripts/ on sys.path.
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


loom_backup = _load_sibling("loom_backup")
mcp_bridge = _load_sibling("mcp_bridge")
model_api = _load_sibling("model_api")
model_chat = _load_sibling("model_chat")
trig_export = _load_sibling("trig_export")
graph_store = _load_sibling("graph_store")
_MODEL_ENDPOINTS = {"/api/models", "/api/models/test"}


class BundleTooLarge(ValueError):
    """The bundle's Turtle files together exceed MAX_BUNDLE_TURTLE."""


class InstanceSink(generator.LexicalSink):
    def __init__(self, graph):
        super().__init__(graph)
        self.blank_ids: dict[BNode, str] = {}

    def makeStatement(self, quadruple, why=None):
        super().makeStatement(quadruple, why)
        _, _, subject, obj = quadruple
        # Assign display IDs in statement order so reparsing the original
        # bytes reproduces them, including for anonymous nodes and lists.
        for term in (subject, obj):
            if isinstance(term, BNode):
                self.blank_ids.setdefault(term, f"_:b{len(self.blank_ids) + 1}")


class InstanceTurtleParser(generator.LexicalNumbers, SinkParser):
    pass


def parse_instance_turtle(data: bytes, *, source_ids: bool = False) -> tuple[Graph, dict[str, str], dict[BNode, str]]:
    """Parse Turtle with the blank node IDs for source bytes or an editor snapshot."""
    graph = Graph()
    # Browser uploads don't expose the original file path. Use a stable base
    # for relative IRIs unless the document specifies its own.
    sink = InstanceSink(graph)
    parser = InstanceTurtleParser(sink, baseURI="https://example.invalid/", turtle=True)
    try:
        parser.loadBuf(data.decode("utf-8-sig"))
    except BadSyntax as exc:
        raise ValueError(f"Could not parse Turtle: {exc}") from exc
    except IndexError as exc:
        raise ValueError(f"Could not parse Turtle: at line {parser.lines + 1}, incomplete statement") from exc
    except Exception as exc:
        raise ValueError(f"Could not parse Turtle: at line {parser.lines + 1}, {exc}") from exc
    blank_ids = sink.blank_ids if source_ids else {node: f"_:{label}" for label, node in parser._anonymousNodes.items()}
    return graph, sink.prefixes, blank_ids


def inspect_instance_turtle(data: bytes) -> dict:
    """Validate standalone Turtle and index its outgoing statements for display."""
    graph, prefixes, blank_ids = parse_instance_turtle(data, source_ids=True)

    def display(term):
        if isinstance(term, BNode):
            return blank_ids[term]
        return term.n3() if isinstance(term, Literal) else str(term)

    subjects = {}
    for subject, predicate, obj in graph:
        subjects.setdefault(display(subject), []).append([str(predicate), display(obj)])
    ordered_subjects = sorted(subjects, key=lambda subject: (subject.startswith("_:"), subject))
    result = {"triples": len(graph), "subjects": [
        {"id": subject, "statements": sorted(subjects[subject])} for subject in ordered_subjects
    ], "prefixes": prefixes, "sourceBlankIds": True}
    parts = generator.schema_split(graph)
    if parts is not None:  # an ontology or shapes among the instances: the editor asks what to open (#56)
        for prefix, namespace in prefixes.items():
            graph.bind(prefix, namespace, override=True, replace=True)

        def turtle(triples) -> str:
            return generator.serialize_turtle(generator.subgraph(graph, triples), lexical=True) if triples else ""
        result["schema"] = {
            "header": parts["header"],
            "counts": {"ontology": len(parts["ontology"]), "shapes": parts["shape_count"], "instances": len(parts["instances"])},
            "instances": turtle(parts["instances"]), "shapes": turtle(parts["shapes"])}
    return result


def trig_dataset(data: bytes, select: str | None = None) -> dict:
    """List a TriG dataset's graphs, or with ``select`` ("0,2") give the union of those graphs as Turtle.

    The listing is {"graphs": [{"name", "ontology", "shapes", "instances", "total"}]}, the
    default graph first (name ""), then the named graphs in source order. Indices refer to
    that order, which reparsing the same bytes reproduces.
    """
    dataset = generator.parse_trig(data)
    if select is None:
        return {"graphs": dataset.summaries()}
    indices = []
    for part in select.split(","):
        part = part.strip()
        if not re.fullmatch(r"[0-9]+", part):
            raise ValueError("select must list graph indices, e.g. select=0,1")
        indices.append(int(part))
    return {"turtle": generator.serialize_turtle(dataset.select(indices), lexical=True)}


def _editor_graph(snapshot):
    """Rebuild only what the row editor represents. Unassigned quads stay in the store."""
    graph = build_project(snapshot["project"])
    for text in snapshot.get("data", []):
        graph += parse_instance_turtle(text.encode())[0]
    return graph


def graph_request(body):
    """Stateless graph operations. The page owns the document and its revision."""
    if not isinstance(body, dict):
        raise ValueError("Expected a graph request object")
    action = body.get("action")
    if action == "from_datasets":
        # Reuse the export mapping so separate datasets never collapse into one graph.
        return {"store": graph_store.parse(generator, combined_trig(body))}
    if action == "init":
        graph = _editor_graph(body["after"])
        text = generator.serialize_turtle(graph, lexical=True)
        return {"store": graph_store.parse(generator, text.encode())}
    store = body["store"]
    ids = body.get("graphs", store["visible"])
    if action in ("preview", "instances"):
        graph = graph_store.project(generator, store, ids)
        parts = generator.schema_split(graph)
        if action == "instances":
            data = generator.subgraph(graph, parts["instances"]) if parts else graph
            return {"text": generator.serialize_turtle(data, lexical=True)}
        if not parts:
            return {"ontology": 0, "shapes": 0, "instances": len(graph)}
        return {"ontology": len(parts["ontology"]), "shapes": parts["shape_count"],
                "instances": len(parts["instances"])}
    if action == "add":
        source = body["source"]
        graph = graph_store.project(generator, source, source["visible"])
        if body.get("instances_only"):
            parts = generator.schema_split(graph)
            if parts:
                graph = generator.subgraph(graph, parts["instances"])
        merged = graph_store.add_graph(store, body["target"], graph, source["prefixes"])
        # Adding a second ontology must not switch the project's editor header.
        if body.get("ontology"):
            merged["ontology"] = body["ontology"]
        return {"store": merged, **graph_request({"action": "project", "store": merged})}
    if action == "sync":
        before, after = body["before"], body["after"]
        changed = graph_store.diff(generator, store, _editor_graph(before), _editor_graph(after), body["write"])
        return {"store": changed}
    if action == "export":
        fmt = body.get("format", "trig")
        if fmt not in ("trig", "turtle"):
            raise ValueError("Choose trig or turtle")
        return {"text": graph_store.serialize(generator, store, ids, fmt)}
    if action == "validate":
        return graph_store.validate(generator, store, body.get("data_graphs", ids), body.get("shape_graphs", ids))
    if action != "project":
        raise ValueError("Unknown graph operation")
    graph = graph_store.project(generator, store, ids, check_hidden=body.get("check_hidden", False))
    # The row editor requires one header. A view can cover zero or several
    # ontologies. Its temporary header never enters the stored dataset.
    headers = sorted(graph.subjects(RDF.type, OWL.Ontology), key=str)
    for node in headers:
        graph.remove((node, RDF.type, OWL.Ontology))
    named = [node for node in headers if isinstance(node, URIRef)]
    if named and store.get("ontology"):
        named.sort(key=lambda node: str(node) != store["ontology"])
    header = named[0] if named else URIRef("https://example.invalid/graph-view")
    graph.add((header, RDF.type, OWL.Ontology))
    ttl = generator.serialize_turtle(graph, lexical=True)
    view = import_mixed(ttl.encode(), "turtle")
    view["index"] = inspect_instance_turtle(view["instances"].encode()) if view["instances"] else None
    return view


def _closure(asserted: Graph) -> tuple[Graph, list[str]]:
    """The OWL 2 RL closure of a graph and the inconsistencies it reports."""
    expanded = Graph() + asserted
    # Keep RDFLib's normal conversions. owlrl's alternative temporarily changes
    # process-wide bindings that other requests may be using.
    DeductiveClosure(OWLRL_Semantics, improved_datatypes=False).expand(expanded)
    errors = sorted(str(o) for s, p, o in expanded.triples((None, ERRNS.error, None))
                    if (s, p, o) not in asserted)
    return expanded, errors


def _disjoint_pairs(graph: Graph) -> set[tuple[URIRef, URIRef]]:
    pairs = {(a, b) for a, b in graph.subject_objects(OWL.disjointWith)}
    for node in graph.subjects(RDF.type, OWL.AllDisjointClasses):
        members = graph.value(node, OWL.members)
        if members is not None:
            items = list(Collection(graph, members))
            pairs.update((a, b) for i, a in enumerate(items) for b in items[i + 1:])
    return {pair for a, b in pairs for pair in ((a, b), (b, a)) if isinstance(a, URIRef) and isinstance(b, URIRef)}


def infer_tbox(ontology: Graph, expanded: Graph) -> dict:
    """New named class and property relations, and classes that cannot have instances."""
    classes = {c for c in ontology.subjects(RDF.type, OWL.Class) if isinstance(c, URIRef)}
    generic = {OWL.Thing, OWL.Nothing, RDFS.Resource}
    supers = {c: {s for s in expanded.objects(c, RDFS.subClassOf) if isinstance(s, URIRef)} | {c} for c in classes}
    equivalent = set()
    subclasses = []
    for c in sorted(classes):
        for s in sorted(supers[c] - {c} - generic):
            if c in supers.get(s, set()):
                if (c, OWL.equivalentClass, s) not in ontology and (s, OWL.equivalentClass, c) not in ontology:
                    equivalent.add(tuple(sorted((str(c), str(s)))))
            elif (c, RDFS.subClassOf, s) not in ontology:
                subclasses.append((str(c), str(s)))
    properties = {p for kind in (OWL.ObjectProperty, OWL.DatatypeProperty)
                  for p in ontology.subjects(RDF.type, kind) if isinstance(p, URIRef)}
    subproperties = sorted((str(p), str(q)) for p in properties for q in expanded.objects(p, RDFS.subPropertyOf)
                           if isinstance(q, URIRef) and q != p and q in properties
                           and (p, RDFS.subPropertyOf, q) not in ontology
                           and p not in set(expanded.objects(q, RDFS.subPropertyOf)))
    disjoint = _disjoint_pairs(expanded)
    unsatisfiable = []
    for c in sorted(classes):
        if OWL.Nothing in supers[c]:
            unsatisfiable.append((str(c), str(OWL.Nothing), str(OWL.Nothing)))
            continue
        clash = sorted((a, b) for a in supers[c] for b in supers[c] if a < b and (a, b) in disjoint)
        if clash:
            unsatisfiable.append((str(c), str(clash[0][0]), str(clash[0][1])))
    return {"subclasses": subclasses, "equivalent": sorted(equivalent),
            "subproperties": subproperties, "unsatisfiable": unsatisfiable}


def infer_individual_assertions(ontology: Graph, data: Graph, blank_ids: dict[BNode, str],
                                expanded: Graph | None = None) -> dict:
    """Return new named types and object property links for browsable instance nodes."""
    asserted = ontology + data
    if expanded is None:
        expanded, errors = _closure(asserted)
        if errors:
            raise ValueError(errors[0])

    nodes = set(data.subjects())
    nodes.update(o for _, p, o in data if p != RDF.type and isinstance(o, (URIRef, BNode)))
    node_ids = {node: str(node) if isinstance(node, URIRef) else blank_ids[node]
                for node in nodes if isinstance(node, URIRef) or node in blank_ids}
    generic_types = {OWL.Thing, OWL.NamedIndividual, RDFS.Resource}
    properties = set(expanded.subjects(RDF.type, OWL.ObjectProperty)) - {OWL.sameAs}
    types = {}
    links = []
    for node, node_id in node_ids.items():
        for predicate, value in expanded.predicate_objects(node):
            if predicate == RDF.type and isinstance(value, URIRef) and value not in generic_types:
                if (node, predicate, value) not in asserted:
                    types.setdefault(node_id, []).append(str(value))
            elif predicate in properties and value in node_ids and (node, predicate, value) not in asserted:
                links.append((node_id, str(predicate), node_ids[value]))
    return {"types": {node_id: sorted(types[node_id]) for node_id in sorted(types)}, "links": sorted(links)}


def reason(project, turtle: bytes, *, source_ids: bool) -> dict:
    """Expand the supplied project and Turtle snapshot without loading imports.

    An empty snapshot reasons over the ontology alone. Inconsistencies are
    returned as conflicts, without inferred statements.
    """
    ontology = generator.build_from_rows(project)
    if turtle.strip():
        data, _, blank_ids = parse_instance_turtle(turtle, source_ids=source_ids)
    else:
        data, blank_ids = Graph(), {}
    expanded, errors = _closure(ontology + data)
    tbox = infer_tbox(ontology, expanded)
    if errors:
        # owlrl names blank nodes by their internal IDs; show the editor's labels.
        for node, label in blank_ids.items():
            errors = [error.replace(str(node), label) for error in errors]
        return {"types": {}, "links": [], "tbox": tbox, "conflicts": sorted(set(errors))}
    return {**infer_individual_assertions(ontology, data, blank_ids, expanded), "tbox": tbox, "conflicts": []}


MAX_LISTED = 500  # statements listed per part of an import preview; counts stay complete


def _read_import(data: bytes, fmt: str) -> tuple[Graph, dict[BNode, str]]:
    blank_ids: dict[BNode, str] = {}
    if fmt in ("turtle", "nt"):
        graph, prefixes, blank_ids = parse_instance_turtle(data, source_ids=True)
        for prefix, namespace in prefixes.items():
            graph.bind(prefix, namespace, override=True, replace=True)
    else:
        text = data.decode("utf-8")
        if fmt == "json-ld":
            generator.reject_remote_jsonld_contexts(text)
        try:
            graph = generator.parse_rdf_data(text, fmt)
        except Exception as exc:
            raise ValueError(f"Could not parse RDF as {fmt}: {exc}") from exc
    return graph, blank_ids


def drop_store(data: bytes, fmt: str) -> dict:
    """Keep the original statements until the user chooses the destination."""
    graph, _ = _read_import(data, fmt)
    return graph_store.parse(generator, generator.serialize_turtle(graph, lexical=True))


def import_mixed(data: bytes, fmt: str) -> dict:
    """Split RDF into a project (ontology and shapes), instance data, a rule file and unassigned statements.

    Turtle is read with the instance parser, so instance literals keep their lexical forms.
    """
    graph, blank_ids = _read_import(data, fmt)
    parts = generator.split_mixed_graph(graph)
    names = graph.namespace_manager

    def display(term) -> str:
        if isinstance(term, BNode):
            return blank_ids.setdefault(term, f"_:b{len(blank_ids) + 1}")
        return term.n3(names)

    def listed(triples) -> list[str]:
        ordered = sorted(triples, key=lambda t: tuple(display(x) for x in t))
        return [" ".join(display(x) for x in triple) for triple in ordered[:MAX_LISTED]]

    instances = parts["instances"]
    return {
        "project": parts["project"], "warnings": parts["warnings"],
        "counts": {name: len(parts[name]) for name in ("ontology", "shapes", "instances", "unassigned", "loss")}
        | {"rules": len(parts["kept"])},
        "instances": generator.serialize_turtle(generator.subgraph(graph, instances), lexical=True) if instances else "",
        # The SHACL the shape sheets cannot hold, as a rule file the project binds (#50).
        "rules": generator.serialize_turtle(generator.subgraph(graph, parts["rules"]), lexical=True) if parts["rules"] else "",
        "unassigned": listed(parts["unassigned"]), "loss": listed(parts["loss"]),
    }


def build_project(project: dict, warnings: list[str] | None = None):
    """Build a project for export, with the SHACL its rule files keep aside (#34).

    The page sends the texts of the project's own rule files, the
    ``<name>.unsupported-shacl.ttl`` files import made, as ``kept_shacl``: a list of
    Turtle strings. They are not part of the project JSON that is saved.
    """
    if not isinstance(project, dict):
        raise ValueError("The project must be a JSON object")
    project = dict(project)
    kept = project.pop("kept_shacl", [])
    if not isinstance(kept, list) or not all(isinstance(text, str) for text in kept):
        raise ValueError("kept_shacl must be a list of Turtle texts")
    graph = generator.build_from_rows(project, warnings)
    for text in kept:
        generator.merge_kept_shacl(graph, text)
    return graph


def combined_turtle(project, turtle: bytes) -> str:
    """The project's ontology and shapes with a dataset's statements, in one Turtle document."""
    graph = build_project(project)
    data, prefixes, _ = parse_instance_turtle(turtle)
    bound = {str(namespace) for _, namespace in graph.namespaces()}
    used = {prefix for prefix, _ in graph.namespaces()}
    for prefix, namespace in prefixes.items():
        if namespace not in bound and prefix not in used:
            graph.bind(prefix, namespace)
    for triple in data:  # blank nodes of separate parses stay distinct
        graph.add(triple)
    return generator.serialize_turtle(graph, lexical=True)


def combined_trig(request) -> str:
    """The project's ontology, shapes and every dataset as named graphs of one TriG document (#69).

    request is {"project": {...}, "datasets": [{"name": "a.ttl", "turtle": "..."}, ...]};
    trig_export documents the graph names.
    """
    if not isinstance(request, dict) or not isinstance(request.get("datasets", []), list):
        raise ValueError('TriG export needs an object with a "project" and a "datasets" list')
    graph = build_project(request.get("project"))
    datasets = []
    for index, item in enumerate(request.get("datasets", []), 1):
        if not isinstance(item, dict) or not isinstance(item.get("turtle"), str):
            raise ValueError(f'datasets[{index}]: expected an object with a "turtle" string')
        name = item.get("name") if isinstance(item.get("name"), str) else ""
        try:
            data, prefixes, labels = parse_instance_turtle(item["turtle"].encode("utf-8"))
        except ValueError as error:
            raise ValueError(f"datasets[{index}] ({name or 'unnamed'}): {error}") from error
        datasets.append((name, data, prefixes, labels))
    return trig_export.serialize_trig(graph, generator.split_shapes, datasets, generator._LexicalTurtleSerializer)


# ---- Ontology bundles: several projects as one ZIP with an XML catalog ------

_UNSAFE_NAME = re.compile(r'[\x00-\x1f\x7f<>:"/\\|?*]')
_WINDOWS_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?", re.IGNORECASE)


def bundle_filename(hint) -> str:
    """A safe Turtle filename for a client-supplied name hint.

    Only the hint's last path segment is kept, its .json/.ttl suffix dropped,
    characters Windows or ZIP readers reject replaced, and reserved device
    names (CON, NUL, COM1, ...) suffixed, so the name never leaves the ZIP root.
    """
    name = hint if isinstance(hint, str) else ""
    name = unicodedata.normalize("NFC", re.split(r"[/\\]", name)[-1])
    name = re.sub(r"\.(json|ttl)$", "", name, flags=re.IGNORECASE)
    name = _UNSAFE_NAME.sub("_", name).strip(" .")[:100].strip(" .")
    if not name:
        name = "ontology"
    if _WINDOWS_RESERVED.fullmatch(name):
        name += "_"
    return name + ".ttl"


def _unique_filename(name: str, taken: set[str]) -> str:
    """name, or name-2.ttl, name-3.ttl, ... when a case-insensitive match is taken."""
    stem, candidate, number = name[:-len(".ttl")], name, 2
    while candidate.casefold() in taken:
        candidate = f"{stem}-{number}.ttl"
        number += 1
    taken.add(candidate.casefold())
    return candidate


def _declared_iris(graph: Graph) -> list[str]:
    """Ontology IRIs and version IRIs a built graph declares, in a stable order."""
    iris: list[str] = []
    for onto in sorted(graph.subjects(RDF.type, OWL.Ontology), key=str):
        if isinstance(onto, URIRef):
            iris.append(str(onto))
            iris.extend(sorted(str(v) for v in graph.objects(onto, OWL.versionIRI) if isinstance(v, URIRef)))
    return list(dict.fromkeys(iris))


def bundle_catalog(entries: list[tuple[str, list[str]]]) -> bytes:
    """An OASIS XML catalog mapping each (filename, IRIs) pair relative to the ZIP root."""
    ET.register_namespace("", generator.CATALOG_NS)
    root = ET.Element(f"{{{generator.CATALOG_NS}}}catalog", {"prefer": "public"})
    for filename, iris in entries:
        for iri in iris:
            ET.SubElement(root, f"{{{generator.CATALOG_NS}}}uri",
                          {"id": generator.CATALOG_ID, "name": iri, "uri": quote(filename)})
    ET.indent(root, space="    ")
    return ('<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
            + ET.tostring(root, encoding="unicode") + "\n").encode("utf-8")


def build_bundle(request) -> tuple[bytes, list[str]]:
    """Build a ZIP of one Turtle file per project plus catalog-v001.xml.

    request is {"projects": [{"name": "core.json", "project": {...}}, ...]}.
    Any invalid project rejects the whole bundle with a ValueError naming it.
    Imports of ontologies outside the bundle are only warned about, never fetched.
    """
    if not isinstance(request, dict) or not isinstance(request.get("projects"), list):
        raise ValueError('Bundle request must be an object with a "projects" list')
    items = request["projects"]
    if not items:
        raise ValueError("Bundle request contains no projects")
    if len(items) > MAX_BUNDLE_PROJECTS:
        raise ValueError(f"Bundle request has {len(items)} projects; at most {MAX_BUNDLE_PROJECTS} are allowed")
    errors: list[str] = []
    built: list[tuple[str, Graph, list[str], str | None]] = []
    for index, item in enumerate(items, 1):
        label = f"projects[{index}]"
        if not isinstance(item, dict) or not isinstance(item.get("project"), dict):
            errors.append(f'{label}: expected an object with a "project" object')
            continue
        name = item.get("name")
        if name is not None and not isinstance(name, str):
            errors.append(f"{label}: name must be a string")
            continue
        if name:
            label += f" ({name})"
        warnings: list[str] = []
        try:
            graph = build_project(item["project"], warnings)
        except ValueError as error:
            errors.append(f"{label}: {error}")
            continue
        if not any(isinstance(onto, URIRef) for onto in graph.subjects(RDF.type, OWL.Ontology)):
            errors.append(f"{label}: an Ontology IRI is required for bundle export")
            continue
        built.append((label, graph, warnings, name))
    if errors:
        raise ValueError("; ".join(errors))

    owners: dict[str, str] = {}
    for label, graph, _, _ in built:
        for iri in _declared_iris(graph):
            if iri in owners and owners[iri] != label:
                errors.append(f"{label}: ontology or version IRI {iri} is already declared by {owners[iri]}")
            owners.setdefault(iri, label)
    if errors:
        raise ValueError("; ".join(errors))

    taken: set[str] = set()
    files: list[tuple[str, bytes]] = []
    catalog: list[tuple[str, list[str]]] = []
    warnings: list[str] = []
    total = 0
    for label, graph, project_warnings, name in built:
        filename = _unique_filename(bundle_filename(name), taken)
        data = generator.serialize_turtle(graph).encode("utf-8")
        total += len(data)
        if total > MAX_BUNDLE_TURTLE:
            raise BundleTooLarge("Bundle Turtle output exceeds 50 MB")
        files.append((filename, data))
        catalog.append((filename, _declared_iris(graph)))
        warnings.extend(f"{filename}: {warning}" for warning in project_warnings)
        for _, iri in generator._imports_of(graph):
            if iri not in owners:
                warnings.append(f"{filename}: imports {iri}, which is not in the bundle; "
                                "tools will try to download it")

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for filename, data in [*files, (CATALOG_NAME, bundle_catalog(catalog))]:
            info = zipfile.ZipInfo(filename, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return buffer.getvalue(), warnings


# ---- SHACL validation of instance data (docs/help.md, "Validate data with SHACL") ----

MAX_REPORT_RESULTS = 1000


def validate_shacl(request) -> dict:
    """Validate an instance data graph against the project's SHACL shapes with pySHACL.

    request is {"project": {...}, "data": "<RDF text>", "format": "ttl",
    "includeOntology": true}. With includeOntology the ontology's own triples are
    added to the data graph, so rdfs:subClassOf reaches sh:targetClass instances of
    sub-classes. Nothing is fetched: owl:imports are not followed and remote
    JSON-LD contexts are rejected.
    """
    if not isinstance(request, dict) or not isinstance(request.get("project"), dict):
        raise ValueError('Validation request must be an object with a "project" object')
    data, fmt_name = request.get("data"), request.get("format")
    if not isinstance(data, str) or not data.strip():
        raise ValueError("Choose a data file to validate: the request has no instance data")
    if not isinstance(fmt_name, str) or not fmt_name:
        raise ValueError("The validation request needs the data format, e.g. ttl")
    include_ontology = request.get("includeOntology", True)
    if not isinstance(include_ontology, bool):
        raise ValueError("includeOntology must be true or false")
    warnings: list[str] = []
    requested = fmt_name.lower().lstrip(".")
    fmt = generator.RDF_SUFFIXES.get(f".{requested}", requested)
    if fmt not in generator.RDF_SUFFIXES.values():
        raise ValueError(f"Unsupported data format {fmt_name!r}; use one of "
                         f"{', '.join(sorted(s.lstrip('.') for s in generator.RDF_SUFFIXES))}")
    if fmt == "json-ld":
        generator.reject_remote_jsonld_contexts(data)
    try:
        data_graph = generator.parse_rdf_data(data, fmt)
    except Exception as exc:
        raise ValueError(f"Could not parse the data as {fmt}: {exc}") from exc
    report = generator.validate_data(request["project"], data_graph, include_ontology, warnings)
    report["results"] = report["results"][:MAX_REPORT_RESULTS]
    report["warnings"] = warnings
    return report


def validate_rules(request) -> dict:
    """Validate a bound dataset (or the ontology itself) against the project's shapes and bound rule files.

    request is {"target": "dataset" | "ontology", "project": {...},
    "dataset": {"id", "name", "triples": [[s, p, o], ...]}, "includeOntology": true,
    "projectShapes": true, "ruleSets": [{"id", "name", "format", "text"}]}. Rule files run
    from their original text, each on its own; every result is returned (no cap) with
    the source, shape and node ids that identify it across runs.
    """
    if not isinstance(request, dict) or not isinstance(request.get("project"), dict):
        raise ValueError('Validation request must be an object with a "project" object')
    target = request.get("target", "dataset")
    if target not in ("dataset", "ontology"):
        raise ValueError('target must be "dataset" or "ontology"')
    include_ontology, project_shapes = request.get("includeOntology", True), request.get("projectShapes", True)
    if not isinstance(include_ontology, bool) or not isinstance(project_shapes, bool):
        raise ValueError("includeOntology and projectShapes must be true or false")
    rule_sets = request.get("ruleSets", [])
    if not isinstance(rule_sets, list):
        raise ValueError("ruleSets must be a list")
    data_graph, dataset = None, None
    if target == "dataset":
        dataset = request.get("dataset")
        if not isinstance(dataset, dict):
            raise ValueError("Validating a dataset needs the dataset")
        data_graph = generator.graph_from_statements(dataset.get("triples"))
    warnings: list[str] = []
    report = generator.validate_sources(request["project"], data_graph, rule_sets, include_ontology,
                                        project_shapes, warnings)
    report["dataGraph"] = {"id": str(dataset.get("id") or ""), "name": str(dataset.get("name") or "")} if dataset \
        else {"id": "ontology", "name": "Ontology"}
    report["warnings"] = warnings
    return report


class Handler(SimpleHTTPRequestHandler):
    """Serve GUI files and process JSON project API requests."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT / "gui"), **kwargs)

    def end_headers(self) -> None:
        """Keep browsers and intermediary caches from serving stale editor files."""
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_request(self, code="-", size="-") -> None:
        if getattr(self, "_model_request", False):
            self.log_message("Model API response %s", code)
        else:
            super().log_request(code, size)

    def do_GET(self) -> None:
        endpoint = urlsplit(self.path).path
        if endpoint in _MODEL_ENDPOINTS:
            self._do_models(endpoint)
        elif endpoint == "/mcp":
            # Streamable HTTP without server-sent events: no GET stream.
            self.send_response(405)
            self.send_header("Allow", "POST")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            super().do_GET()

    def do_PUT(self) -> None:
        endpoint = urlsplit(self.path).path
        if endpoint in _MODEL_ENDPOINTS:
            self._do_models(endpoint)
        else:
            self.send_error(501, "Unsupported method")

    def do_POST(self) -> None:
        """Build or validate a project sent as a JSON request body."""
        endpoint = urlsplit(self.path).path
        if endpoint in _MODEL_ENDPOINTS:
            self._do_models(endpoint)
            return
        if endpoint == "/mcp" or endpoint.startswith(("/api/bridge/", "/api/chat/")):
            self._model_request = True
            try:
                self._do_model_client(endpoint)
            except (BrokenPipeError, ConnectionResetError):
                pass  # A tab can close or reload with a poll still open.
            except Exception:
                self._send_json(500, {"error": "The model API request failed."})
            return
        try:
            Handler._do_post(self)
        except Exception as error:
            traceback.print_exc()
            self._send_json(500, {"error": f"internal error: {type(error).__name__}: {error}"})

    def _do_models(self, endpoint: str) -> None:
        self._model_request = True
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            hosts.update({"127.0.0.1", "localhost"})
        host = self.headers.get("Host", "").lower()
        origin_host = host.removesuffix(":80") if port == 80 else host
        origins = self.headers.get_all("Origin", [])
        if (self.command != "GET" and self.headers.get("X-Semantic-Loom") != "1"
                or host not in hosts or len(self.headers.get_all("Host", [])) != 1
                or origins and origins != [f"http://{origin_host}"]):
            self._send_json(403, {"ok": False, "code": "forbidden", "error": "Model API request origin is forbidden."})
            return
        if (self.command, endpoint) not in {
            ("GET", "/api/models"), ("PUT", "/api/models"), ("POST", "/api/models/test"),
        }:
            self._send_json(405, {"ok": False, "code": "method", "error": "Unsupported model API method."})
            return
        try:
            store = model_api.ModelStore()
            if self.command == "GET":
                result = store.list()
            else:
                body = self._read_model_body()
                if self.command == "PUT":
                    result = store.update(body)
                else:
                    entry_id = body.get("id")
                    if set(body) - {"id"} or entry_id is not None and not isinstance(entry_id, str):
                        raise model_api.ModelError("invalid_request", "Select a valid model entry.")
                    model_api.test_connection(store.provider(entry_id))
                    result = {"ok": True}
        except model_api.ModelError as error:
            self._send_json(error.status, {"ok": False, "code": error.code, "error": str(error)})
        except Exception:
            # Do not log request content or exception details from the settings API.
            self._send_json(500, {"ok": False, "code": "internal", "error": "The model API request failed."})
        else:
            self._send_json(200, result)

    def _read_model_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0:
                raise ValueError
            if length > MAX_BODY:
                raise model_api.ModelError("request_size", "Request body exceeds 10 MB.", 413)
            body = json.loads(self.rfile.read(length)) if length else {}
            if isinstance(body, dict):
                return body
        except (ValueError, RecursionError):
            pass
        raise model_api.ModelError("invalid_request", "The model API requires a JSON object.")

    def _do_post(self) -> None:
        endpoint = urlsplit(self.path)
        if endpoint.path not in ("/api/ttl", "/api/validate", "/api/import", "/api/imports", "/api/bundle",
                                 "/api/validate-shacl", "/api/validate-rules", "/api/instance-data", "/api/reason",
                                 "/api/combined", "/api/backup", "/api/restore", "/api/graphs", "/api/trig", "/api/export-trig"):
            self.send_error(404)
            return
        if self.headers.get("X-Semantic-Loom") != "1":
            self._send_json(403, {"error": "missing X-Semantic-Loom header"})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
            if length < 0:
                raise ValueError("Invalid Content-Length")
        except ValueError:
            self._send_json(400, {"error": "Content-Length is required and must be valid"})
            return
        if endpoint.path in ("/api/backup", "/api/restore", "/api/graphs", "/api/export-trig"):
            if length > loom_backup.LIMIT:
                self._send_json(413, {"error": f"{'TriG export' if endpoint.path == '/api/export-trig' else 'Backup'} exceeds 100 MiB"})
                return
        elif endpoint.path not in ("/api/reason", "/api/combined") and length > MAX_BODY:
            self._send_json(413, {"error": "Request body exceeds 10 MB"})
            return
        try:
            if endpoint.path == "/api/backup":
                data = loom_backup.build(json.loads(self.rfile.read(length)), parse_instance_turtle)
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", 'attachment; filename="backup.loom.zip"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            elif endpoint.path == "/api/restore":
                self._send_json(200, loom_backup.restore(self.rfile.read(length), inspect_instance_turtle))
            elif endpoint.path == "/api/instance-data":
                data = self.rfile.read(length)
                if self.headers.get("Content-Type", "").partition(";")[0].strip().lower() == "application/trig":
                    union = generator.parse_trig(data).union()
                    data = generator.serialize_turtle(union, lexical=True).encode("utf-8")
                self._send_json(200, inspect_instance_turtle(data))
            elif endpoint.path == "/api/graphs":
                try:
                    self._send_json(200, graph_request(json.loads(self.rfile.read(length))))
                except (KeyError, TypeError, AttributeError, IndexError) as exc:
                    raise ValueError(f"Invalid graph request: {exc}") from exc
            elif endpoint.path == "/api/trig":
                selects = parse_qs(endpoint.query, keep_blank_values=True).get("select")
                if selects is not None and len(selects) != 1:
                    raise ValueError("Give select once, e.g. select=0,1")
                data = self.rfile.read(length)
                result = trig_dataset(data, selects[0] if selects else None)
                if selects and self.headers.get("X-Loom-Graphs") == "1":
                    result["store"] = graph_store.parse(generator, data, [int(i) for i in selects[0].split(",")])
                self._send_json(200, result)
            elif endpoint.path == "/api/reason":
                Handler._do_reason(self, length)
            elif endpoint.path == "/api/combined":
                Handler._do_combined(self, length)
            elif endpoint.path == "/api/export-trig":
                Handler._do_trig(self, length)
            elif endpoint.path == "/api/import":
                names = parse_qs(endpoint.query).get("format", [])
                if len(names) != 1 or not names[0]:
                    raise ValueError("The import endpoint requires a format query parameter")
                requested = names[0].lower().lstrip(".")
                fmt = generator.RDF_SUFFIXES.get(f".{requested}", requested)
                data = self.rfile.read(length)
                if parse_qs(endpoint.query).get("mode") == ["drop"]:
                    self._send_json(200, {"store": drop_store(data, fmt)})
                else:
                    self._send_json(200, import_mixed(data, fmt))
                return
            elif endpoint.path == "/api/validate-shacl":
                try:
                    report = validate_shacl(json.loads(self.rfile.read(length)))
                except RuntimeError as error:
                    self._send_json(501, {"error": str(error)})
                    return
                self._send_json(200, report)
            elif endpoint.path == "/api/validate-rules":
                try:
                    report = validate_rules(json.loads(self.rfile.read(length)))
                except RuntimeError as error:
                    self._send_json(501, {"error": str(error)})
                    return
                self._send_json(200, report)
            elif endpoint.path == "/api/imports":
                project = json.loads(self.rfile.read(length))
                imports = generator.imported_terms(project, self.server.import_resolver)
                self._send_json(200, {"imports": imports})
            elif endpoint.path == "/api/bundle":
                try:
                    data, warnings = build_bundle(json.loads(self.rfile.read(length)))
                except BundleTooLarge as error:
                    self._send_json(413, {"error": str(error)})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="{BUNDLE_NAME}"')
                self.send_header("X-Ontology-Warnings", json.dumps(warnings, ensure_ascii=True))
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                project = json.loads(self.rfile.read(length))
                warnings: list[str] = []
                graph = build_project(project, warnings)
                if endpoint.path == "/api/validate":
                    self._send_json(200, {"ok": True, "triples": len(graph), "warnings": warnings})
                else:
                    parts = parse_qs(endpoint.query).get("part", ["all"])
                    if len(parts) != 1 or parts[0] not in ("all", "ontology", "shapes"):
                        raise ValueError("part must be all, ontology or shapes")
                    if parts[0] != "all":
                        ontology, shapes = generator.split_shapes(graph)
                        graph = ontology if parts[0] == "ontology" else shapes
                    data = generator.serialize_turtle(graph).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/turtle; charset=utf-8")
                    self.send_header("X-Ontology-Warnings", json.dumps(warnings, ensure_ascii=True))
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
        except loom_backup.TooLarge as error:
            self._send_json(413, {"error": str(error)})
        except (ValueError, UnicodeDecodeError) as error:
            self._send_json(400, {"error": str(error)})

    def _do_model_client(self, path: str) -> None:
        """Local model clients, the page relay and commands from the panel."""
        if (len(self.headers.get_all("Host", [])) != 1
                or len(self.headers.get_all("Origin", [])) > 1
                or not mcp_bridge.local_origin_ok(self.headers.get("Host"), self.headers.get("Origin"),
                                                  self.server.server_port)):
            self._send_json(403, {"error": "Only this computer's Semantic Loom page and local clients may connect"})
            return
        if path != "/mcp" and self.headers.get("X-Semantic-Loom") != "1":
            self._send_json(403, {"error": "missing X-Semantic-Loom header"})
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
            if not 0 <= length <= MAX_BODY:
                raise ValueError
            body = json.loads(self.rfile.read(length) or b"null")
        except (ValueError, RecursionError):
            self._send_json(400, {"error": "A JSON body of at most 10 MB is required"})
            return
        bridge = self.server.bridge
        if path == "/mcp":
            auth = self.headers.get("Authorization", "")
            client_token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            page = bridge.page_for_client(client_token)
            if not page:
                self._send_json(401, {"error": "A valid MCP token and a connected Semantic Loom tab are required. Check Connections in Semantic Loom."})
                return
            def handle(message):
                return mcp_bridge.mcp_handle(bridge, page, message, APP_VERSION, client_token=client_token)

            if isinstance(body, list):
                answers = [answer for answer in map(handle, body) if answer]
                reply = answers or None
            else:
                reply = handle(body)
            if reply is None:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
            else:
                self._send_json(200, reply)
            return
        if not isinstance(body, dict):
            self._send_json(400, {"error": "A JSON object is required"})
            return
        page_id, token = body.get("page"), body.get("pageToken")
        try:
            if path == "/api/bridge/register":
                page, status = bridge.register(page_id)
                self._send_json(200, {**status, "pageToken": page.page_token,
                                      "mcpUrl": f"http://127.0.0.1:{self.server.server_port}/mcp"})
            elif path == "/api/bridge/next":
                wait = min(max(float(body.get("wait", mcp_bridge.POLL_WAIT)), 0.0), mcp_bridge.POLL_WAIT)
                self._send_json(200, bridge.next_calls(page_id, token, wait, body.get("revision")))
            elif path == "/api/bridge/result":
                value = {"error": str(body["error"])} if body.get("error") is not None else {"result": body.get("result")}
                bridge.answer(page_id, token, str(body.get("id")), value)
                self._send_json(200, {"ok": True})
            elif path == "/api/bridge/client-token":
                replace = body.get("replace", False)
                if not isinstance(replace, bool):
                    raise ValueError("replace must be true or false")
                self._send_json(200, bridge.new_client_token(page_id, token, replace=replace))
            elif path == "/api/bridge/mcp":
                on = body.get("on")
                if not isinstance(on, bool):
                    raise ValueError("on must be true or false")
                self._send_json(200, bridge.route_client(page_id, token, on))
            elif path == "/api/bridge/leave":
                bridge.leave(page_id, token)
                self._send_json(200, {"ok": True})
            elif path.startswith("/api/chat/"):
                page = bridge.page_for_token(page_id, token)
                self._do_chat(path, page, body)
            else:
                self.send_error(404)
        except PermissionError as error:
            self._send_json(403, {"error": str(error)})
        except mcp_bridge.BridgeError as error:
            self._send_json(500, {"error": str(error)})
        except model_api.ModelError as error:
            self._send_json(error.status, {"code": error.code, "error": str(error)})
        except (TypeError, ValueError) as error:
            self._send_json(400, {"error": str(error)})

    def _do_chat(self, path: str, page: mcp_bridge.Page, body: dict) -> None:
        chat = self.server.chat
        command = body.get("command")
        if path not in {"/api/chat/start", "/api/chat/events", "/api/chat/cancel"}:
            self._send_json(404, {"error": "Unknown chat endpoint."})
            return
        if (path != "/api/chat/start" or "command" in body) and (not isinstance(command, str) or not command):
            raise model_api.ModelError("invalid_request", "A command ID is required.")
        if path == "/api/chat/start":
            result = chat.start(page, body.get("text"), command, body.get("model"))
        elif path == "/api/chat/events":
            result = chat.events(page, command, body.get("after", 0), body.get("wait", mcp_bridge.POLL_WAIT))
        else:
            result = chat.cancel(page, command)
        self._send_json(200, result)

    def _read_project_and_turtle(self, length: int, use: str) -> tuple[dict, bytes] | None:
        """Read a body of UTF-8 project JSON followed by raw Turtle bytes; None after an error reply."""
        # Split and limit each part before reading either part into memory.
        try:
            project_length = int(self.headers.get("X-Ontology-Project-Bytes", ""))
            if not 0 < project_length <= length:
                raise ValueError
        except ValueError as exc:
            raise ValueError("X-Ontology-Project-Bytes must give the project length in bytes") from exc
        if project_length > MAX_BODY:
            self._send_json(413, {"error": f"{use} project exceeds 10 MB"})
            return None
        turtle_length = length - project_length
        if turtle_length > MAX_REASONING_TURTLE:
            self._send_json(413, {"error": f"{use} Turtle exceeds 20 MB"})
            return None
        project = json.loads(self.rfile.read(project_length))
        turtle = self.rfile.read(turtle_length)
        if len(turtle) != turtle_length:
            raise ValueError(f"Incomplete Turtle in {use.lower()} request")
        return project, turtle

    def _do_reason(self, length: int) -> None:
        blank_nodes = self.headers.get("X-Ontology-Blank-Nodes", "labels")
        if blank_nodes not in ("source", "labels"):
            raise ValueError("X-Ontology-Blank-Nodes must be source or labels")
        body = Handler._read_project_and_turtle(self, length, "Reasoning")
        if body:
            self._send_json(200, reason(*body, source_ids=blank_nodes == "source"))

    def _do_combined(self, length: int) -> None:
        """One Turtle file with the project's ontology and shapes and one dataset."""
        body = Handler._read_project_and_turtle(self, length, "Combined")
        if not body:
            return
        data = combined_turtle(*body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/turtle; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _do_trig(self, length: int) -> None:
        """One TriG file with the project's ontology, shapes and every dataset as named graphs."""
        text = combined_trig(json.loads(self.rfile.read(length)))
        data = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/trig; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, value: dict) -> None:
        """Send a JSON response with a concrete content length."""
        data = json.dumps(value).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def create_server(port: int = 8765, import_map: dict[str, Path] | None = None,
                  catalogs: list[Path] | None = None) -> ThreadingHTTPServer:
    """Create a server bound only to the local loopback address.

    import_map and catalogs say where imported ontologies live locally; the server
    reads no other files for /api/imports (docs/imports.md).
    """
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    client_store = mcp_bridge.ClientTokenStore(model_api.config_path().with_name("mcp-client.json"))
    server.bridge = mcp_bridge.Bridge(mcp_bridge.load_tools(ROOT), client_store)
    server.chat = model_chat.Chat(server.bridge)
    server.import_resolver = generator.ImportResolver(import_map, catalogs)
    for warning in server.import_resolver.warnings:
        print(f"warning: {warning}")
    return server


def main() -> None:
    """Run the local GUI server until interrupted."""
    parser = argparse.ArgumentParser(description="Serve the ontology GUI on localhost.")
    parser.add_argument("--port", type=int, default=8765, help="Local port (default: 8765)")
    parser.add_argument("--import-map", action="append", default=[], metavar="KEY=PATH",
                        help="Map an imported ontology (its IRI or legacy importsOnto prefix) to a local file; repeatable")
    parser.add_argument("--catalog", action="append", default=[], type=Path, metavar="FILE",
                        help="Read IRI-to-file mappings from an existing XML catalog; repeatable")
    args = parser.parse_args()
    with create_server(args.port, generator.parse_import_map(args.import_map), args.catalog) as server:
        print(f"Open http://127.0.0.1:{server.server_port}")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
