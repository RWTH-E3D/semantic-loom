"""The SHACL import keeps aside in a rule file is exported with the shapes again (#34)."""

from __future__ import annotations

import importlib.util
import json
import threading
import urllib.request
from pathlib import Path

import pytest
from rdflib import Graph, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import RDF, SH

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "unsupported-shacl.ttl"


def _module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = _module("generator_kept_shacl_tests", "generator.py")
server = _module("server_kept_shacl_tests", "gui-server.py")

# A shape that refers to a named shape with its own blank property shape: the rule file repeats
# that definition, which the export must not hold twice.
SOURCE = """
@prefix ex: <https://example.org/onto#> . @prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix sh: <http://www.w3.org/ns/shacl#> . @prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix q: <https://example.org/quality#> .
<https://example.org/onto> a owl:Ontology .
ex:Person a owl:Class . ex:Address a owl:Class .
ex:address a owl:ObjectProperty . ex:city a owl:DatatypeProperty . ex:name a owl:DatatypeProperty .
ex:PersonShape a sh:NodeShape ; sh:targetClass ex:Person ;
    sh:property [ sh:path ex:name ; sh:minCount 1 ] ,
                [ sh:path ex:address ; sh:node ex:AddressShape ;
                  sh:sparql [ a sh:SPARQLConstraint ; sh:message "checked by q:rule" ;
                              sh:select "SELECT $this WHERE { $this <urn:loom:never> ?x }" ] ] .
ex:AddressShape a sh:NodeShape ; sh:targetClass ex:Address ;
    sh:property [ sh:path ex:city ; sh:minCount 1 ; sh:datatype xsd:string ] .
q:rule a owl:NamedIndividual .
"""


def without_added_types(graph: Graph) -> Graph:
    """The build types blank property shapes; the source need not."""
    out = Graph()
    for triple in graph:
        if not (triple[1:] == (RDF.type, SH.PropertyShape) and not isinstance(triple[0], URIRef)):
            out.add(triple)
    return out


def split(text: str):
    graph = Graph().parse(data=text, format="turtle")
    parts = gen.split_mixed_graph(graph)
    rules = gen.serialize_turtle(gen.subgraph(graph, parts["rules"]), lexical=True)
    return graph, parts["project"], rules


@pytest.mark.parametrize("text", [SOURCE, FIXTURE.read_text(encoding="utf-8")], ids=["referred", "fixture"])
def test_export_holds_the_source_shapes_and_import_export_is_stable(text):
    graph, project, rules = split(text)
    assert rules
    built = server.build_project({**project, "kept_shacl": [rules]})
    source_shapes = without_added_types(gen.split_shapes(graph)[1])
    assert isomorphic(source_shapes, without_added_types(gen.split_shapes(built)[1]))
    # Import the export, export again: the same graph.
    _, again, again_rules = split(gen.serialize_turtle(built))
    assert isomorphic(built, server.build_project({**again, "kept_shacl": [again_rules]}))


def test_a_referred_shape_is_not_exported_twice():
    _, project, rules = split(SOURCE)
    assert "ex:city" in rules  # the rule file repeats ex:AddressShape's definition
    shapes = gen.split_shapes(server.build_project({**project, "kept_shacl": [rules]}))[1]
    assert len(list(shapes.subjects(SH.path, URIRef("https://example.org/onto#city")))) == 1
    assert len(list(shapes.objects(None, SH.sparql))) == 1


def test_the_rule_files_prefixes_come_along_without_replacing_the_projects():
    _, project, rules = split(SOURCE)
    rules = rules.replace("@prefix ex: <https://example.org/onto#>", "@prefix ex: <https://example.org/other#>") \
        + "\n@prefix q: <https://example.org/quality#> .\n"
    built = server.build_project({**project, "kept_shacl": [rules]})
    names = dict(built.namespaces())
    assert str(names["ex"]) == "https://example.org/onto#"


@pytest.mark.parametrize("kept, message", [("text", "kept_shacl must be a list"), ([1], "kept_shacl must be a list"),
                                           (["not turtle ."], "not valid Turtle")])
def test_bad_kept_shacl_is_a_clear_error(kept, message):
    _, project, _ = split(SOURCE)
    with pytest.raises(ValueError, match=message):
        server.build_project({**project, "kept_shacl": kept})


def test_build_project_leaves_the_request_untouched():
    _, project, rules = split(SOURCE)
    request = {**project, "kept_shacl": [rules]}
    server.build_project(request)
    assert request["kept_shacl"] == [rules]
    with pytest.raises(ValueError, match="JSON object"):
        server.build_project([])


@pytest.fixture
def base_url():
    httpd = server.create_server(port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def post(url: str, body: dict) -> str:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "X-Semantic-Loom": "1"})
    with urllib.request.urlopen(request) as response:
        return response.read().decode()


def test_the_endpoints_export_the_kept_shacl_where_the_shapes_go(base_url):
    _, project, rules = split(SOURCE)
    request = {**project, "kept_shacl": [rules]}
    for part in ("all", "shapes"):
        assert "sh:sparql" in post(f"{base_url}/api/ttl?part={part}", request)
    assert "sh:sparql" not in post(f"{base_url}/api/ttl?part=ontology", request)
    assert "sh:sparql" not in post(f"{base_url}/api/ttl?part=shapes", project)  # nothing sent, nothing kept


def test_a_bundle_exports_each_projects_kept_shacl():
    import io
    import zipfile
    _, project, rules = split(SOURCE)
    other = json.loads(json.dumps(project))
    other["metadata"]["ontoIRI"] = "https://example.org/other"
    data, _ = server.build_bundle({"projects": [{"name": "a.json", "project": {**project, "kept_shacl": [rules]}},
                                                {"name": "b.json", "project": other}]})
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert "sh:sparql" in archive.read("a.ttl").decode() and "sh:sparql" not in archive.read("b.ttl").decode()
