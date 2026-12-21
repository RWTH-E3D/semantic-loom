"""The JSON graph store: parse, serialize, project, validate and diff a TriG dataset (#74)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import XSD

ROOT = Path(__file__).resolve().parent.parent


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


gen = module("graph_store_generator", "generator.py")
gs = module("graph_store", "graph_store.py")

EX = "https://example.org/b#"
DATA = f"""@prefix ex: <{EX}> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix sh: <http://www.w3.org/ns/shacl#> .

ex:root ex:note "default" .

<https://example.org/g/data> {{
    ex:hall a ex:Room ; ex:area 007 ; ex:width "1.50"^^xsd:decimal ; ex:label "Hall"@en ;
        ex:part _:shared .
    _:shared ex:name "Wing \\"A\\"\\n" .
}}

<https://example.org/g/more> {{
    _:shared ex:size 3 .
    ex:hall ex:area 007 .
    ex:extra ex:loc [ ex:x 1 ] .
}}

<https://example.org/g/empty> {{ }}

_:named {{ ex:in ex:blank ex:graph . }}

<https://example.org/g/shapes> {{
    ex:RoomShape a sh:NodeShape ; sh:targetClass ex:Room ;
        sh:property [ sh:path ex:label ; sh:minCount 2 ] .
}}
"""


def triples(store, graph_id):
    return next(g for g in store["graphs"] if g["id"] == graph_id)["triples"]


def test_parse_store_shape_and_terms():
    store = gs.parse(gen, DATA.encode())
    assert [g["id"] for g in store["graphs"]] == ["g0", "g1", "g2", "g3", "g4", "g5"]
    assert [g["name"] for g in store["graphs"]] == [
        "", "https://example.org/g/data", "https://example.org/g/more", "https://example.org/g/empty",
        "_:named", "https://example.org/g/shapes"]
    assert store["prefixes"]["ex"] == EX
    assert store["visible"] == ["g0", "g1", "g2", "g3", "g4", "g5"] and store["write"] == "g1"
    data = triples(store, "g1")
    assert [EX + "hall", EX + "area", f'"007"^^<{XSD.integer}>'] in data
    assert [EX + "hall", EX + "width", f'"1.50"^^<{XSD.decimal}>'] in data
    assert [EX + "hall", EX + "label", '"Hall"@en'] in data
    assert [EX + "hall", EX + "part", "_:shared"] in data
    assert ["_:shared", EX + "name", '"Wing \\"A\\"\\n"'] in data
    assert ["_:shared", EX + "size", f'"3"^^<{XSD.integer}>'] in triples(store, "g2")
    assert triples(store, "g3") == []
    anonymous = [t for t in triples(store, "g2") if t[1] == EX + "loc"][0][2]
    assert anonymous == "_:b1"
    assert gs.parse(gen, DATA.encode()) == store  # stable


def test_parse_selection_keeps_empty_default():
    store = gs.parse(gen, DATA, [2, 1])
    assert [g["id"] for g in store["graphs"]] == ["g0", "g1", "g2"]
    assert triples(store, "g0") == [] and store["visible"] == ["g1", "g2"] and store["write"] == "g1"
    assert gs.parse(gen, DATA, [0])["write"] == "g0"
    for bad in ([], [9], [True]):
        with pytest.raises(ValueError):
            gs.parse(gen, DATA, bad)
    with pytest.raises(ValueError, match="Could not parse TriG"):
        gs.parse(gen, b"<a> { <b> <c> ")


def test_term_round_trip():
    for term in (URIRef(EX + "x"), BNode("n1"), Literal("007", datatype=XSD.integer, normalize=False),
                 Literal("a \"q\"\n\\", lang="de"), Literal("plain"), Literal("x", datatype=XSD.string),
                 Literal("t\u00e9\U0001F600")):
        back = gs.text_term(gs.term_text(term))
        assert back == term and type(back) is type(term) and str(back) == str(term)
    for bad in ("", "relative", "<" + EX + ">", '"open', '"x"^^xsd:int'):
        with pytest.raises(ValueError):
            gs.text_term(bad)
    with pytest.raises(ValueError):
        gs.text_term('"x"', "subject")


def test_serialize_trig_round_trip():
    store = gs.parse(gen, DATA)
    ids = [g["id"] for g in store["graphs"]]
    text = gs.serialize(gen, store, ids)
    assert "<https://example.org/g/empty> {" in text
    assert "_:shared" in text and "\"007\"^^xsd:integer" in text and "1.50" in text
    again = gs.parse(gen, text)
    assert [g["name"] for g in again["graphs"]] == [g["name"] for g in store["graphs"]]
    for old, new in zip(store["graphs"], again["graphs"]):
        assert len(old["triples"]) == len(new["triples"])
    shared = {t[0] for t in triples(again, "g1") + triples(again, "g2") if t[1] in (EX + "name", EX + "size")}
    assert len(shared) == 1  # still one node in both graphs
    assert {tuple(t) for t in triples(again, "g1")} == {tuple(t) for t in triples(store, "g1")}


def test_serialize_selected_and_turtle():
    store = gs.parse(gen, DATA)
    text = gs.serialize(gen, store, ["g2"])
    assert "g/data" not in text and "g/more" in text
    turtle = gs.serialize(gen, store, ["g1", "g2"], fmt="turtle")
    union = Graph().parse(data=turtle, format="turtle")
    assert len(union) == len(gs.project(gen, store, ["g1", "g2"]))
    assert "007" in turtle
    with pytest.raises(ValueError):
        gs.serialize(gen, store, ["g1"], fmt="xml")
    with pytest.raises(ValueError):
        gs.serialize(gen, store, ["nope"])


def test_project_union():
    store = gs.parse(gen, DATA)
    union = gs.project(gen, store, ["g1", "g2"])
    hall_area = (URIRef(EX + "hall"), URIRef(EX + "area"), Literal("007", datatype=XSD.integer, normalize=False))
    assert hall_area in union
    assert len(union) == len(triples(store, "g1")) + len(triples(store, "g2")) - 1  # one statement in both
    assert dict(union.namespaces())["ex"] == URIRef(EX)


def test_validate():
    store = gs.parse(gen, DATA)
    report = gs.validate(gen, store, ["g1"], ["g5"])
    assert report["conforms"] is False and report["total"] == 1
    result = report["results"][0]
    assert result["focusNode"] == EX + "hall" and result["path"] == EX + "label"
    assert result["constraint"] == "MinCount" and result["severity"] == "Violation"
    assert gs.validate(gen, store, ["g0"], ["g5"])["conforms"] is True
    with pytest.raises(ValueError):
        gs.validate(gen, store, ["g1"], [])
    with pytest.raises(ValueError):
        gs.validate(gen, store, ["g1"], ["g0"])


def edit(store, ids, change):
    before = gs.project(gen, store, ids)
    after = Graph()
    for triple in before:
        after.add(triple)
    change(after)
    return before, after


def test_diff_adds_and_removes_in_write_graph_only():
    store = gs.parse(gen, DATA)
    hall, label = URIRef(EX + "hall"), URIRef(EX + "label")

    def change(g):
        g.remove((hall, label, Literal("Hall", lang="en")))
        g.add((hall, label, Literal("Halle", lang="de")))
        g.add((hall, URIRef(EX + "wing"), BNode("shared")))

    before, after = edit(store, ["g1", "g2"], change)
    updated = gs.diff(gen, store, before, after, "g1")
    assert [EX + "hall", EX + "label", '"Halle"@de'] in triples(updated, "g1")
    assert [EX + "hall", EX + "label", '"Hall"@en'] not in triples(updated, "g1")
    assert [EX + "hall", EX + "wing", "_:shared"] in triples(updated, "g1")
    for graph_id in ("g0", "g2", "g3", "g4", "g5"):
        assert triples(updated, graph_id) == triples(store, graph_id)
    assert triples(store, "g1") != triples(updated, "g1")  # input untouched
    assert gs.diff(gen, store, before, before, "g1") == store


def test_diff_rejects_ambiguous_removals():
    store = {**gs.parse(gen, DATA), "visible": ["g1", "g2"]}
    hall = URIRef(EX + "hall")
    shared_area = (hall, URIRef(EX + "area"), Literal("007", datatype=XSD.integer, normalize=False))
    before, after = edit(store, ["g1", "g2"], lambda g: g.remove(shared_area))
    with pytest.raises(ValueError, match="would still show it"):
        gs.diff(gen, store, before, after, "g1")
    only_more = (URIRef(EX + "extra"), URIRef(EX + "loc"), BNode("b1"))
    before, after = edit(store, ["g1", "g2"], lambda g: g.remove(only_more))
    with pytest.raises(ValueError, match="not in the write graph"):
        gs.diff(gen, store, before, after, "g1")
    with pytest.raises(ValueError):
        gs.diff(gen, store, before, after, "g9")


def test_diff_rejects_label_of_hidden_blank_node():
    store = {**gs.parse(gen, DATA), "visible": ["g1"]}
    before, after = edit(store, ["g1"], lambda g: g.add((URIRef(EX + "a"), URIRef(EX + "b"), BNode("b1"))))
    with pytest.raises(ValueError, match="not shown"):
        gs.diff(gen, store, before, after, "g1")


def test_diff_matches_relabelled_blank_nodes():
    store = {**gs.parse(gen, DATA), "visible": ["g1"]}
    before = gs.project(gen, store, ["g1"])
    after = Graph().parse(data=before.serialize(format="turtle"), format="turtle")  # new blank node ids
    after.add((URIRef(EX + "hall"), URIRef(EX + "colour"), Literal("red")))
    updated = gs.diff(gen, store, before, after, "g1")
    assert len(triples(updated, "g1")) == len(triples(store, "g1")) + 1
    assert [EX + "hall", EX + "part", "_:shared"] in triples(updated, "g1")


def test_check_hidden_rejects_invalid_writes_outside_view():
    store = gs.parse(gen, b'<urn:hidden> { <urn:s> <urn:p> <urn:o> }')
    store["graphs"][1]["triples"].append(["urn:s", "_:invalid", "urn:o"])
    with pytest.raises(ValueError):
        gs.project(gen, store, ["g0"], check_hidden=True)


def test_add_graph_is_scoped_and_refreshes_source_blank_nodes():
    target = gs.parse(gen, """
        @prefix ex: <urn:old:> .
        <urn:dest> { ex:a ex:p _:import1 . }
        <urn:other> { _:import2 ex:p ex:a . }
    """)
    target.update(visible=["g2"], write="g2")
    source = gs.parse(gen, """
        @prefix ex: <urn:new:> .
        <urn:left> { ex:b ex:p _:import1 . }
        <urn:right> { _:import1 ex:p "007"^^<http://www.w3.org/2001/XMLSchema#integer> . }
    """)
    union = gs.project(gen, source, source["visible"])
    merged = gs.add_graph(target, "g1", union, source["prefixes"])
    assert merged["visible"] == ["g2", "g1"]
    assert merged["write"] == "g1"
    assert merged["prefixes"]["ex"] == "urn:old:"
    assert merged["graphs"][2] == target["graphs"][2]
    assert len(target["graphs"][1]["triples"]) == 1
    dest = gs.project(gen, merged, ["g1"])
    node = dest.value(URIRef("urn:new:b"), URIRef("urn:new:p"))
    assert isinstance(node, BNode) and str(node) not in {"import1", "import2"}
    assert str(dest.value(node, URIRef("urn:new:p"))) == "007"
    with pytest.raises(ValueError, match="no graph"):
        gs.add_graph(target, "missing", union, {})
