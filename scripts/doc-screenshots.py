"""Regenerate the documentation screenshots in docs/images/ from the real editor.

    uv run --with playwright python scripts/doc-screenshots.py [--only NAME ...] [--chromium PATH]

Starts scripts/gui-server.py on a free port, drives the GUI in headless Chromium
(1600x960, a fresh browser context per image) through its own UI and the page's
`window.__semanticLoom` / MCP `propose` tool, and writes one PNG per image.
The building ontology is data/example.json; the building instance data is
defined below. Fonts are whatever the system has: IBM Plex is
not bundled, so a machine without it renders DejaVu Sans / DejaVu Sans Mono.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "images"
VIEWPORT = {"width": 1600, "height": 960}
CHROMIUM_CACHE = sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome"))

BUILDING_TTL = """\
@prefix ex: <https://example.org/building#> .
@prefix inst: <https://example.org/building/id/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

inst:HQ a ex:Building ; rdfs:label "Head office" ; ex:hasStorey inst:Ground, inst:First .
inst:Ground a ex:Storey ; rdfs:label "Ground floor" ; ex:hasSpace inst:Lobby, inst:RM-101, inst:RM-102 .
inst:First a ex:Storey ; rdfs:label "First floor" ; ex:hasSpace inst:RM-201, inst:RM-202 .
inst:Lobby a ex:Space ; rdfs:label "Lobby"@en .
inst:RM-101 a ex:Room ; ex:area 24.5 ; ex:identifier "RM-101" ; ex:hasWindow inst:W-101a, inst:W-101b .
inst:RM-102 a ex:Room ; ex:area 18.0 ; ex:identifier "RM-102" ; ex:hasWindow inst:W-102 .
inst:RM-201 a ex:Room ; ex:area 32.0 ; ex:identifier "RM-201" ; ex:hasWindow inst:W-201 .
inst:RM-202 a ex:Room ; ex:area "-4"^^xsd:decimal ; ex:identifier "rm-202" .
inst:W-101a a ex:Window .
inst:W-101b a ex:Window .
inst:W-102 a ex:Window .
inst:W-201 a ex:Window .
"""

def with_windowed_rooms(expression: str) -> dict:
    """The building example plus ex:WindowedRoom."""
    project = json.loads(json.dumps(EXAMPLE))
    project["classes"].append({"id": "ex:WindowedRoom", "equivalentClassExpression": expression})
    return project


EXAMPLE = json.loads((ROOT / "data" / "example.json").read_text(encoding="utf-8"))
ROOMS_UPLOAD = {"name": "rooms.ttl", "mimeType": "text/turtle",
                "buffer": (ROOT / "tests" / "fixtures" / "shacl-rooms.ttl").read_bytes()}


class Session:
    """One image: a fresh browser context and page on the running server."""

    def __init__(self, browser, base: str):
        self.context = browser.new_context(viewport=VIEWPORT, device_scale_factor=1)
        # The one-time write-target hint would hang a bubble under the graph row.
        self.context.add_init_script("try { localStorage.setItem('loom.graphWriteHintSeen', '1'); } catch {}")
        self.page = self.context.new_page()
        self.errors: list[str] = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(base, wait_until="load")
        self.page.wait_for_function("window.__semanticLoom")
        self.base = base

    def open(self, raw: dict, name: str) -> None:
        self.page.evaluate("([raw, name]) => window.__semanticLoom.open(raw, name)", [raw, name])
        self.page.wait_for_timeout(300)

    def bind(self, name: str, text: str) -> None:
        self.page.locator("#instance-file-input").set_input_files(
            {"name": name, "mimeType": "text/turtle", "buffer": text.encode()})
        self.page.locator(f'[data-dataset="{name}"][aria-current="true"]').wait_for()

    def term(self, text: str):
        return self.page.locator("#term-list .term, .sidebar .term").filter(has_text=text).first

    def shot(self, name: str) -> None:
        """Save the page: nothing focused, pointer parked on empty header space."""
        page = self.page
        page.evaluate("document.activeElement && document.activeElement.blur()")
        page.mouse.move(700, 12)
        page.wait_for_selector("#toast", state="hidden", timeout=15000)  # toasts are real app state: let them expire
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / f"{name}.png"))
        self.context.close()
        if self.errors:
            print(f"  page errors in {name}: {self.errors}", file=sys.stderr)


# ---- the images -------------------------------------------------------------

def subject(s: Session, local: str):
    return s.page.locator(f'.instance-subject[aria-label="https://example.org/building/id/{local}"]')


def abox_of_building(s: Session) -> None:
    s.open(EXAMPLE, "example.json")
    s.bind("building.ttl", BUILDING_TTL)
    s.page.locator("#view-instances").click()
    s.page.locator("#instance-world [data-id]").first.wait_for()
    s.page.locator("#instance-hops").select_option("2")
    s.page.wait_for_timeout(300)


def validate_dataset(s: Session) -> None:
    s.page.locator("#instance-validate").click()
    s.page.locator("#instance-report .report").wait_for(timeout=30000)
    s.page.wait_for_timeout(500)


def canvas_overview(s: Session):
    s.open(EXAMPLE, "example.json")
    s.term("ex:Room").click()
    s.shot("canvas-overview")


def shapes_view(s: Session):
    s.open(EXAMPLE, "example.json")
    s.page.locator("#view-shapes").click()
    s.term("ex:RoomShape").click()
    s.shot("shacl-shapes-view")


def abox_view(s: Session):
    abox_of_building(s)
    subject(s, "RM-101").click()
    s.page.wait_for_timeout(600)
    s.shot("abox-view")


def abox_validation(s: Session):
    abox_of_building(s)
    subject(s, "RM-202").click()
    validate_dataset(s)
    s.page.locator("#instance-center").click()  # fit the neighbourhood into the space above the report
    s.page.wait_for_timeout(600)
    s.shot("abox-validation")


def ask_proposal(s: Session):
    abox_of_building(s)
    page = s.page
    subject(s, "RM-202").click()
    validate_dataset(s)
    page.locator("#instance-center").click()  # fit above the report, then close it: the zoom stays
    page.wait_for_timeout(600)
    page.locator("#instance-report .report").get_by_role("button", name="Close").click()
    # Pair a model client through the panel's Connections, as a user would.
    page.locator("#model-btn").click()
    page.locator("#panel-connections").click()
    page.get_by_role("button", name="Make token").click()
    url, token = page.locator("#model-url").input_value(), page.locator("#model-token").input_value()
    page.get_by_role("button", name="Connect this page").click()
    page.get_by_role("button", name="Turn off").wait_for()
    page.locator("#model-dialog").get_by_role("button", name="Close").click()

    def call(name, **arguments):
        reply = s.context.request.post(url, headers={"Authorization": f"Bearer {token}"}, data={
            "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        result = reply.json()["result"]
        assert not result.get("isError"), result
        return result["structuredContent"]

    ds = call("session")["tabs"][0]["datasets"][0]["id"]
    dec = lambda v: {"value": v, "datatype": "xsd:decimal"}
    string = lambda v: {"value": v, "datatype": "xsd:string"}
    proposal = call("propose", instruction="Fix the identifier and area of RM-202 and give it a window", ops=[
        {"op": "remove", "dataset": ds, "s": "RM-202", "p": "ex:identifier", "o": string("rm-202"), "action": "Fix RM-202's identifier"},
        {"op": "add", "dataset": ds, "s": "RM-202", "p": "ex:identifier", "o": string("RM-202"), "action": "Fix RM-202's identifier"},
        {"op": "remove", "dataset": ds, "s": "RM-202", "p": "ex:area", "o": dec("-4"), "action": "Fix RM-202's area"},
        {"op": "add", "dataset": ds, "s": "RM-202", "p": "ex:area", "o": dec("21.5"), "action": "Fix RM-202's area"},
        {"op": "add", "dataset": ds, "s": "W-202", "p": "rdf:type", "o": "ex:Window", "action": "Add the window W-202"},
        {"op": "add", "dataset": ds, "s": "RM-202", "p": "ex:hasWindow", "o": "W-202", "action": "Add the window W-202"},
    ])
    state = call("proposal", id=proposal["id"], wait_seconds=30)
    assert state["phase"] == "ready", state
    page.locator("#command-panel").wait_for()
    page.wait_for_timeout(500)
    s.shot("ask-proposal")


def shapes_row(s: Session, path: str):
    return s.page.locator("#shapes-view tr").filter(has_text=path).first


def run_shapes_validation(s: Session, selected_row_text: str | None = None) -> None:
    """Validate tests/fixtures/shacl-rooms.ttl from the Shapes view's dialog."""
    page = s.page
    page.locator("#shapes-validate").click()
    page.locator("#validate-dialog input[type=file]").set_input_files(ROOMS_UPLOAD)
    page.locator("#validate-dialog").get_by_role("button", name="Validate", exact=True).click()
    page.locator("#shapes-view .report").wait_for(timeout=30000)
    page.wait_for_timeout(500)


