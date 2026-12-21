"""TriG datasets: the graph listing and selection API, and .trig read as a union elsewhere (#67)."""

from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path

import pytest
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import OWL, RDF, XSD

ROOT = Path(__file__).resolve().parent.parent
EX = "https://example.org/building#"


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


gen = module("trig_generator", "generator.py")
server = module("trig_server", "gui-server.py")

DATASET = """@prefix ex: <https://example.org/building#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix unused: <https://example.org/unused#> .

ex:room-1 a ex:Room ; ex:area 007 ; ex:height 2.50 ; ex:door _:door .

GRAPH ex:schema {
    ex:Room a owl:Class .
    ex:area a owl:DatatypeProperty .
    ex:RoomShape a sh:NodeShape ; sh:targetClass ex:Room ;
        sh:property [ sh:path ex:area ; sh:minCount 1 ] .
    ex:room-2 a ex:Room .
}

[] { _:door ex:width "0.90"^^xsd:decimal ; ex:label "Tür"@de . }

_:named { ex:room-3 a ex:Room ; ex:volume +1.0E2 . }

[] { ex:room-4 a ex:Room . }

{ ex:room-5 a ex:Room . }
""".encode()


class Request:
    """A handler driven in memory."""
    _send_json = server.Handler._send_json

    def __init__(self, path, body, headers=None):
        self.path = path
        self.headers = {"Content-Length": str(len(body)), "X-Semantic-Loom": "1", **(headers or {})}
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()

    def send_response(self, status):
        self.status = status

    def send_header(self, name, value):
        pass

    def end_headers(self):
        pass

    def send_error(self, status):
        self.status = status


def post(path, body, headers=None):
    request = Request(path, body, headers)
    server.Handler.do_POST(request)
    return request.status, json.loads(request.wfile.getvalue())


def listing(body=DATASET):
    status, value = post("/api/trig", body)
    assert status == 200, value
    return value["graphs"]


def selected(indices, body=DATASET) -> str:
    status, value = post(f"/api/trig?select={indices}", body)
    assert status == 200, value
    assert set(value) == {"turtle"}
    return value["turtle"]


def instances(text: str) -> Graph:
    return server.parse_instance_turtle(text.encode())[0]


# ---- POST /api/trig: listing --------------------------------------------------------------


def test_listing_has_the_default_graph_first_then_named_graphs_in_source_order():
    graphs = listing()
    assert [g["name"] for g in graphs] == ["", EX + "schema", "_:g1", "_:named", "_:g2"]
    assert all(set(g) == {"name", "ontology", "shapes", "instances", "total"} for g in graphs)
    # The unnamed { } block adds to the default graph.
    assert graphs[0] == {"name": "", "ontology": 0, "shapes": 0, "instances": 5, "total": 5}
    assert [g["total"] for g in graphs[2:]] == [2, 2, 1]


def test_each_graph_is_classified_on_its_own():
    schema = listing()[1]
    assert schema["shapes"] == 5  # the shape, its target, its property and the property shape's two
    assert schema["instances"] == 1  # ex:room-2
    assert schema["ontology"] == 2
    assert schema["ontology"] + schema["shapes"] + schema["instances"] == schema["total"] == 8


def test_reparsing_gives_the_same_names_and_order_including_blank_graph_names():
    assert listing() == listing()
    first, second = gen.parse_trig(DATASET), gen.parse_trig(DATASET)
    assert first.names == second.names
    assert gen.parse_trig(b"[] { <urn:a> <urn:p> 1 } _:g1 { <urn:b> <urn:p> 2 } [] { <urn:c> <urn:p> 3 }").names == [
        "", "_:g2", "_:g1", "_:g3"]  # generated names skip a label the source uses


def test_a_named_graph_written_twice_is_one_graph_at_its_first_place():
    data = b"<urn:g> { <urn:a> <urn:p> 1 } <urn:h> { <urn:a> <urn:p> 2 } GRAPH <urn:g> { <urn:a> <urn:p> 3 }"
    graphs = listing(data)
    assert [(g["name"], g["total"]) for g in graphs] == [("", 0), ("urn:g", 2), ("urn:h", 1)]


