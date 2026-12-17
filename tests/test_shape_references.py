"""Shapes that refer to named node shapes: sh:node and sh:qualifiedValueShape (issue #54)."""

from __future__ import annotations

import importlib.util
from copy import deepcopy
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.compare import graph_diff, isomorphic, to_isomorphic
from rdflib.namespace import SH

ROOT = Path(__file__).resolve().parent.parent
EX = "https://example.org/onto#"


def _module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = _module("references_generator", "generator.py")
server = _module("references_server", "gui-server.py")


def ex(name: str) -> URIRef:
    return URIRef(EX + name)


def project(**qualified) -> dict:
    return {
        "format": "semantic-loom/1",
        "metadata": {"ontoIRI": "https://example.org/onto", "defaultPrefix": "ex", "prefixes": [f"ex={EX}"]},
        "classes": [{"id": "ex:Person"}, {"id": "ex:Address"}, {"id": "ex:Room"}],
        "object_properties": [{"id": "ex:address"}, {"id": "ex:room"}],
        "data_properties": [{"id": "ex:city", "range_datatype": "xsd:string"}],
        "node_shapes": [
            {"id": "ex:PersonShape", "targetClass": ["ex:Person"], "node": ["ex:BaseShape"]},
            {"id": "ex:BaseShape", "nodeKind": "sh:IRI"},
            {"id": "ex:BigRoomShape", "class": ["ex:Room"]},
        ],
        "property_shapes": [
            {"shape": "ex:PersonShape", "path": "ex:address", "node": ["ex:CityShape"]},
            {"shape": "ex:PersonShape", "path": "ex:room", "qualifiedValueShape": "ex:BigRoomShape",
             "qualifiedMinCount": "1", "qualifiedMaxCount": "2", "qualifiedValueShapesDisjoint": "true", **qualified},
        ],
    }


def with_city(value: dict) -> dict:
    value["node_shapes"].append({"id": "ex:CityShape", "datatype": "xsd:string"})
    return value


def full() -> dict:
    return with_city(project())


def build(value: dict):
    return gen.build_from_rows(value)


def error(value: dict) -> str:
    with pytest.raises(ValueError) as caught:
        build(value)
    return str(caught.value)


def round_trip(graph):
    warnings: list[str] = []
    imported = gen.import_graph(graph, warnings)
    rebuilt = gen.build_from_rows(imported)
    if not isomorphic(graph, rebuilt):
        _, lost, added = graph_diff(to_isomorphic(graph), to_isomorphic(rebuilt))
        raise AssertionError(f"lost: {sorted(map(str, lost))}\nadded: {sorted(map(str, added))}")
    assert warnings == []
    return imported


def test_node_and_qualified_value_shape_triples():
    graph = build(full())
    assert (ex("PersonShape"), SH.node, ex("BaseShape")) in graph
    room = next(n for n in graph.objects(ex("PersonShape"), SH.property) if (n, SH.path, ex("room")) in graph)
    assert (room, SH.qualifiedValueShape, ex("BigRoomShape")) in graph
    assert (room, SH.qualifiedMinCount, Literal(1)) in graph and (room, SH.qualifiedMaxCount, Literal(2)) in graph
    assert (room, SH.qualifiedValueShapesDisjoint, Literal(True)) in graph
    address = next(n for n in graph.objects(ex("PersonShape"), SH.property) if (n, SH.path, ex("address")) in graph)
    assert (address, SH.node, ex("CityShape")) in graph


@pytest.mark.parametrize("change, text", [
    ({"qualifiedValueShape": "ex:Nowhere"}, "qualifiedValueShape: 'ex:Nowhere' is not a node shape of this project"),
    ({"qualifiedValueShape": "ex:Person"}, "is not a node shape"),
    ({"qualifiedValueShape": "", "qualifiedMaxCount": "2"}, "needs a qualifiedValueShape"),
    ({"qualifiedMinCount": "-1"}, "qualifiedMinCount: expected a non-negative integer"),
    ({"qualifiedValueShapesDisjoint": "maybe"}, "expected true or false"),
])
def test_qualified_value_shape_errors(change, text):
    message = error(with_city(project(**change)))
    assert "property_shapes row 2" in message and text in message


def test_node_must_name_a_node_shape_of_the_project():
    value = full()
    value["property_shapes"][0]["node"] = ["ex:Nowhere"]
    assert "node: 'ex:Nowhere' is not a node shape of this project" in error(value)
    value = full()
    value["node_shapes"][0]["node"] = ["ex:address"]
    assert "node_shapes row 1" in error(value)


def test_a_qualified_value_shape_without_counts_is_a_warning():
    value = full()
    value["property_shapes"][1].update(qualifiedMinCount="", qualifiedMaxCount="")
    warnings: list[str] = []
    gen.build_from_rows(value, warnings)
    assert any("qualifiedValueShape but no qualifiedMinCount or qualifiedMaxCount" in w for w in warnings)


