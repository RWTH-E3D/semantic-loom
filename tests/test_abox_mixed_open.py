"""A file opened as instance data that also holds an ontology or shapes is split (issue #56)."""

from __future__ import annotations

import importlib.util
from collections import Counter
from pathlib import Path

from rdflib import Graph

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "unsupported-shacl.ttl"


def _module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gen = _module("generator_abox_mixed_tests", "generator.py")
server = _module("gui_server_abox_mixed_tests", "gui-server.py")
EMPTY = {"format": "semantic-loom/1", "metadata": {"ontoIRI": "https://example.org/x", "defaultPrefix": "ex",
                                                    "prefixes": ["ex=https://example.org/x#"]}}


def test_plain_instance_data_has_no_schema():
    result = server.inspect_instance_turtle(b'@prefix ex: <https://example.org/onto#> .\nex:x a ex:Room ; ex:name "X" .\n')
    assert "schema" not in result


def test_every_statement_goes_to_one_part():
    result = server.inspect_instance_turtle(FIXTURE.read_bytes())
    schema = result["schema"]
    assert schema["header"] is True
    assert schema["counts"] == {"ontology": 5, "shapes": 13, "instances": 4}
    assert sum(schema["counts"].values()) == result["triples"]
    instances = server.inspect_instance_turtle(schema["instances"].encode())
    assert "schema" not in instances and instances["triples"] == 4


def test_the_shapes_rule_file_finds_what_the_original_file_finds():
    schema = server.inspect_instance_turtle(FIXTURE.read_bytes())["schema"]
    data = Graph().parse(data=schema["instances"], format="turtle")
    text = FIXTURE.read_text()

    def found(rules: str) -> Counter:
        report = gen.validate_sources(EMPTY, data, [{"id": "r", "name": "r", "format": "ttl", "text": rules}],
                                      include_ontology=False, project_shapes=False)
        return Counter((r["focusId"], r["constraint"]) for r in report["results"])

    assert found(text) and found(schema["shapes"]) == found(text)


def test_a_shapes_file_without_header_cannot_be_a_project():
    result = server.inspect_instance_turtle(b"""@prefix sh: <http://www.w3.org/ns/shacl#> . @prefix ex: <https://example.org/onto#> .
        ex:S a sh:NodeShape ; sh:targetClass ex:Room . ex:r a ex:Room .""")
    assert result["schema"]["header"] is False
    assert result["schema"]["counts"] == {"ontology": 0, "shapes": 2, "instances": 1}
