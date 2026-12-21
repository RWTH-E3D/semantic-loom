"""A project and all its datasets as one TriG document, one named graph each (#69).

Graph names
-----------
With an ontology IRI ``O`` (trailing ``#`` or ``/`` removed):

* ``O/graph/ontology``: the ontology (TBox)
* ``O/graph/shapes``: the SHACL shapes, with the SHACL kept in rule files
* ``O/graph/data/<name>``: each dataset, ``<name>`` its file name without
  ``.ttl``, percent-encoded, made unique with ``-2``, ``-3``, ...

Without an ontology IRI the names are ``urn:semantic-loom:graph:ontology``,
``urn:semantic-loom:graph:shapes`` and ``urn:semantic-loom:graph:data:<name>``.
The default graph stays empty, and an empty graph is left out.

Every graph shares one prefix table. Blank nodes stay distinct between
datasets: a labelled blank node of dataset ``n`` is written as ``_:d<n>_<label>``,
because TriG scopes blank node labels to the whole document.
"""

from __future__ import annotations

import re
from collections import defaultdict
from io import BytesIO
from urllib.parse import quote

from rdflib import BNode, Graph, URIRef
from rdflib.namespace import OWL, RDF
from rdflib.plugins.serializers.trig import TrigSerializer
from rdflib.plugins.stores.memory import Memory

URN_BASE = "urn:semantic-loom:graph:"
# PN_PREFIX of Turtle and TriG, for the characters a prefix name may hold.
_PN_CHARS_BASE = ("A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02ff\u0370-\u037d\u037f-\u1fff"
                  "\u200c\u200d\u2070-\u218f\u2c00-\u2fef\u3001-\ud7ff\uf900-\ufdcf\ufdf0-\ufffd")
_PN_PREFIX = re.compile(f"([{_PN_CHARS_BASE}]([{_PN_CHARS_BASE}_0-9\u00b7\u0300-\u036f\u203f-\u2040.-]*"
                        f"[{_PN_CHARS_BASE}_0-9\u00b7\u0300-\u036f\u203f-\u2040-])?)?")
_RDFLIB_DEFAULTS = set(Graph().namespaces())


def ontology_iri(graph: Graph) -> str | None:
    """The first ontology IRI a built project declares, in IRI order."""
    iris = sorted(str(s) for s in graph.subjects(RDF.type, OWL.Ontology) if isinstance(s, URIRef))
    return iris[0] if iris else None


def graph_names(ontology: str | None, dataset_names: list[str]) -> dict:
    """The names of the ontology, shapes and dataset graphs; see the module docstring."""
    if ontology:
        base = ontology.rstrip("#/") or ontology
        root, data = f"{base}/graph/", f"{base}/graph/data/"
    else:
        root, data = URN_BASE, f"{URN_BASE}data:"
    taken: set[str] = set()
    datasets = []
    for name in dataset_names:
        stem = re.sub(r"\.(ttl|turtle)$", "", (name or "").strip(), flags=re.IGNORECASE)
        stem = quote(stem, safe="-._~") or "dataset"
        candidate, number = stem, 2
        while candidate.casefold() in taken:
            candidate = f"{stem}-{number}"
            number += 1
        taken.add(candidate.casefold())
        datasets.append(data + candidate)
    return {"ontology": root + "ontology", "shapes": root + "shapes", "datasets": datasets}


def _serializer_class(literal_serializer: type) -> type:
    """A TriG serializer writing literals and blank nodes as ``literal_serializer`` does in Turtle."""

    class LexicalTrigSerializer(TrigSerializer, literal_serializer):
        def preprocess(self) -> None:
            # RDFLib's TriG writer labels every blank node. Count references as the
            # Turtle writer does, so nested nodes and lists stay inline, but always
            # label a blank node that occurs in more than one graph.
            graphs = defaultdict(set)
            for context in self.contexts:
                if not len(context):
                    continue
                self.store = context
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

    return LexicalTrigSerializer


def _bind_prefixes(graph: Graph, project: Graph, dataset_prefixes: list[dict]) -> None:
    """One prefix table for the document: the project's, then each dataset's, renamed on a clash."""
    chosen: dict[str, str] = {}

    def bind(prefix: str, namespace: str, rename: bool) -> None:
        if namespace in chosen.values() or not _PN_PREFIX.fullmatch(prefix):
            return
        if prefix in chosen:
            if not rename:
                return
            stem, number = prefix or "ns", 2
            while f"{stem}{number}" in chosen:
                number += 1
            prefix = f"{stem}{number}"
        chosen[prefix] = namespace
        graph.bind(prefix, namespace, override=True, replace=True)

    own = [(p, str(n)) for p, n in project.namespaces() if (p, n) not in _RDFLIB_DEFAULTS]
    defaults = [(p, str(n)) for p, n in project.namespaces() if (p, n) in _RDFLIB_DEFAULTS]
    for prefix, namespace in own:
        bind(prefix, namespace, rename=False)
    for prefixes in dataset_prefixes:
        for prefix, namespace in prefixes.items():
            bind(prefix, str(namespace), rename=True)
    for prefix, namespace in defaults:
        bind(prefix, namespace, rename=False)


def _relabel(data: Graph, labels: dict, tag: str) -> list:
    """The dataset's triples, its labelled blank nodes renamed ``<tag>_<label>``."""
    renamed = {node: BNode(f"{tag}_{label.removeprefix('_:')}") for node, label in labels.items()}
    return [tuple(renamed.get(term, term) for term in triple) for triple in data]


def serialize_trig(project: Graph, split, datasets: list[tuple[str, Graph, dict, dict]],
                   literal_serializer: type) -> str:
    """A TriG document for a built project and its parsed datasets.

    ``split`` splits the project into its ontology and shapes graphs. Each dataset is
    ``(name, graph, prefixes, blank labels)``, as ``parse_instance_turtle`` returns them
    without source IDs.
    """
    ontology, shapes = split(project)
    names = graph_names(ontology_iri(project), [name for name, *_ in datasets])
    store = Memory()
    first = Graph(store=store, identifier=URIRef(names["ontology"]), bind_namespaces="none")
    _bind_prefixes(first, project, [prefixes for _, _, prefixes, _ in datasets])
    contexts = [first]
    for triple in ontology:
        first.add(triple)
    shapes_graph = Graph(store=store, identifier=URIRef(names["shapes"]), bind_namespaces="none")
    for triple in shapes:
        shapes_graph.add(triple)
    contexts.append(shapes_graph)
    for index, ((_, data, _, labels), name) in enumerate(zip(datasets, names["datasets"]), 1):
        graph = Graph(store=store, identifier=URIRef(name), bind_namespaces="none")
        for triple in _relabel(data, labels, f"d{index}"):
            graph.add(triple)
        contexts.append(graph)
    serializer = _serializer_class(literal_serializer)(first)
    serializer.contexts = contexts
    stream = BytesIO()
    serializer.serialize(stream)
    return stream.getvalue().decode("utf-8")
