"""Portable project backups through the GUI server, without sockets or disk I/O."""

import hashlib
import importlib.util
import io
import json
import zipfile
from pathlib import Path
from unittest.mock import Mock

import pytest

spec = importlib.util.spec_from_file_location("backup_server", Path(__file__).parents[1] / "scripts/gui-server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def post(path, body, *, length=None, header=True):
    if not isinstance(body, bytes):
        body = json.dumps(body).encode()
    h = object.__new__(server.Handler)
    h.path = "/api/" + path
    h.rfile, h.wfile = io.BytesIO(body), io.BytesIO()
    h.headers = {"Content-Length": str(len(body) if length is None else length)}
    if header:
        h.headers["X-Semantic-Loom"] = "1"
    h.send_response, h.send_header, h.end_headers = Mock(), Mock(), Mock()
    h.do_POST()
    status = h.send_response.call_args.args[0]
    if path == "backup" and status == 200:
        h.send_header.assert_any_call("Content-Type", "application/zip")
        h.send_header.assert_any_call("Content-Disposition", 'attachment; filename="backup.loom.zip"')
        return status, h.wfile.getvalue()
    return status, json.loads(h.wfile.getvalue())


@pytest.fixture
def body():
    text = "# 中文\r\n"
    entry = {"id": "r", "name": "../r.ttl", "sha256": hashlib.sha256(text.encode()).hexdigest()}
    ds = {"name": "../example.ttl", "prefixes": {"p": "https://ex.org/"}, "created": True,
          "defaultPrefix": "p", "turtle": ""}
    return {"name": "a.json", "active": 1,
            "project": {"format": "semantic-loom/1", "metadata": {}, "bound_rules": [entry]},
            "rules": [{"id": "r", "text": text}],
            "datasets": [ds, {**ds, "defaultPrefix": None, "created": False,
                              "turtle": '@prefix p: <https://ex.org/> .\np:a p:v "été"@fr .\r\n'}]}


def test_round_trip(body):
    status, raw = post("backup", body)
    assert status == 200
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert set(archive.namelist()) == {"manifest.json", "project.json", "datasets/0.ttl",
                                          "datasets/1.ttl", "rules/0.txt"}
    status, value = post("restore", raw)
    assert status == 200
    for i, ds in enumerate(value["datasets"]):
        assert ds.pop("data")["triples"] == i
    assert value == body


def test_project_only(body):
    body.update(datasets=[], active=-1, rules=[])
    del body["project"]["bound_rules"]
    assert post("restore", post("backup", body)[1]) == (200, body)


@pytest.mark.parametrize("case", ["missing", "extra", "hash", "turtle", "index", "prefix"])
def test_invalid_input(body, case):
    if case == "missing":
        body["rules"].clear()
    elif case == "extra":
        body["rules"].append(body["rules"][0])
    elif case == "hash":
        body["rules"][0]["text"] += "!"
    elif case == "turtle":
        body["datasets"][0]["turtle"] = "invalid"
    elif case == "index":
        body["active"] = 2
    else:
        body["datasets"][0]["prefixes"] = []
    assert post("backup", body)[0] == 400


@pytest.mark.parametrize("case", ["duplicate", "unsafe", "missing", "tampered", "version", "invalid turtle"])
def test_invalid_archive(body, case):
    with zipfile.ZipFile(io.BytesIO(post("backup", body)[1])) as archive:
        files = {path: archive.read(path) for path in archive.namelist()}
    manifest = json.loads(files["manifest.json"])
    if case == "unsafe":
        files["../escape"] = b""
        manifest["sha256"]["../escape"] = hashlib.sha256(b"").hexdigest()
    elif case == "missing":
        del files["rules/0.txt"]
    elif case == "tampered":
        files["datasets/1.ttl"] = b""
    elif case == "version":
        manifest["format"] = "unknown"
    elif case == "invalid turtle":
        files["datasets/0.ttl"] = b"invalid"
        manifest["sha256"]["datasets/0.ttl"] = hashlib.sha256(b"invalid").hexdigest()
    files["manifest.json"] = json.dumps(manifest)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, data in files.items():
            archive.writestr(path, data)
        if case == "duplicate":
            with pytest.warns(UserWarning):
                archive.writestr("manifest.json", "{}")
    assert post("restore", buffer.getvalue())[0] == 400


def test_limits_and_header(body, monkeypatch):
    for path in ("backup", "restore"):
        assert post(path, b"", header=False)[0] == 403
        assert post(path, b"", length=server.loom_backup.LIMIT + 1)[0] == 413
        assert post(path, b"broken")[0] == 400
    body["datasets"][0]["turtle"] = "#" * 10000
    raw = post("backup", body)[1]
    monkeypatch.setattr(server.loom_backup, "LIMIT", len(raw))
    assert post("restore", raw)[0] == 413
