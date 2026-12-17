"""Nested shapes: _: rows and the or, and, xone and not columns (issue #55, docs/adr/0003)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from rdflib import BNode, Graph, URIRef
from rdflib.collection import Collection
from rdflib.compare import graph_diff, isomorphic, to_isomorphic
from rdflib.namespace import RDF, SH

ROOT = Path(__file__).resolve().parent.parent
EX = "https://example.org/onto#"
SPARQL = 'sh:sparql [ a sh:SPARQLConstraint ; sh:select "SELECT $this WHERE { $this <urn:loom:never> ?x }" ]'


def _module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = _module("generator_nested_shape_tests", "generator.py")


def ex(name: str) -> URIRef:
    return URIRef(EX + name)


def project(node_shapes=(), property_shapes=()) -> dict:
    """The ADR's example: a contact is an e-mail string or an address."""
    return {
        "format": "semantic-loom/1",
        "metadata": {"ontoIRI": "https://example.org/onto", "defaultPrefix": "ex", "prefixes": [f"ex={EX}"]},
        "classes": [{"id": "ex:Person"}, {"id": "ex:Address"}],
        "object_properties": [{"id": "ex:contact"}, {"id": "ex:knows"}],
        "data_properties": [{"id": "ex:name"}, {"id": "ex:city"}],
        "node_shapes": [{"id": "ex:PersonShape", "targetClass": ["ex:Person"]},
                        {"id": "_:contact-or-1", "datatype": "xsd:string", "pattern": "@"},
                        {"id": "_:contact-or-2", "class": ["ex:Address"]}, *node_shapes],
        "property_shapes": [{"shape": "ex:PersonShape", "path": "ex:contact", "or": ["_:contact-or-1", "_:contact-or-2"]},
                            *property_shapes],
    }


def contact_shape(graph: Graph):
    return next(n for n in graph.objects(ex("PersonShape"), SH.property) if (n, SH.path, ex("contact")) in graph)


def round_trip(value: dict) -> dict:
    graph = gen.build_from_rows(value)
    warnings: list[str] = []
    imported = gen.import_graph(graph, warnings)
    rebuilt = gen.build_from_rows(imported)
    if not isomorphic(graph, rebuilt):
        _, lost, added = graph_diff(to_isomorphic(graph), to_isomorphic(rebuilt))
        raise AssertionError(f"lost: {sorted(map(str, lost))}\nadded: {sorted(map(str, added))}")
    assert warnings == []
    return imported


def test_anonymous_rows_build_to_blank_nodes_in_an_rdf_list():
    graph = gen.build_from_rows(project())
    first, second = Collection(graph, graph.value(contact_shape(graph), SH["or"]))
    assert isinstance(first, BNode) and isinstance(second, BNode)
    assert set(graph.predicate_objects(first)) == {(SH.datatype, URIRef("http://www.w3.org/2001/XMLSchema#string")),
                                                   (SH.pattern, gen.Literal("@"))}
    assert (second, RDF.type, None) not in graph  # an anonymous shape gets no type


NESTED = [
    # and, xone and not on a node shape; a named node shape inside a list
    (({"id": "ex:Named", "nodeKind": "sh:IRI"},
      {"id": "ex:Other", "targetClass": ["ex:Address"], "and": ["ex:Named", "_:a"], "xone": ["_:x1", "_:x2"], "not": "_:n"},
      {"id": "_:a", "minLength": "2"}, {"id": "_:x1", "class": ["ex:Person"]}, {"id": "_:x2", "class": ["ex:Address"]},
      {"id": "_:n", "hasValue": "ex:nobody"}), ()),
    # a property condition (a _: property shape) and a nested not inside a member
    (({"id": "_:deep", "not": "_:deeper"}, {"id": "_:deeper", "datatype": "xsd:integer"}),
     ({"shape": "ex:PersonShape", "path": "ex:knows", "xone": ["_:deep", "_:cond"]},
      {"id": "_:cond", "path": "ex:name", "minCount": "1"})),
    # an anonymous node shape with its own property constraint, used by sh:node and a qualified value shape
    (({"id": "_:addr"}, {"id": "_:q", "class": ["ex:Address"]}),
     ({"shape": "_:addr", "path": "ex:city", "minCount": "1"},
      {"shape": "ex:PersonShape", "path": "ex:knows", "node": ["_:addr"], "qualifiedValueShape": "_:q",
       "qualifiedMinCount": "1"})),
]


@pytest.mark.parametrize("node_shapes, property_shapes", NESTED)
def test_nested_shapes_round_trip_through_import(node_shapes, property_shapes):
    round_trip(project(node_shapes, property_shapes))


def test_import_names_anonymous_shapes_after_their_parent():
    imported = round_trip(project())
    assert [r["id"] for r in imported["node_shapes"]] == ["ex:PersonShape", "_:contact-or-1", "_:contact-or-2"]
    assert imported["property_shapes"][0]["or"] == ["_:contact-or-1", "_:contact-or-2"]
    # Two shapes on the same path name their anonymous shapes apart.
    value = project(property_shapes=[{"shape": "ex:PersonShape", "path": "ex:contact", "not": "_:c"}],
                    node_shapes=[{"id": "_:c", "class": ["ex:Person"]}])
    value["property_shapes"][1]["minCount"] = "1"
    ids = sorted(r["id"] for r in round_trip(value)["node_shapes"] if r["id"].startswith("_:"))
    assert ids == ["_:contact-not", "_:contact-or-1", "_:contact-or-2"]