def shacl_property_constraint(s: Session):
    s.open(EXAMPLE, "example.json")
    s.page.locator("#view-shapes").click()
    shapes_row(s, "ex:area").locator("td").first.click()
    s.shot("shacl-property-constraint")


def shacl_live_check(s: Session):
    page = s.page
    s.open(EXAMPLE, "example.json")
    page.locator("#view-shapes").click()
    shapes_row(s, "ex:area").locator("td").first.click()
    page.locator('#inspector [data-f="ps-max"]').fill("x")
    page.evaluate("document.activeElement.blur()")
    page.wait_for_timeout(400)
    page.locator("#problems-btn").click()
    page.locator("#problems-panel").wait_for()
    s.shot("shacl-live-check")


def scroll_inspector_to_end(s: Session) -> None:
    s.page.evaluate("(() => { const i = document.getElementById('inspector'); i.scrollTop = i.scrollHeight; })()")
    s.page.wait_for_timeout(200)


def shacl_class_shapes(s: Session):
    s.open(EXAMPLE, "example.json")
    s.term("ex:Room").click()
    scroll_inspector_to_end(s)
    s.shot("shacl-class-shapes")


def shacl_validate_dialog(s: Session):
    page = s.page
    s.open(EXAMPLE, "example.json")
    s.term("ex:Room").click()
    page.locator("#view-shapes").click()
    scroll_inspector_to_end(s)
    page.locator("#shapes-validate").click()
    page.locator("#validate-dialog input[type=file]").set_input_files(ROOMS_UPLOAD)
    page.locator("#validate-dialog").get_by_text("rooms.ttl").wait_for()
    s.shot("shacl-validate-dialog")