def test_empty_and_plain_documents():
    assert listing(b"") == [{"name": "", "ontology": 0, "shapes": 0, "instances": 0, "total": 0}]
    assert listing(b"<urn:a> <urn:p> <urn:b> .")[0]["total"] == 1
    assert [g["name"] for g in listing(b"<urn:g> { }")] == ["", "urn:g"]


@pytest.mark.parametrize("body", [b"<urn:g> { <urn:a> <urn:p> ", b"<urn:g> { <urn:g2> { } }",
                                  b"<urn:a> <urn:p> .", b'"x" <urn:p> <urn:o> .', b"\xff\xfe"])
def test_invalid_trig_is_a_400(body):
    status, value = post("/api/trig", body)
    assert status == 400 and value["error"]


def test_header_and_size_limits():
    status, _ = post("/api/trig", DATASET, {"X-Semantic-Loom": "0"})
    assert status == 403
    status, _ = post("/api/trig", DATASET, {"Content-Length": str(server.MAX_BODY + 1)})
    assert status == 413


# ---- POST /api/trig?select=...: the union of the selected graphs ---------------------------


def test_selection_keeps_lexical_forms_prefixes_and_shared_blank_nodes():
    text = selected("0,2")
    assert text.startswith("@prefix ex: <https://example.org/building#> .")
    graph = instances(text)
    room = URIRef(EX + "room-1")
    assert (room, URIRef(EX + "area"), Literal("007", datatype=XSD.integer, normalize=False)) in graph
    assert str(graph.value(room, URIRef(EX + "height"))) == "2.50"
    door = graph.value(room, URIRef(EX + "door"))
    assert isinstance(door, BNode)  # the default graph and _:g1 share the blank node
    assert str(graph.value(door, URIRef(EX + "width"))) == "0.90"
    assert graph.value(door, URIRef(EX + "label")) == Literal("Tür", lang="de")
    assert len(graph) == 7


def test_selection_order_and_duplicates_do_not_matter():
    assert isomorphic(instances(selected("3,1")), instances(selected("1,3,1")))
    assert str(instances(selected("3")).value(URIRef(EX + "room-3"), URIRef(EX + "volume"))) == "+1.0E2"


def test_selecting_every_graph_is_the_whole_union():
    union = gen.parse_trig(DATASET).union()
    assert len(union) == sum(g["total"] for g in listing())
    assert isomorphic(instances(selected("0,1,2,3,4")), union)


@pytest.mark.parametrize("query", ["select=", "select=5", "select=-1", "select=a", "select=0,,1",
                                   "select=0&select=1"])
def test_bad_selections_are_a_400(query):
    status, value = post(f"/api/trig?{query}", DATASET)
    assert status == 400 and value["error"]


# ---- .trig as the union of its graphs where .ttl works -------------------------------------


def trig_of(turtle: str, graph: str = "<urn:x-test:g>") -> str:
    """The Turtle file's statements in one named graph, its prefixes kept outside."""
    lines = turtle.splitlines()
    head = [line for line in lines if line.startswith("@prefix")]
    body = [line for line in lines if not line.startswith("@prefix")]
    return "\n".join(head) + f"\n{graph} {{\n" + "\n".join(body) + "\n}\n"


def test_load_rdf_reads_a_trig_file_as_the_union(tmp_path):
    path = tmp_path / "data.trig"
    path.write_bytes(DATASET)
    graph = gen.load_rdf(path)
    assert len(graph) == 18
    assert (URIRef(EX + "Room"), RDF.type, OWL.Class) in graph
    assert dict(graph.namespaces())["ex"] == URIRef(EX)


def test_load_rdf_resolves_relative_iris_against_the_file(tmp_path):
    path = tmp_path / "rel.trig"
    path.write_text("<g> { <a> <p> <b> . }", encoding="utf-8")
    subject = next(iter(gen.load_rdf(path).subjects()))
    assert subject == URIRef(tmp_path.resolve().as_uri() + "/a")


def test_cli_imports_a_trig_ontology_like_its_turtle(tmp_path, capsys):
    core = (ROOT / "tests/fixtures/core.ttl").read_text(encoding="utf-8")
    (tmp_path / "core.trig").write_text(trig_of(core), encoding="utf-8")
    assert gen.main([str(ROOT / "tests/fixtures/core.ttl"), str(tmp_path / "from-ttl.json")]) == 0
    assert gen.main([str(tmp_path / "core.trig"), str(tmp_path / "from-trig.json")]) == 0
    assert json.loads((tmp_path / "from-trig.json").read_text()) == json.loads((tmp_path / "from-ttl.json").read_text())


