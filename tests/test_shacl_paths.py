"""Property paths in property_shapes.path: inverse, sequence, alternative and modifiers (issue #51)."""

from __future__ import annotations

import importlib.util
from copy import deepcopy
from pathlib import Path

import pytest
from rdflib import BNode, Graph, URIRef
from rdflib.collection import Collection
from rdflib.compare import graph_diff, isomorphic, to_isomorphic
from rdflib.namespace import SH

ROOT = Path(__file__).resolve().parent.parent
EX = "https://example.org/onto#"
BOT = "https://w3id.org/bot#"


def _module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = _module("generator_path_tests", "generator.py")
server = _module("gui_server_path_tests", "gui-server.py")


def ex(name: str) -> URIRef:
    return URIRef(EX + name)


def project(*paths: str) -> dict:
    """One node shape with a property shape per path."""
    return {
        "format": "semantic-loom/1",
        "metadata": {"ontoIRI": "https://example.org/onto", "defaultPrefix": "ex",
                     "prefixes": [f"ex={EX}", f"bot={BOT}"]},
        "classes": [{"id": "ex:Element"}, {"id": "ex:Interface"}],
        "object_properties": [{"id": "bot:interfaceOf"}, {"id": "ex:a"}, {"id": "ex:b"}, {"id": "ex:c"}],
        "data_properties": [{"id": "ex:name"}],
        "node_shapes": [{"id": "ex:ElementShape", "targetClass": ["ex:Element"]}],
        "property_shapes": [{"shape": "ex:ElementShape", "path": path, "minCount": "1"} for path in paths],
    }


def path_of(graph: Graph, written: str):
    """The sh:path node of the one property shape in a graph built from project(written)."""
    shape = next(graph.objects(ex("ElementShape"), SH.property))
    return graph.value(shape, SH.path)


FORMS = ["bot:interfaceOf", "^bot:interfaceOf", "ex:a / ex:b", "ex:a | ex:b", "ex:a*", "ex:a+", "ex:a?",
         "^ex:a / ex:b", "(ex:a / ex:b)*", "ex:a / (ex:b / ex:c)", "(ex:a | ex:b) / ex:c", "ex:a | ex:b / ex:c",
         "^(ex:a | ex:b)", "(^ex:a)+", "(ex:a*)?", "^ex:a*", "ex:a / ex:b / ex:c", "<https://example.org/onto#a> / ex:b"]


def test_an_inverse_path_builds_to_sh_inverse_path():
    graph = gen.build_from_rows(project("^bot:interfaceOf"))
    path = path_of(graph, "^bot:interfaceOf")
    assert isinstance(path, BNode) and set(graph.predicate_objects(path)) == {(SH.inversePath, URIRef(BOT + "interfaceOf"))}


def test_sequences_and_alternatives_build_to_rdf_lists():
    graph = gen.build_from_rows(project("ex:a / ex:b"))
    assert list(Collection(graph, path_of(graph, ""))) == [ex("a"), ex("b")]
    graph = gen.build_from_rows(project("ex:a | ex:b*"))
    alternatives = graph.value(path_of(graph, ""), SH.alternativePath)
    first, second = Collection(graph, alternatives)
    assert first == ex("a") and graph.value(second, SH.zeroOrMorePath) == ex("b")


@pytest.mark.parametrize("written", FORMS)
def test_every_path_form_round_trips_through_import(written):
    graph = gen.build_from_rows(project(written))
    warnings: list[str] = []
    imported = gen.import_graph(graph, warnings)
    rebuilt = gen.build_from_rows(imported)
    if not isomorphic(graph, rebuilt):
        _, lost, added = graph_diff(to_isomorphic(graph), to_isomorphic(rebuilt))
        raise AssertionError(f"lost: {sorted(map(str, lost))}\nadded: {sorted(map(str, added))}")
    assert warnings == []
    assert imported["property_shapes"][0]["path"] == written.replace("<https://example.org/onto#a>", "ex:a")


