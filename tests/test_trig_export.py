"""The project and all its datasets as one TriG document with named graphs (#69)."""

from __future__ import annotations

import json
import re

import rdflib
from rdflib import BNode, Dataset, Graph, Literal, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import RDF, SH, XSD

from test_mixed_rdf import FIXTURE, import_file, post, read_instances, server

trig_export = server.trig_export
EX = "https://example.org/building#"
GRAPHS = "https://example.org/building/graph/"


def export(project, datasets):
    status, body = post("/api/export-trig", json.dumps({"project": project, "datasets": datasets}).encode())
    assert status == 200, body
    return body.decode()


def read_trig(text: str) -> Dataset:
    # RDFLib normalizes literals while parsing unless told not to; keep lexical forms.
    saved, rdflib.NORMALIZE_LITERALS = rdflib.NORMALIZE_LITERALS, False
    try:
        return Dataset().parse(data=text, format="trig")
    finally:
        rdflib.NORMALIZE_LITERALS = saved


def named(dataset: Dataset) -> dict[str, Graph]:
    return {str(g.identifier): g for g in dataset.graphs() if len(g)}


def fixture_parts():
    response = import_file(FIXTURE.read_bytes())
    return response["project"], response["instances"]


def test_each_part_is_a_named_graph_with_its_statements():
    project, instances = fixture_parts()
    text = export(project, [{"name": "rooms.ttl", "turtle": instances}])
    graphs = named(read_trig(text))
    assert set(graphs) == {GRAPHS + "ontology", GRAPHS + "shapes", GRAPHS + "data/rooms"}
    ontology, shapes = server.generator.split_shapes(server.build_project(project))
    assert isomorphic(graphs[GRAPHS + "ontology"], ontology)
    assert isomorphic(graphs[GRAPHS + "shapes"], shapes)
    assert isomorphic(graphs[GRAPHS + "data/rooms"], read_instances(instances))
    assert not any(str(p).startswith(str(SH)) for _, p, _ in graphs[GRAPHS + "ontology"])


def test_lexical_forms_and_datatypes_are_kept():
    project, instances = fixture_parts()
    graph = named(read_trig(export(project, [{"name": "rooms.ttl", "turtle": instances}])))[GRAPHS + "data/rooms"]
    room = URIRef(EX + "room-101")
    value = {str(p).removeprefix(EX): o for p, o in graph.predicate_objects(room)}
    for name, lexical, datatype in (("capacity", "007", XSD.integer), ("inUse", "1", XSD.boolean),
                                    ("area", "20.00", XSD.decimal)):
        assert str(value[name]) == lexical and value[name].datatype == datatype
    assert Literal("会议室", lang="zh") in set(graph.objects(room, URIRef("http://www.w3.org/2000/01/rdf-schema#label")))


def test_blank_nodes_stay_distinct_between_datasets():
    project, _ = fixture_parts()
    turtle = '@prefix ex: <https://example.org/building#> .\nex:a ex:p _:b1 .\nex:b ex:p _:b1 .\n_:b1 ex:q "x" .\n'
    text = export(project, [{"name": "one.ttl", "turtle": turtle}, {"name": "two.ttl", "turtle": turtle}])
    one, two = (named(read_trig(text))[GRAPHS + f"data/{n}"] for n in ("one", "two"))
    first, second = next(one.objects(URIRef(EX + "a"))), next(two.objects(URIRef(EX + "a")))
    assert isinstance(first, BNode) and isinstance(second, BNode) and first != second
    # A node shared within a dataset keeps one identity, under a label naming the dataset.
    assert set(one.objects(None, URIRef(EX + "p"))) == {first}
    assert "_:d1_b1" in text and "_:d2_b1" in text
    assert isomorphic(one, read_instances(turtle)) and isomorphic(two, read_instances(turtle))