def shacl_validation_report(s: Session):
    page = s.page
    s.open(EXAMPLE, "example.json")
    page.locator("#view-shapes").click()
    run_shapes_validation(s)
    page.locator("#shapes-view .report tr").filter(has_text="ex:room-14").filter(has_text="ex:area").first.click()
    page.wait_for_timeout(300)
    s.shot("shacl-validation-report")


def manchester(s: Session):
    page = s.page
    s.open(with_windowed_rooms(""), "example.json")
    s.term("ex:WindowedRoom").click()
    box = page.locator("#inspector .field").filter(has_text="Equivalent class definition").locator("textarea")
    box.fill("ex:Room and ((ex:hasWindow min 2 ex:Window) or (ex:hasSpace some ex:Room))")
    page.evaluate("document.activeElement.blur()")
    page.wait_for_timeout(400)
    # Scroll the inspector so the definition and the fields around it are in view.
    page.evaluate("""(() => {
      const insp = document.getElementById('inspector');
      const label = [...insp.querySelectorAll('label, .label, span, div')].find((e) => e.textContent.trim() === 'Sub-class of');
      insp.scrollTop += label.getBoundingClientRect().top - insp.getBoundingClientRect().top - 69;
    })()""")
    page.wait_for_timeout(200)
    s.shot("manchester-expression")


def building_inference(s: Session):
    page = s.page
    s.open(with_windowed_rooms("ex:Room and (ex:hasWindow some ex:Window)"), "example.json")
    s.bind("building.ttl", BUILDING_TTL)
    page.locator("#view-instances").click()
    page.locator("#instance-world [data-id]").first.wait_for()
    page.locator("#run-reasoning").click()
    dialog = page.get_by_role("dialog", name="Run reasoning")
    dialog.get_by_label("OWL 2 RL").select_option("data")
    dialog.get_by_role("button", name=re.compile("^Run")).click()
    dialog.wait_for(state="detached")
    page.locator("#instance-hops").select_option("1")
    subject(s, FOCUS).click()
    page.wait_for_timeout(800)
    page.evaluate("(() => { const i = document.getElementById('instance-inspector'); i.scrollTop = i.scrollHeight; })()")
    page.wait_for_timeout(200)
    s.shot("building-inference")


FOCUS = "HQ"
IMAGES = {"canvas-overview": canvas_overview, "shacl-shapes-view": shapes_view, "abox-view": abox_view,
          "abox-validation": abox_validation, "ask-proposal": ask_proposal,
          "manchester-expression": manchester, "building-inference": building_inference,
          "shacl-property-constraint": shacl_property_constraint, "shacl-live-check": shacl_live_check,
          "shacl-class-shapes": shacl_class_shapes, "shacl-validate-dialog": shacl_validate_dialog,
          "shacl-validation-report": shacl_validation_report}


def start_server() -> tuple[subprocess.Popen, str]:
    # An empty HOME keeps the server from reading the user's saved models and tokens
    # (~/.config/semantic-loom), which would otherwise show in the Connections dialog.
    home = tempfile.mkdtemp(prefix="loom-doc-home-")
    env = {**os.environ, "HOME": home, "XDG_CONFIG_HOME": home + "/.config", "USERPROFILE": home}
    proc = subprocess.Popen([sys.executable, "-u", str(ROOT / "scripts" / "gui-server.py"), "--port", "0"],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, cwd=ROOT, env=env)
    line = proc.stdout.readline()
    match = re.search(r"http://\S+", line)
    if not match:
        proc.kill()
        raise SystemExit(f"gui-server did not start: {line!r}")
    return proc, match.group(0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--only", action="append", choices=sorted(IMAGES), help="only this image; repeatable")
    parser.add_argument("--chromium", help="Chromium executable (default: Playwright's cache)")
    args = parser.parse_args()
    executable = args.chromium or (str(CHROMIUM_CACHE[-1]) if CHROMIUM_CACHE else None)
    proc, base = start_server()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=executable)
            for name in args.only or list(IMAGES):
                print(name)
                IMAGES[name](Session(browser, base))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