def test_import_writes_paths_in_one_spelling():
    for written, expected in [("^ ( ex:a )", "^ex:a"), ("(ex:a/ex:b)/ex:c", "(ex:a / ex:b) / ex:c"),
                              ("ex:a|(ex:b|ex:c)", "ex:a | (ex:b | ex:c)"), ("(^ex:a)*", "(^ex:a)*")]:
        imported = gen.import_graph(gen.build_from_rows(project(written)))
        assert imported["property_shapes"][0]["path"] == expected


def test_a_full_iri_alone_is_still_one_property():
    graph = gen.build_from_rows(project(f"{EX}a"))
    assert path_of(graph, "") == ex("a")


@pytest.mark.parametrize("written, message", [
    ("^ex:Element", "'ex:Element' is a class, not a property"),
    ("ex:a / xsd:string", "'xsd:string' is a datatype, not a property"),
    ("ex:a / nope:b", "nope"),
    ("ex:a /", "the path ends where a property is expected"),
    ("(ex:a | ex:b", "not closed"),
    ("ex:a**", "two modifiers"),
    ("ex:a ex:b", "unexpected 'ex:b'"),
])
def test_path_errors_name_the_term(written, message):
    with pytest.raises(ValueError) as caught:
        gen.build_from_rows(project(written))
    assert "path" in str(caught.value) and message in str(caught.value)


MIXED = f"""
@prefix ex: <{EX}> .
@prefix bot: <{BOT}> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .
<https://example.org/onto> a owl:Ontology .
ex:Element a owl:Class .
bot:interfaceOf a owl:ObjectProperty .
ex:ElementShape a sh:NodeShape ; sh:targetClass ex:Element ;
    sh:property [ sh:path [ sh:inversePath bot:interfaceOf ] ; sh:minCount 2 ] ,
                [ sh:path ( ex:a [ sh:zeroOrMorePath ex:b ] ) ; sh:maxCount 1 ] .
ex:Shared a sh:NodeShape ; sh:targetClass ex:Element ;
    sh:property [ sh:path _:p ; sh:minCount 1 ] , [ sh:path _:p ; sh:maxCount 3 ] .
_:p sh:inversePath ex:a .
"""


def test_import_keeps_complex_paths_in_the_sheets_and_shared_ones_in_the_rule_file():
    parts = gen.split_mixed_graph(Graph().parse(data=MIXED, format="turtle"))
    paths = sorted((row["shape"], row["path"]) for row in parts["project"]["property_shapes"])
    assert paths == [("ex:ElementShape", "^bot:interfaceOf"), ("ex:ElementShape", "ex:a / ex:b*")]
    rules = Graph()
    for triple in parts["rules"]:
        rules.add(triple)
    # A path node two shapes share cannot be one cell each: those property shapes run from the rule file.
    assert len(list(rules.objects(ex("Shared"), SH.property))) == 2
    assert (ex("Shared"), SH.targetClass, ex("Element")) in rules


DATA = f"""
@prefix ex: <{EX}> .
@prefix bot: <{BOT}> .
ex:door a ex:Element .
ex:i1 bot:interfaceOf ex:door .
"""


def test_validation_names_the_path_and_the_shape_as_written():
    value = project("^bot:interfaceOf")
    value["property_shapes"][0]["minCount"] = "2"
    report = server.validate_shacl({"project": value, "data": DATA, "format": "ttl"})
    [result] = report["results"]
    assert result["path"] == "^bot:interfaceOf" and result["constraint"] == "MinCount"
    assert result["shape"] == {"sheet": "property_shapes", "row": 1}
    graph = Graph().parse(data=DATA, format="turtle")
    sources = gen.validate_sources(value, graph, [])
    [result] = sources["results"]
    assert result["path"] == f"^{BOT}interfaceOf"
    assert result["shapeKey"] == f"{EX}ElementShape > ^{BOT}interfaceOf"


def test_rule_files_name_complex_paths_like_the_path_column():
    rules = MIXED.split("ex:Shared")[0]
    data = Graph().parse(data=DATA, format="turtle")
    report = gen.validate_sources(deepcopy(project()) | {"node_shapes": [], "property_shapes": []}, data,
                                  [{"id": "r", "name": "r", "format": "ttl", "text": rules}], project_shapes=False)
    assert {r["path"] for r in report["results"]} == {f"^{BOT}interfaceOf"}