@pytest.mark.parametrize("change, message", [
    (lambda v: v["property_shapes"].append({"shape": "ex:PersonShape", "path": "ex:knows", "or": ["_:contact-or-1"]}),
     "is used 2 times"),
    (lambda v: v["node_shapes"][1].update(targetClass=["ex:Person"]), "has a target"),
    (lambda v: v["property_shapes"][0].update(**{"or": ["_:contact-or-1", "_:missing"]}), "'_:missing' is not an anonymous shape"),
    (lambda v: v["node_shapes"][1].update(id="_:bad label"), "an anonymous shape id is"),
    (lambda v: v["node_shapes"].extend([{"id": "ex:A", "node": ["ex:B"]}, {"id": "ex:B", "not": "ex:A"}]), "cycle"),
    (lambda v: v["node_shapes"].extend([{"id": "_:p", "not": "_:q"}, {"id": "_:q", "not": "_:p"}]), "cycle"),
])
def test_reference_errors(change, message):
    value = project()
    change(value)
    with pytest.raises(ValueError) as caught:
        gen.build_from_rows(value)
    assert message in str(caught.value)


def test_an_unused_anonymous_shape_warns():
    value = project(node_shapes=[{"id": "_:spare", "class": ["ex:Person"]}])
    warnings: list[str] = []
    gen.build_from_rows(value, warnings)
    assert any("'_:spare' is not used by any shape" in w for w in warnings)


def test_validation_runs_the_logical_combination():
    data = Graph().parse(data=f"""@prefix ex: <{EX}> .
        ex:ann a ex:Person ; ex:contact "ann@example.org" .
        ex:bob a ex:Person ; ex:contact ex:home . ex:home a ex:Address .
        ex:cid a ex:Person ; ex:contact "no address" .""", format="turtle")
    report = gen.validate_sources(project(), data, [], include_ontology=False)
    assert [(r["focusNode"], r["constraint"]) for r in report["results"]] == [("ex:cid", "Or")]
    assert report["results"][0]["shape"] == {"sheet": "property_shapes", "row": 1}


def test_a_shared_or_unsupported_member_keeps_the_whole_shape_in_the_rule_file():
    graph = Graph().parse(data=f"""
        @prefix ex: <{EX}> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix sh: <http://www.w3.org/ns/shacl#> . @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
        <https://example.org/onto> a owl:Ontology . ex:Person a owl:Class . ex:contact a owl:ObjectProperty .
        ex:Kept a sh:NodeShape ; sh:targetClass ex:Person ; sh:or ( [ sh:datatype xsd:string ] [ sh:class ex:Person ] ) .
        ex:Odd a sh:NodeShape ; sh:targetClass ex:Person ;
            sh:property [ sh:path ex:contact ; sh:or ( [ sh:datatype xsd:string ] [ sh:not [ {SPARQL} ] ] ) ] .
        ex:Shared a sh:NodeShape ; sh:targetClass ex:Person ; sh:or ( _:s [ sh:class ex:Person ] ) ; sh:not _:s .
        _:s sh:datatype xsd:string .
    """, format="turtle")
    parts = gen.split_mixed_graph(graph)
    ids = sorted(r["id"] for r in parts["project"]["node_shapes"])
    # Odd keeps its target; its property shape leaves with every member. Shared leaves whole.
    assert ids == ["_:Kept-or-1", "_:Kept-or-2", "ex:Kept", "ex:Odd"]
    assert parts["project"]["property_shapes"] == []
    gen.build_from_rows(parts["project"])
    rules = gen.subgraph(graph, parts["rules"])
    assert (None, SH.sparql, None) in rules and (ex("Shared"), SH["not"], None) in rules


def test_a_typed_anonymous_member_is_read_and_built_without_its_type():
    graph = Graph().parse(data=f"""
        @prefix ex: <{EX}> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        <https://example.org/onto> a owl:Ontology . ex:Person a owl:Class .
        ex:S a sh:NodeShape ; sh:targetClass ex:Person ; sh:not [ a sh:NodeShape ; sh:class ex:Person ] .
    """, format="turtle")
    warnings: list[str] = []
    imported = gen.import_graph(graph, warnings)
    assert imported["node_shapes"][0]["not"] == "_:S-not" and warnings == []
    assert len(gen.build_from_rows(imported)) == len(graph) - 1



def test_a_named_shape_that_another_shape_uses_needs_no_target():
    value = project(node_shapes=[{"id": "ex:Named", "nodeKind": "sh:IRI"}, {"id": "ex:Used", "nodeKind": "sh:IRI"},
                                 {"id": "ex:Idle", "nodeKind": "sh:IRI"}])
    value["node_shapes"][0]["and"] = ["ex:Named"]
    value["property_shapes"][0]["node"] = ["ex:Used"]
    warnings: list[str] = []
    gen.build_from_rows(value, warnings)
    assert [w for w in warnings if "has no target" in w] == [
        "node_shapes row 6: node shape 'ex:Idle' has no target (targetClass, targetNode, targetSubjectsOf or "
        "targetObjectsOf), so it checks nothing"]