def test_cli_validates_trig_data(tmp_path, capsys):
    data = (ROOT / "tests/fixtures/shacl-rooms.ttl").read_text(encoding="utf-8")
    (tmp_path / "rooms.trig").write_text(trig_of(data), encoding="utf-8")
    assert gen.main([str(ROOT / "data/example.xlsx"), str(tmp_path / "a.ttl"),
                     "--validate-data", str(ROOT / "tests/fixtures/shacl-rooms.ttl")]) == 3
    expected = capsys.readouterr().out.splitlines()[2:]
    assert gen.main([str(ROOT / "data/example.xlsx"), str(tmp_path / "b.ttl"),
                     "--validate-data", str(tmp_path / "rooms.trig")]) == 3
    assert capsys.readouterr().out.splitlines()[2:] == expected


def test_cli_writes_trig_output(tmp_path, capsys):
    assert gen.main([str(ROOT / "data/example.json"), str(tmp_path / "out.trig"), "--format", "trig",
                     "--no-catalog"]) == 0
    assert len(gen.load_rdf(tmp_path / "out.trig")) == len(gen.build(ROOT / "data/example.json"))


def test_imported_trig_ontology_terms(tmp_path):
    core = (ROOT / "tests/fixtures/core.ttl").read_text(encoding="utf-8")
    path = tmp_path / "core.trig"
    path.write_text(trig_of(core), encoding="utf-8")
    iri = "https://example.org/onto/core/"
    project = {"metadata": {"prefix": "ex", "ontoIRI": "https://example.org/o/", "importsOnto": [f"core={iri}"]}}
    from_trig = gen.imported_terms(project, gen.ImportResolver({iri: path}))
    from_ttl = gen.imported_terms(project, gen.ImportResolver({iri: ROOT / "tests/fixtures/core.ttl"}))
    assert from_trig[0]["status"] == "loaded" and from_trig[0]["terms"] == from_ttl[0]["terms"]


SHAPES_TTL = """@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/building#> .
ex:RoomShape a sh:NodeShape ; sh:targetClass ex:Room ;
    sh:property [ sh:path ex:area ; sh:minCount 1 ] .
"""
PROJECT = {"metadata": {"title": "T", "prefix": "ex", "ontoIRI": "https://example.org/building#"},
           "classes": [{"id": "ex:Room"}]}


def test_rule_files_may_be_trig():
    data = gen.graph_from_statements([[EX + "r", str(RDF.type), EX + "Room"]])
    ttl = gen.validate_sources(PROJECT, data, [{"id": "r", "format": "ttl", "text": SHAPES_TTL}])
    trig = gen.validate_sources(PROJECT, data, [{"id": "r", "format": "trig", "text": trig_of(SHAPES_TTL)}])
    assert trig["sources"][0]["status"] == "ok"
    assert trig["results"] == ttl["results"] and trig["total"] == 1


def test_validate_shacl_and_import_accept_trig():
    project = {**PROJECT, "property_shapes": [{"id": "ex:RoomAreaShape", "targetClass": "ex:Room",
                                                "path": "ex:area", "minCount": "1"}]}
    data = "<urn:g> { <https://example.org/building#r> a <https://example.org/building#Room> . }"
    report = server.validate_shacl({"project": project, "data": data, "format": "trig"})
    assert report["total"] == 1 and report["dataTriples"] == 1

    mixed = (ROOT / "tests/fixtures/mixed-building.ttl").read_text(encoding="utf-8")
    status, ttl = post("/api/import?format=ttl", mixed.encode())
    assert status == 200
    status, trig = post("/api/import?format=trig", trig_of(mixed).encode())
    assert status == 200, trig
    assert trig["counts"] == ttl["counts"] and trig["project"] == ttl["project"]


def test_named_graph_can_use_rdflib_internal_default_iri():
    data = gen.parse_trig("""
        { <urn:s> <urn:p> "default" }
        <urn:x-rdflib:default> { <urn:s> <urn:p> "named" }
    """)
    assert data.names == ["", "urn:x-rdflib:default"]
    assert list(data.select([0]).objects()) == [Literal("default")]
    assert list(data.select([1]).objects()) == [Literal("named")]
