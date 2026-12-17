"""SHACL the shape sheets cannot hold is imported as a rule file the project binds (issue #50)."""

from __future__ import annotations

import importlib.util
from collections import Counter
from pathlib import Path

from rdflib import Graph, URIRef
from rdflib.namespace import SH

ROOT = Path(__file__).resolve().parent.parent


def _module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = _module("generator_unsupported_shacl_tests", "generator.py")
server = _module("gui_server_unsupported_shacl_tests", "gui-server.py")

SOURCE = """
@prefix ex: <https://example.org/onto#> .
@prefix bot: <https://w3id.org/bot#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

<https://example.org/onto> a owl:Ontology .
ex:Room a owl:Class .
ex:Person a owl:Class .
ex:Address a owl:Class .
bot:hasSpace a owl:ObjectProperty .
ex:name a owl:DatatypeProperty .
ex:email a owl:DatatypeProperty .
ex:address a owl:ObjectProperty .
ex:city a owl:DatatypeProperty .

# Partly mappable: the property shape with SHACL-SPARQL leaves, the rest stays editable.
ex:RoomShape a sh:NodeShape ; sh:targetClass ex:Room ;
    sh:property [ sh:path ex:name ; sh:minCount 1 ] ,
                [ sh:path [ sh:inversePath bot:hasSpace ] ; sh:minCount 1 ;
                  sh:sparql [ a sh:SPARQLConstraint ; sh:select "SELECT $this WHERE { $this <urn:loom:never> ?x }" ] ] ,
                ex:NameShape .
ex:NameShape a sh:PropertyShape ; sh:path ex:name ; sh:maxCount 1 .

# A closed shape needs the path from its unsupported property shape.
ex:PersonShape a sh:NodeShape ; sh:targetClass ex:Person ; sh:closed true ;
    sh:ignoredProperties ( <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> ) ;
    sh:property [ sh:path ex:name ; sh:datatype xsd:string ; sh:sparql [ a sh:SPARQLConstraint ; sh:select "SELECT $this WHERE { $this <urn:loom:never> ?x }" ] ] ,
                [ sh:path ex:email ] , [ sh:path ex:address ] .

# Two property shapes with SHACL-SPARQL, one with sh:or, one with sh:or and sh:node to a named shape that keeps its own target.
ex:EmailShape a sh:NodeShape ; sh:targetClass ex:Person ;
    sh:property [ sh:path ex:email ; sh:or ( [ sh:datatype xsd:string ] [ sh:nodeKind sh:IRI ] ) ; sh:sparql [ a sh:SPARQLConstraint ; sh:select "SELECT $this WHERE { $this <urn:loom:never> ?x }" ] ] ,
                [ sh:path ex:address ; sh:node ex:AddressShape ; sh:or ( [ sh:class ex:Address ] [ sh:nodeKind sh:IRI ] ) ;
                  sh:sparql [ a sh:SPARQLConstraint ; sh:select "SELECT $this WHERE { $this <urn:loom:never> ?x }" ] ] .
ex:AddressShape a sh:NodeShape ; sh:targetClass ex:Address ;
    sh:property [ sh:path ex:city ; sh:minCount 1 ] .

ex:Plain a sh:NodeShape ; sh:targetClass ex:Room ; sh:property [ sh:path ex:name ; sh:maxCount 3 ] .
"""

DATA = """
@prefix ex: <https://example.org/onto#> .
@prefix bot: <https://w3id.org/bot#> .
ex:r1 a ex:Room .
ex:r2 a ex:Room ; ex:name "A", "B" .
ex:s bot:hasSpace ex:r2 .
ex:p1 a ex:Person ; ex:name "P" ; ex:email 42 ; ex:address ex:a1 ; ex:age 3 .
ex:a1 a ex:Address .
"""


def split():
    graph = Graph().parse(data=SOURCE, format="turtle")
    return graph, gen.split_mixed_graph(graph)


def rows(project) -> list:
    return sorted([row["id"] for row in project["node_shapes"]] +
                  [row["id"] or f'{row["shape"]} {row["path"]}' for row in project["property_shapes"]])


def outcome(report) -> Counter:
    """What a run found, independent of which source found it."""
    return Counter((r["focusId"], r["path"], r["constraint"], r["valueId"]) for r in report["results"])


def test_shapes_with_unmapped_shacl_leave_the_sheets_whole():
    _, parts = split()
    assert rows(parts["project"]) == sorted([
        "ex:AddressShape", "ex:AddressShape ex:city", "ex:EmailShape", "ex:NameShape", "ex:Plain",
        "ex:Plain ex:name", "ex:RoomShape", "ex:RoomShape ex:name"])
    room = next(row for row in parts["project"]["node_shapes"] if row["id"] == "ex:RoomShape")
    assert room["property"] == ["ex:NameShape"]
    assert parts["unassigned"] == set()
    every = ("ontology", "shapes", "kept", "instances", "unassigned")
    assert sum(len(parts[k]) for k in every) == len(set().union(*(parts[k] for k in every)))  # each statement once


def test_the_rule_file_runs_on_its_own_and_keeps_the_source_prefixes():
    graph, parts = split()
    text = gen.serialize_turtle(gen.subgraph(graph, parts["rules"]), lexical=True)
    assert "@prefix bot: <https://w3id.org/bot#>" in text and "@prefix owl:" not in text
    rules = Graph().parse(data=text, format="turtle")
    ex = "https://example.org/onto#"
    # The owner's link and target come along; the referred shape comes without its target.
    assert (URIRef(ex + "RoomShape"), SH.targetClass, URIRef(ex + "Room")) in rules
    assert (URIRef(ex + "AddressShape"), SH.property, None) in rules
    assert (URIRef(ex + "AddressShape"), SH.targetClass, None) not in rules
    assert (URIRef(ex + "PersonShape"), SH.closed, None) in rules


def test_project_and_rule_file_find_what_the_original_file_finds():
    graph, parts = split()
    data = Graph().parse(data=DATA, format="turtle")
    rules = gen.serialize_turtle(gen.subgraph(graph, parts["rules"]), lexical=True)
    original = gen.validate_sources(parts["project"], data, [{"id": "src", "name": "src", "format": "ttl", "text": SOURCE}],
                                    include_ontology=False, project_shapes=False)
    imported = gen.validate_sources(parts["project"], data, [{"id": "kept", "name": "kept", "format": "ttl", "text": rules}],
                                    include_ontology=False)
    assert outcome(original)  # the data breaks rules of every kind
    constraints = {key[2] for key in outcome(original)}
    assert {"MinCount", "MaxCount", "Closed", "Or", "Node"} <= constraints
    assert outcome(imported) == outcome(original)


def test_a_fully_mapped_file_gets_no_rule_file():
    graph = Graph().parse(data="""
        @prefix ex: <https://example.org/onto#> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
        @prefix sh: <http://www.w3.org/ns/shacl#> .
        <https://example.org/onto> a owl:Ontology . ex:Room a owl:Class . ex:name a owl:DatatypeProperty .
        ex:RoomShape a sh:NodeShape ; sh:targetClass ex:Room ; sh:property [ sh:path ex:name ; sh:minCount 1 ] .
    """, format="turtle")
    parts = gen.split_mixed_graph(graph)
    assert parts["rules"] == set() and len(parts["project"]["property_shapes"]) == 1


def test_import_endpoint_returns_the_rule_file():
    result = server.import_mixed(SOURCE.encode(), "turtle")
    assert result["counts"]["rules"] > 0
    assert "sh:inversePath bot:hasSpace" in result["rules"]
    assert result["counts"]["unassigned"] == 0