def test_qualified_counts_that_cannot_hold_warn():
    value = full()
    value["property_shapes"][1].update(qualifiedMinCount="3", qualifiedMaxCount="2")
    warnings: list[str] = []
    gen.build_from_rows(value, warnings)
    assert any("qualifiedMinCount 3 > qualifiedMaxCount 2" in w for w in warnings)


def test_import_round_trips_references():
    imported = round_trip(build(full()))
    person = next(r for r in imported["node_shapes"] if r["id"] == "ex:PersonShape")
    assert person["node"] == ["ex:BaseShape"]
    room = next(r for r in imported["property_shapes"] if r["path"] == "ex:room")
    assert (room["qualifiedValueShape"], room["qualifiedMinCount"], room["qualifiedMaxCount"],
            room["qualifiedValueShapesDisjoint"]) == ("ex:BigRoomShape", "1", "2", "true")


DATA = """@prefix ex: <https://example.org/onto#> .
ex:ann a ex:Person ; ex:room ex:r1 .
ex:r1 a ex:Room . ex:r2 a ex:Room . ex:r3 a ex:Room . ex:r4 a ex:Person .
ex:bob a ex:Person ; ex:room ex:r1, ex:r2, ex:r3 .
ex:cid a ex:Person ; ex:room ex:r4 .
"""


def results(value: dict, data: str = DATA) -> list:
    return server.validate_shacl({"project": value, "data": data, "format": "ttl"})["results"]


def test_pyshacl_checks_node():
    value = full()
    value["node_shapes"][1] = {"id": "ex:BaseShape", "nodeKind": "sh:BlankNode"}
    found = [r for r in results(value) if r["constraint"] == "Node"]
    assert {r["focusNode"] for r in found} == {"ex:ann", "ex:bob", "ex:cid", "ex:r4"}


def test_pyshacl_checks_qualified_counts():
    value = full()
    value["node_shapes"][0].pop("node")
    found = {(r["focusNode"], r["constraint"]) for r in results(value)}
    assert ("ex:bob", "QualifiedMaxCount") in found     # three rooms, at most two
    assert ("ex:cid", "QualifiedMinCount") in found     # r4 is no room
    assert not {f for f in found if f[0] == "ex:ann"}
    assert ("ex:r4", "QualifiedMinCount") in found


def test_import_maps_references_to_anonymous_shapes_to_rows():
    graph = Graph().parse(data="""
        @prefix ex: <https://example.org/onto#> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        <https://example.org/onto> a owl:Ontology . ex:Room a owl:Class . ex:Person a owl:Class .
        ex:room a owl:ObjectProperty .
        ex:OneShape a sh:NodeShape ; sh:targetClass ex:Person ; sh:node [ sh:class ex:Room ] .
        ex:TwoShape a sh:NodeShape ; sh:targetClass ex:Person ;
            sh:property [ sh:path ex:room ; sh:qualifiedValueShape [ sh:class ex:Room ] ; sh:qualifiedMinCount 1 ] .
        ex:FineShape a sh:NodeShape ; sh:targetClass ex:Person ; sh:node ex:KeptShape .
        ex:KeptShape a sh:NodeShape ; sh:nodeKind sh:IRI .
    """, format="turtle")
    # Since #55 an anonymous shape used in one place is a _: row, so nothing goes to a rule file.
    parts = gen.split_mixed_graph(graph)
    assert parts["rules"] == set()
    rows = {r["id"]: r for r in parts["project"]["node_shapes"]}
    assert rows["ex:OneShape"]["node"] == ["_:OneShape-node-1"] and rows["_:OneShape-node-1"]["class"] == ["ex:Room"]
    [room] = parts["project"]["property_shapes"]
    assert room["qualifiedValueShape"] == "_:room-qualified" and rows["_:room-qualified"]["class"] == ["ex:Room"]


def test_a_shape_leaves_the_sheets_with_the_shape_it_refers_to():
    graph = Graph().parse(data="""
        @prefix ex: <https://example.org/onto#> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        <https://example.org/onto> a owl:Ontology . ex:Room a owl:Class . ex:Person a owl:Class .
        ex:room a owl:ObjectProperty .
        ex:A a sh:NodeShape ; sh:targetClass ex:Person ; sh:node ex:B ; sh:property [ sh:path ex:room ; sh:node ex:B ] .
        ex:B a sh:NodeShape ; sh:node ex:C .
        ex:C a sh:NodeShape ; sh:sparql [ a sh:SPARQLConstraint ; sh:select "SELECT $this WHERE { $this <urn:loom:never> ?x }" ] .
        ex:D a sh:NodeShape ; sh:targetClass ex:Room ; sh:nodeKind sh:IRI .
    """, format="turtle")
    parts = gen.split_mixed_graph(graph)
    assert [r["id"] for r in parts["project"]["node_shapes"]] == ["ex:D"]
    assert parts["project"]["property_shapes"] == []
    rules = gen.subgraph(graph, parts["rules"])
    assert (ex("A"), SH.node, ex("B")) in rules and (ex("B"), SH.node, ex("C")) in rules
    assert (ex("C"), SH.sparql, None) in rules and (ex("D"), None, None) not in rules
    assert parts["unassigned"] == set()