def test_nested_blank_nodes_and_lists_round_trip():
    project, _ = fixture_parts()
    turtle = ('@prefix ex: <http://other.example/> .\n'
              'ex:s ex:p [ ex:q ( 1 "2"^^<http://www.w3.org/2001/XMLSchema#integer> [ ex:r "007"^^<http://www.w3.org/2001/XMLSchema#integer> ] ) ] .\n'
              '[] ex:t "anonymous subject" .\n')
    graph = named(read_trig(export(project, [{"name": "lists.ttl", "turtle": turtle}])))[GRAPHS + "data/lists"]
    assert isomorphic(graph, read_instances(turtle))


def test_prefix_clashes_are_renamed_not_merged():
    project, _ = fixture_parts()
    other = '@prefix ex: <http://other.example/> .\n@prefix : <http://default.example/> .\nex:x :p ex:y .\n'
    same = '@prefix ex: <http://third.example/> .\nex:x ex:p ex:y .\n'
    text = export(project, [{"name": "a.ttl", "turtle": other}, {"name": "b.ttl", "turtle": same}])
    declared = re.findall(r"^@prefix ([^:]*): <([^>]*)> \.$", text, re.MULTILINE)
    prefixes = [p for p, _ in declared]
    assert len(prefixes) == len(set(prefixes)), declared
    assert dict(declared)["ex"] == EX  # the project keeps its own prefix
    assert {"http://other.example/", "http://third.example/"} <= {ns for _, ns in declared}
    graphs = named(read_trig(text))
    assert (URIRef("http://other.example/x"), URIRef("http://default.example/p"), URIRef("http://other.example/y")) in graphs[GRAPHS + "data/a"]
    assert (URIRef("http://third.example/x"), URIRef("http://third.example/p"), URIRef("http://third.example/y")) in graphs[GRAPHS + "data/b"]


def test_graph_names_are_unique_and_safe():
    names = trig_export.graph_names("https://e.org/onto#", ["a.ttl", "A.TTL", "a b/c.ttl", "", "a"])
    assert names["ontology"] == "https://e.org/onto/graph/ontology"
    assert names["shapes"] == "https://e.org/onto/graph/shapes"
    assert names["datasets"] == ["https://e.org/onto/graph/data/a", "https://e.org/onto/graph/data/A-2",
                                 "https://e.org/onto/graph/data/a%20b%2Fc", "https://e.org/onto/graph/data/dataset",
                                 "https://e.org/onto/graph/data/a-3"]
    without = trig_export.graph_names(None, ["x.ttl"])
    assert without == {"ontology": "urn:semantic-loom:graph:ontology", "shapes": "urn:semantic-loom:graph:shapes",
                       "datasets": ["urn:semantic-loom:graph:data:x"]}


def test_project_without_shapes_or_datasets_has_only_the_ontology_graph():
    project = {"metadata": {"ontoIRI": "https://e.org/onto/", "prefix": "ex"}, "classes": [{"id": "ex:A"}]}
    graphs = named(read_trig(export(project, [])))
    assert set(graphs) == {"https://e.org/onto/graph/ontology"}
    assert isomorphic(graphs["https://e.org/onto/graph/ontology"], server.build_project(project))


def test_kept_shacl_goes_to_the_shapes_graph():
    project, _ = fixture_parts()
    kept = ('@prefix sh: <http://www.w3.org/ns/shacl#> .\n@prefix ex: <https://example.org/building#> .\n'
            'ex:SparqlShape a sh:NodeShape ; sh:targetClass ex:Room ; sh:sparql [ sh:select "SELECT $this WHERE {}" ] .\n')
    graphs = named(read_trig(export({**project, "kept_shacl": [kept]}, [])))
    assert (URIRef(EX + "SparqlShape"), RDF.type, SH.NodeShape) in graphs[GRAPHS + "shapes"]


def test_invalid_requests_are_rejected():
    project, _ = fixture_parts()
    for body, message in (({"project": project, "datasets": [{"name": "bad.ttl", "turtle": "ex:a ex:b"}]}, "bad.ttl"),
                          ({"project": project, "datasets": [{"name": "x"}]}, "turtle"),
                          ({"project": project, "datasets": "x"}, "datasets"),
                          ({"datasets": []}, "project")):
        status, reply = post("/api/export-trig", json.dumps(body).encode())
        assert status == 400 and message in json.loads(reply)["error"], reply
