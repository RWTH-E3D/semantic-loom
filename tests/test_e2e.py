"""Browser end-to-end test of the editor (tests/e2e/editor.e2e.js).

Runs only when Node and Playwright are installed:

    cd tests/e2e && npm install && npx playwright install chromium

It is skipped when Node, Playwright, Chromium or Chromium's system libraries
are missing, so the Python test suite does not depend on Node. Any other
browser start-up failure fails the test.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pytest
from rdflib import Graph

ROOT = Path(__file__).resolve().parent.parent
E2E = ROOT / "tests" / "e2e"
NODE = shutil.which("node")


def _playwright_installed() -> bool:
    if not NODE:
        return False
    found = subprocess.run([NODE, "-e", "require.resolve('playwright')"], cwd=E2E, capture_output=True)
    return found.returncode == 0


def _browser_check() -> tuple[str, str]:
    """(reason to skip, launch error): why headless Chromium cannot start here.

    Only a missing installation is a reason to skip; any other failure is
    returned as a launch error so the test fails with it.
    """
    if not _playwright_installed():
        return "needs Node and `npm install` in tests/e2e", ""
    probe = subprocess.run(
        [NODE, "-e", "require('playwright').chromium.launch().then((b) => b.close())"],
        cwd=E2E, capture_output=True, text=True, timeout=120)
    if probe.returncode == 0:
        return "", ""
    if "Executable doesn't exist" in probe.stderr:
        return "Chromium is not installed: run `npx playwright install chromium` in tests/e2e", ""
    if "error while loading shared libraries" in probe.stderr:
        return ("Chromium is missing system libraries: run `npx playwright install-deps chromium` "
                "(or put them on LD_LIBRARY_PATH)"), ""
    return "", "headless Chromium does not start:\n" + probe.stderr.strip()[-3000:]


_SKIP, _LAUNCH_ERROR = _browser_check()


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_open_imports_node():
    run = subprocess.run([NODE, "open-imports.test.js"], cwd=E2E, capture_output=True, text=True, timeout=120)
    print(run.stdout)
    assert run.returncode == 0, run.stdout + run.stderr


def _module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_editor_end_to_end(tmp_path):
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    gen = _module("generator_e2e", "generator.py")
    server_module = _module("gui_server_e2e", "gui-server.py")
    tbox_json = tmp_path / "tbox.json"
    assert gen.main([str(ROOT / "tests/fixtures/tbox.xlsx"), str(tbox_json)]) == 0

    server = server_module.create_server(0, {"core": ROOT / "tests/fixtures/core.ttl"})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {
            **os.environ,
            "BASE_URL": f"http://127.0.0.1:{server.server_port}/",
            "TBOX_JSON": str(tbox_json),
            "TBOX_TTL": str(ROOT / "tests/fixtures/tbox.ttl"),
            "TBOX_TRIPLES": str(len(Graph().parse(ROOT / "tests/fixtures/tbox.ttl"))),
            "OUT_DIR": str(tmp_path / "artifacts"),
            "IMPORTS": "1",
        }
        run = subprocess.run([NODE, "editor.e2e.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=900)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    failures = [line for line in run.stdout.splitlines() if line.startswith("FAIL")]
    passes = sum(line.startswith("PASS") for line in run.stdout.splitlines())
    print(f"\n{passes} browser checks passed, {len(failures)} failed")
    print("\n".join(line for line in run.stdout.splitlines() if not line.startswith("PASS")))
    assert run.returncode == 0 and not failures and passes > 0, (
        "\n".join(failures) or run.stdout[-3000:]) + "\n" + run.stderr[-3000:]


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_data_property_reuse():
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_reuse", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run = subprocess.run(
            [NODE, "data-property-reuse.test.js"], cwd=E2E,
            env={**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/"},
            capture_output=True, text=True, timeout=120)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_union_fillers():
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_union", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run = subprocess.run(
            [NODE, "union-fillers.test.js"], cwd=E2E,
            env={**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/"},
            capture_output=True, text=True, timeout=120)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_manchester_definitions(tmp_path):
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_manchester", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run = subprocess.run(
            [NODE, "manchester.test.js"], cwd=E2E,
            env={**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path)},
            capture_output=True, text=True, timeout=120)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr

    from rdflib import Namespace, OWL

    ex = Namespace("https://example.org/family#")
    for filename, cls in (("original.ttl", ex.Person), ("edited.ttl", ex.Human)):
        graph = Graph().parse(tmp_path / filename)
        definitions = set(graph.objects(ex.Parent, OWL.equivalentClass))
        assert len(definitions) == 2
        definition, = (node for node in definitions if (node, OWL.intersectionOf, None) in graph)
        independent, = definitions - {definition}
        assert graph.value(independent, OWL.onProperty) == ex.hasChild
        assert graph.value(independent, OWL.someValuesFrom) == cls
        member, restriction = graph.items(graph.value(definition, OWL.intersectionOf))
        assert member == cls
        assert graph.value(restriction, OWL.onProperty) == ex.hasChild
        filler = graph.value(restriction, OWL.someValuesFrom)
        if filename == "original.ttl":
            assert filler == cls
        else:
            member, nested = graph.items(graph.value(filler, OWL.intersectionOf))
            assert member == cls
            assert graph.value(nested, OWL.onProperty) == ex.hasChild
            assert graph.value(nested, OWL.someValuesFrom) == cls


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_shacl_shapes_view():
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_shacl", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run = subprocess.run(
            [NODE, "shacl-shapes.test.js"], cwd=E2E,
            env={**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/"},
            capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_nested_shapes_view():
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_nested_shapes", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run = subprocess.run(
            [NODE, "nested-shapes.test.js"], cwd=E2E,
            env={**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/"},
            capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_roundtrip(tmp_path):
    """Issue #20: standalone headerless Turtle opens, exports, reopens; invalid Turtle keeps the dataset."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    out = tmp_path / "abox"
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(out)}
        if os.environ.get("ABOX_SHOTS"):
            env["SHOT_DIR"] = str(ROOT / "docs" / "reviews" / "screenshots" / "issue-20")
        run = subprocess.run([NODE, "abox-roundtrip.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr
    # Lossless parse: RDFLib's default normalizes literals (007 -> 7), which would hide lexical changes.
    import rdflib
    from rdflib.compare import isomorphic, to_isomorphic

    def parse(path):
        saved = rdflib.NORMALIZE_LITERALS
        rdflib.NORMALIZE_LITERALS = False
        try:
            return Graph().parse(path, format="turtle")
        finally:
            rdflib.NORMALIZE_LITERALS = saved

    def lexical(graph):
        # Every triple with literals as (lexical form, datatype, language); blank nodes are left to isomorphism.
        return sorted(
            (str(s) if not isinstance(s, rdflib.BNode) else "_", str(p),
             (str(o), str(o.datatype), o.language) if isinstance(o, rdflib.Literal)
             else ("_" if isinstance(o, rdflib.BNode) else str(o)))
            for s, p, o in graph)

    original = parse(ROOT / "tests/fixtures/abox-roundtrip.ttl")
    forms = {(str(o), str(o.datatype).rsplit("#", 1)[-1]) for o in original.objects() if isinstance(o, rdflib.Literal)}
    assert {("007", "integer"), ("1", "boolean"), ("20.00", "decimal")} <= forms, forms
    for name in ("export-1.ttl", "export-2.ttl", "export-3.ttl"):
        exported = parse(out / name)
        assert len(exported) == len(original), name
        assert lexical(exported) == lexical(original), name
        assert isomorphic(to_isomorphic(original), to_isomorphic(exported)), name


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_reasoning():
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_reasoning", "gui-server.py")
    # Exercise the exact upload boundary with a small fixture.
    server_module.MAX_BODY = 4096
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run = subprocess.run(
            [NODE, "abox-reasoning.test.js"], cwd=E2E,
            env={**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/",
                 "UPLOAD_LIMIT": str(server_module.MAX_BODY)},
            capture_output=True, text=True, timeout=120)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_neighborhood(tmp_path):
    """Issue #21: instance neighbourhoods as a node-link graph, TBox <-> ABox navigation, several datasets."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_graph", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "abox-graph")}
        if os.environ.get("ABOX_SHOTS"):
            env["SHOT_DIR"] = str(ROOT / "docs" / "reviews" / "screenshots" / "issue-21")
        run = subprocess.run([NODE, "abox-neighborhood.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_edit(tmp_path):
    """Issue #22: edit individuals, undo the last 20 actions per project, export the edited dataset."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_edit", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    out = tmp_path / "abox-edit"
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(out)}
        if os.environ.get("ABOX_SHOTS"):
            env["SHOT_DIR"] = str(ROOT / "docs" / "reviews" / "screenshots" / "issue-22")
        run = subprocess.run([NODE, "abox-edit.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr

    import rdflib
    from rdflib import RDF, XSD, Literal
    from rdflib.compare import graph_diff, isomorphic, to_isomorphic

    def parse(path):
        saved = rdflib.NORMALIZE_LITERALS
        rdflib.NORMALIZE_LITERALS = False
        try:
            return Graph().parse(path, format="turtle")
        finally:
            rdflib.NORMALIZE_LITERALS = saved

    ex = rdflib.Namespace("https://example.org/building#")
    saved = rdflib.NORMALIZE_LITERALS
    rdflib.NORMALIZE_LITERALS = False
    try:
        expected = parse(ROOT / "tests/fixtures/abox-roundtrip.ttl")
        expected.remove((ex["room-101"], ex.area, None))
        expected.add((ex["room-101"], ex.area, Literal("24", datatype=XSD.decimal)))
        expected.add((ex["room-101"], ex.floorCode, Literal("F7")))
        expected.remove((ex["room-101"], ex.measured, None))
        expected.remove((ex["room-102"], RDF.type, ex.Room))
        expected.add((ex["room-102"], RDF.type, ex.MeetingRoom))
        expected.add((ex["room-102"], ex.adjacentTo, ex["room-101"]))
        expected.add((ex["room-103"], RDF.type, ex.Room))
        expected.remove((ex["room-101"], ex.label, Literal("Konferenzraum", lang="de-CH")))
        expected.add((ex["room-101"], ex.label, Literal("Konferenzraum", lang="de")))
    finally:
        rdflib.NORMALIZE_LITERALS = saved
    for name in ("edited.ttl", "reexported.ttl"):
        exported = parse(out / name)
        _, missing, extra = graph_diff(to_isomorphic(expected), to_isomorphic(exported))
        assert isomorphic(expected, exported), (name, sorted(missing), sorted(extra))
        # Untouched literals keep their lexical form, datatype and language.
        forms = {(str(o), o.datatype, o.language) for o in exported.objects() if isinstance(o, Literal)}
        assert {("007", XSD.integer, None), ("1", XSD.boolean, None), ("20.00", XSD.decimal, None),
                ("Konferenzraum", None, "de"), ("Conference room", None, "en"), ("21.50", XSD.decimal, None)} <= forms, forms


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_provenance(tmp_path):
    """Issue #33, layer 1: exported versions of a dataset as PROV-O, beside the data."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    import base64
    import hashlib

    from rdflib import RDF, RDFS, Namespace, URIRef

    server_module = _module("gui_server_abox_prov", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    out = tmp_path / "abox-prov"
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(out)}
        run = subprocess.run([NODE, "abox-provenance.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr

    def ni(path: Path) -> URIRef:
        digest = hashlib.sha256(path.read_bytes()).digest()
        return URIRef("ni:///sha-256;" + base64.urlsafe_b64encode(digest).decode().rstrip("="))

    PROV = Namespace("http://www.w3.org/ns/prov#")
    prov = Graph().parse(out / "abox-roundtrip.prov.ttl", format="turtle")
    source, v1, v2 = ni(ROOT / "tests/fixtures/abox-roundtrip.ttl"), ni(out / "v1.ttl"), ni(out / "v2.ttl")
    assert (out / "v1.ttl").read_bytes() == (out / "v1-again.ttl").read_bytes()
    assert set(prov.subjects(RDF.type, PROV.Entity)) == {source, v1, v2}, "an unchanged re-export is no new version"
    assert set(prov.objects(v1, PROV.wasDerivedFrom)) == {source}
    assert set(prov.objects(v2, PROV.wasDerivedFrom)) == {v1}
    assert not set(prov.objects(source, PROV.wasDerivedFrom))
    for version, used in ((v1, source), (v2, v1)):
        activity = prov.value(version, PROV.wasGeneratedBy)
        assert (activity, RDF.type, PROV.Activity) in prov
        assert prov.value(activity, PROV.used) == used
        start, end = prov.value(activity, PROV.startedAtTime).toPython(), prov.value(activity, PROV.endedAtTime).toPython()
        assert start <= end <= prov.value(version, PROV.generatedAtTime).toPython()
        agent = prov.value(activity, PROV.wasAssociatedWith)
        assert (agent, RDF.type, PROV.SoftwareAgent) in prov
    label1 = str(prov.value(prov.value(v1, PROV.wasGeneratedBy), RDFS.label))
    assert label1 == "Edited in Semantic Loom: 1 action, 1 undo, 1 redo", label1
    # The dataset itself holds no provenance.
    for name in ("v1.ttl", "v2.ttl"):
        assert not any(str(p).startswith(str(PROV)) for p in Graph().parse(out / name, format="turtle").predicates())


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_store(tmp_path):
    """Issue #23: datasets kept record by record in IndexedDB; edits write only what changed."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_store", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "abox-store")}
        run = subprocess.run([NODE, "abox-store.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_open_large(tmp_path):
    """Opening a dataset with a node of 3,000 links stays fast (was quadratic: 40 s on a 35,000-triple file)."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_open_large", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "abox-open-large")}
        run = subprocess.run([NODE, "abox-open-large.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_drop():
    """RDF drops across views preview the same choices and preserve the selected scope."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_drop", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/"}
        run = subprocess.run([NODE, "abox-drop.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_workspace_layout(tmp_path):
    """Issue #78: header, project tabs with status dots, view switch in the icon rail, status bar."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_workspace_layout", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "layout")}
        run = subprocess.run([NODE, "workspace-layout.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_side_panels(tmp_path):
    """Issue #83: icon rail, one-level side panel and collapsible inspector."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_workspace_layout", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "layout")}
        run = subprocess.run([NODE, "side-panels.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_rules(tmp_path):
    """Issue #25: a headerless rule file bound to a project validates a dataset; results find their instances."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_rules", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "abox-rules")}
        run = subprocess.run([NODE, "abox-rules.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_gate(tmp_path):
    """Issue #25: Apply checks a draft; a new violation blocks, a new warning needs confirming."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_gate", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "abox-gate")}
        run = subprocess.run([NODE, "abox-gate.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_undo(tmp_path):
    """Issue #26: a blocked undo opens the history; selected actions undo together and keep the rest."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_undo", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "abox-undo")}
        if os.environ.get("UNDO_SHOTS"):
            env["SHOT_DIR"] = str(ROOT / "docs" / "reviews" / "screenshots" / "issue-26")
        run = subprocess.run([NODE, "abox-undo.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_tbox_impact(tmp_path):
    """Issue #26: an ontology change names the rules it changed and the terms the data loses."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_tbox_impact", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "tbox-impact")}
        run = subprocess.run([NODE, "tbox-impact.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_instance_namespace(tmp_path):
    """Issue #42: instance data has its own namespace by default."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_instance_ns", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "instance-ns")}
        run = subprocess.run([NODE, "instance-namespace.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_mcp_session(tmp_path):
    """Issue #27: a deterministic MCP client proposes changes that the user confirms."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_mcp_session", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "mcp-session")}
        run = subprocess.run([NODE, "mcp-session.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


def test_app_version_matches_pyproject():
    """The version the GUI writes into provenance files is the package version."""
    import re
    import tomllib

    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    found = re.search(r'const APP_VERSION = "([^"]+)"', (ROOT / "gui" / "app.js").read_text())
    assert found and found.group(1) == version, (found and found.group(1), version)


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_canvas_editing():
    """Issue #36: double-click to create an instance, drag to link, fitting data values."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_canvas", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/"}
        if os.environ.get("ABOX_SHOTS"):
            env["SHOT_DIR"] = str(ROOT / "docs" / "reviews" / "screenshots" / "issue-36")
        run = subprocess.run([NODE, "abox-canvas.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_unsupported_shacl_import(tmp_path):
    """Issue #50: SHACL the sheets cannot hold runs from a bound rule file after import."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_unsupported_shacl", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "out")}
        run = subprocess.run([NODE, "unsupported-shacl.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_shacl_paths():
    """Issue #51: property paths in the Shapes view: edit, live checks, rename, validate."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_shacl_paths", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/"}
        run = subprocess.run([NODE, "shacl-paths.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_abox_mixed_open():
    """Issue #56: a mixed file opened as instance data asks what to open."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_abox_mixed", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/"}
        run = subprocess.run([NODE, "abox-mixed-open.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_mixed_import(tmp_path):
    """Issue #24: a mixed Turtle file is previewed, split, exported separately and combined."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_mixed", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    out = tmp_path / "mixed"
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(out)}
        if os.environ.get("MIXED_SHOTS"):
            env["SHOT_DIR"] = str(ROOT / "docs" / "reviews" / "screenshots" / "issue-24")
        run = subprocess.run([NODE, "mixed-import.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr
    from rdflib import BNode, Literal
    from rdflib.compare import isomorphic
    from rdflib.namespace import RDF, SH
    generator = _module("generator_mixed", "generator.py")

    def parse(path):  # the instance parser keeps the lexical forms of bare literals
        graph, prefixes, _ = server_module.parse_instance_turtle(path.read_bytes())
        for prefix, namespace in prefixes.items():
            graph.bind(prefix, namespace, override=True, replace=True)
        return graph

    def without_shape_typing(graph):  # the generator types each anonymous property shape
        return generator.subgraph(graph, {t for t in graph
                                          if t[1:] != (RDF.type, SH.PropertyShape) or not isinstance(t[0], BNode)})

    source = parse(ROOT / "tests/fixtures/mixed-building.ttl")
    ontology, shapes = parse(out / "mixed-building.ttl"), parse(out / "mixed-building.shapes.ttl")
    instances, combined = parse(out / "mixed-building.instances.ttl"), parse(out / "mixed-building.combined.ttl")
    assert not any(str(p).startswith(str(SH)) for _, p, _ in ontology)
    assert isomorphic(parse(out / "with-shapes.ttl"), ontology + shapes)
    separate = ontology + shapes + instances
    assert isomorphic(separate, combined)
    # Every source statement is exported, except the 9 unassigned ones the preview listed.
    unassigned = generator.split_mixed_graph(source)["unassigned"]
    assert len(unassigned) == 9
    assert isomorphic(without_shape_typing(separate), generator.subgraph(source, set(source) - unassigned))
    forms = {(str(o), str(o.datatype).rsplit("#", 1)[-1]) for o in combined.objects() if isinstance(o, Literal)}
    assert {("007", "integer"), ("1", "boolean"), ("20.00", "decimal")} <= forms, forms
    # The TriG export holds the same parts, each in a named graph (#69).
    import rdflib
    saved, rdflib.NORMALIZE_LITERALS = rdflib.NORMALIZE_LITERALS, False  # keep lexical forms, as parse() does
    try:
        trig = rdflib.Dataset().parse(data=(out / "mixed-building.trig").read_text(encoding="utf-8"), format="trig")
    finally:
        rdflib.NORMALIZE_LITERALS = saved
    graphs = {str(g.identifier): g for g in trig.graphs() if len(g)}
    base = "https://example.org/building/graph/"
    assert set(graphs) == {base + "ontology", base + "shapes", base + "data/mixed-building.instances"}
    assert isomorphic(graphs[base + "ontology"], ontology) and isomorphic(graphs[base + "shapes"], shapes)
    assert isomorphic(graphs[base + "data/mixed-building.instances"], instances)


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_command_panel(tmp_path):
    """Issue #29: the frosted command panel over the canvas reviews one command's proposal."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_command_panel", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "command-panel")}
        run = subprocess.run([NODE, "command-panel.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_model_chat(tmp_path, monkeypatch):
    """Issue #30: Semantic Loom's own panel talks to a configured model (a fake endpoint, both protocols)."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    monkeypatch.setenv("LOOM_CONFIG_DIR", str(tmp_path / "config"))
    server_module = _module("gui_server_model_chat", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "model-chat")}
        run = subprocess.run([NODE, "model-chat.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_graph_tools(tmp_path):
    """The model's graph tools: search filters (type, has, lacks) and neighbors, over MCP."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_graph_tools", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "graph-tools")}
        run = subprocess.run([NODE, "graph-tools.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_nested_shapes_tools(tmp_path):
    """The model's tools on nested SHACL shapes: `_:` rows by id, create with the parent's or, delete cascade."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_nested_shapes_tools", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/"}
        run = subprocess.run([NODE, "nested-shapes-tools.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_cross_tab(tmp_path):
    """Issue #28: one proposal across tabs, checked together, applied as one batch, recovered and rebuilt."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_cross_tab", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "cross-tab")}
        run = subprocess.run([NODE, "cross-tab.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=240)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_project_backup(tmp_path):
    """Issue #63: restore the current data and bound rules in another browser profile."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server = _module("gui_server_project_backup", "gui-server.py").create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path)}
        run = subprocess.run([NODE, "project-backup.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=90)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(bool(_SKIP), reason=_SKIP)
def test_trig_import(tmp_path):
    """Issue #70: .trig files open through the graph picker and the Turtle workflows."""
    assert not _LAUNCH_ERROR, _LAUNCH_ERROR
    server_module = _module("gui_server_trig", "gui-server.py")
    server = server_module.create_server(0, {})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        env = {**os.environ, "BASE_URL": f"http://127.0.0.1:{server.server_port}/", "OUT_DIR": str(tmp_path / "trig")}
        run = subprocess.run([NODE, "trig.test.js"], cwd=E2E, env=env, capture_output=True, text=True, timeout=180)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(not NODE, reason="needs Node")
def test_graph_queries_node():
    subprocess.run([NODE, "graph-queries.test.js"], cwd=E2E, check=True, timeout=30)
