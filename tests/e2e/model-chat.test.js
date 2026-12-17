"use strict";
// Issue #30: Semantic Loom's own panel talks to a configured model. A fake endpoint speaks
// OpenAI Chat Completions and Anthropic Messages with scripted tool calls: the
// model reads the draft, proposes an edit that is blocked, corrects it, and the
// user applies it; a follow-up revises 20 → 24 into 20 → 26. Provider errors and
// a model that calls no tool are shown; a reload reconnects. The key stays out of
// the page. Env: BASE_URL, OUT_DIR.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const http = require("http");
const path = require("path");

const OUT = process.env.OUT_DIR;
fs.mkdirSync(OUT, { recursive: true });
const DATA = path.join(OUT, "building.ttl");
fs.writeFileSync(DATA, `@prefix ex: <https://example.org/building#> .
@prefix inst: <https://example.org/building/id/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
inst:Room101 a ex:Room ; ex:area "20"^^xsd:decimal .
`);
const PROJECT = {
  metadata: { ontoIRI: "https://example.org/building", defaultPrefix: "ex", prefixes: ["ex=https://example.org/building#"] },
  classes: [{ id: "ex:Room", label_en: "Room" }],
  data_properties: [{ id: "ex:area", domain: ["ex:Room"], range: ["xsd:decimal"] }],
};
const KEY = "sk-test-0123456789-secret";

// ---- the fake model: the next step follows from the conversation so far.
const seen = [];
function plan(userText, results) {
  // results: the tool results since the user's last text, as parsed JSON (or text).
  if (/fail/.test(userText)) return { status: 500 };
  if (/hello/.test(userText)) return { text: "Hello!" };
  const to = (userText.match(/(\d+)\s*$/) || [])[1] || "24";
  // The active tab's dataset: a reload brings the earlier tab back next to the new one.
  const ds = () => results[0]?.tabs?.find((t) => t.active)?.datasets?.[0]?.id;
  const area = (from) => [
    { op: "remove", dataset: ds(), s: "Room101", p: "ex:area", o: { value: from, datatype: "xsd:decimal" }, action: "Room101 area" },
    { op: "add", dataset: ds(), s: "Room101", p: "ex:area", o: { value: to, datatype: "xsd:decimal" }, action: "Room101 area" },
  ];
  const k = results.length;
  if (k === 0) return { call: ["session", {}] };
  // The first command proposes from a wrong value first and corrects it after the check.
  // A follow-up request (#57): its first proposal is blocked, the correction replaces only
  // this request's operations, and the area change of the earlier request stays.
  if (userText === "Also create Garage") {
    if (k === 1) return { call: ["propose", { instruction: userText, ops: [
      { op: "create", sheet: "classes", id: "ex:Garage", fields: {}, action: "Create Garage" },
      { op: "delete", sheet: "classes", id: "ex:Nothing", action: "Create Garage" },
    ] }] };
    if (k === 2) return { call: ["propose", { instruction: userText, ops: [
      { op: "create", sheet: "classes", id: "ex:Garage", fields: {}, action: "Create Garage" },
    ] }] };
    if (k === 3) return { call: ["proposal", { wait_seconds: 30 }] };
    return { text: "Added Garage." };
  }
  if (to === "24") {
    if (k === 1) return { call: ["propose", { instruction: userText, ops: area("21") }] };
    if (k === 2) return { call: ["propose", { instruction: userText, ops: area("20") }] };
    if (k === 3) return { call: ["proposal", { wait_seconds: 30 }] };
  } else {
    if (k === 1) return { call: ["propose", { replace: true, instruction: userText, ops: area("20") }] };
    if (k === 2) return { call: ["proposal", { wait_seconds: 30 }] };
  }
  return { text: `Proposed Room101 area ${to}.` };
}
const parse = (t) => { try { return JSON.parse(t); } catch { return t; } };
let callSeq = 0;
const check = (body) => body.tools?.length === 1 && (body.tools[0].function?.name || body.tools[0].name) === "connection_check";
function openai(body) {
  if (check(body)) return { status: 200, body: { choices: [{ index: 0, message: { role: "assistant", content: null, tool_calls: [{ id: "k", type: "function", function: { name: "connection_check", arguments: "{}" } }] }, finish_reason: "tool_calls" }] } };
  const msgs = body.messages;
  const last = msgs.map((m) => m.role === "user").lastIndexOf(true);
  const results = msgs.slice(last + 1).filter((m) => m.role === "tool").map((m) => parse(m.content));
  const step = plan(msgs[last].content, results);
  if (step.status) return step;
  const message = step.call
    ? { role: "assistant", content: null, tool_calls: [{ id: `c${++callSeq}`, type: "function", function: { name: step.call[0], arguments: JSON.stringify(step.call[1]) } }] }
    : { role: "assistant", content: step.text };
  return { status: 200, body: { id: "x", object: "chat.completion", choices: [{ index: 0, message, finish_reason: step.call ? "tool_calls" : "stop" }] } };
}
function anthropic(body) {
  const msgs = body.messages;
  const last = msgs.map((m) => m.role === "user" && typeof m.content === "string").lastIndexOf(true);
  const results = msgs.slice(last + 1).flatMap((m) => (Array.isArray(m.content) ? m.content : []))
    .filter((b) => b.type === "tool_result").map((b) => parse(typeof b.content === "string" ? b.content : b.content?.[0]?.text));
  const step = plan(msgs[last].content, results);
  if (step.status) return step;
  const content = step.call ? [{ type: "tool_use", id: `t${++callSeq}`, name: step.call[0], input: step.call[1] }] : [{ type: "text", text: step.text }];
  return { status: 200, body: { id: "m", type: "message", role: "assistant", content, stop_reason: step.call ? "tool_use" : "end_turn" } };
}
const fake = http.createServer((req, res) => {
  let raw = "";
  req.on("data", (c) => { raw += c; });
  req.on("end", () => {
    const body = JSON.parse(raw || "{}");
    seen.push({ url: req.url, auth: req.headers.authorization || req.headers["x-api-key"] || "", body });
    const out = req.url.endsWith("/messages") ? anthropic(body) : openai(body);
    res.writeHead(out.status, { "Content-Type": "application/json" });
    res.end(JSON.stringify(out.body || { error: { message: "boom" } }));
  });
});

(async () => {
  await new Promise((r) => fake.listen(0, "127.0.0.1", r));
  const endpoint = `http://127.0.0.1:${fake.address().port}/v1`;
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 760 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const load = async () => {
      await page.goto(process.env.BASE_URL);
      await page.evaluate((raw) => window.__semanticLoom.open(raw, "building.json"), PROJECT);
      const chooser = page.waitForEvent("filechooser");
      await page.getByRole("button", { name: "Open", exact: true }).click();
      await page.getByRole("menuitem", { name: /^Open instance data/ }).click();
      await (await chooser).setFiles(DATA);
      await page.locator(".instance-subject").first().waitFor();
    };
    await load();
    const panel = page.locator("#command-panel");
    // Room101's area as its card on the graph shows it.
    const area = async () => {
      await page.evaluate(() => window.__semanticLoom.setView("instances"));
      const card = page.locator('#instance-world [data-id="https://example.org/building/id/Room101"]');
      return [...(await card.innerText()).matchAll(/ex:area\s+(\S+)/g)].map((m) => m[1]);
    };

    // Set up a model in Connections: the key goes to the local server once.
    await page.locator("#model-btn").click();
    await panel.waitFor();
    await page.locator("#panel-connections").click();
    await page.locator("#model-add").click();
    await page.fill("#model-label", "Fake OpenAI");
    await page.fill("#model-base", endpoint);
    await page.fill("#model-name", "fake-chat-1");
    await page.fill("#model-key", KEY);
    await page.locator("#model-save").click();
    await page.locator(".model-entry", { hasText: "Fake OpenAI" }).waitFor();
    assert.match(await page.locator(".model-entry").innerText(), /key …cret/);
    // Test answers in the row (a toast would sit under the modal dialog).
    await page.locator(".model-entry").getByRole("button", { name: "Test" }).click();
    await page.locator(".model-test").waitFor({ timeout: 30000 });
    assert.match(await page.locator(".model-test").innerText(), /Works/);
    const leaked = await page.evaluate((key) => [document.documentElement.outerHTML, JSON.stringify({ ...localStorage }), JSON.stringify({ ...sessionStorage })].some((t) => t.includes(key)), KEY);
    assert.equal(leaked, false, "the key is not in the page or its storage");
    const listed = await page.evaluate(() => fetch("api/models").then((r) => r.text()));
    assert.ok(!listed.includes(KEY), "the settings API does not return the key");
    await page.locator("#model-dialog").getByRole("button", { name: "Close" }).click();

    // A command: the model reads, proposes from a wrong value, is told, corrects, waits for the check.
    const input = panel.locator(".cp-input");
    await input.fill("Set the area of Room101 to 24");
    await input.press("Enter");
    await panel.locator(".cp-say", { hasText: "Proposed Room101 area 24." }).waitFor({ timeout: 30000 });
    // Tool calls are one quiet line; their names open on demand.
    const steps = panel.locator(".cp-steps").first();
    assert.match(await steps.locator("summary").innerText(), /^Used 4 tools/);
    assert.ok(await steps.locator(".cp-steps-list").isHidden());
    await steps.locator("summary").click();
    assert.deepEqual((await steps.locator(".cp-steps-list li").allInnerTexts()).map((t) => t.split(" ")[0]), ["session", "propose", "propose", "proposal"]);
    await steps.locator("summary").click();
    assert.match(await panel.locator(".cp-billing").innerText(), /fake-chat-1 at 127\.0\.0\.1.*billed to your API account/);
    assert.equal(await panel.locator(".cp-change").count(), 1);
    assert.equal(await panel.locator(".cp-change .cp-new").innerText(), '"24"^^xsd:decimal');
    assert.ok(seen.every((r) => r.auth === `Bearer ${KEY}`), "the server sends the key to the endpoint");
    const blocked = seen.flatMap((r) => r.body.messages).filter((m) => m.role === "tool").map((m) => m.content).find((c) => c.includes('"blocked"'));
    assert.match(blocked, /area|21/, "the model received the structural error");
    assert.deepEqual(await area(), ["20"], "nothing changed yet");

    // A follow-up revises the pending proposal: one change 20 → 26, marked revised.
    assert.match(await input.getAttribute("placeholder"), /Revise the current proposal \(1 action\)/);
    await input.fill("Make it 26");
    await input.press("Enter");
    await panel.locator(".cp-say", { hasText: "Proposed Room101 area 26." }).waitFor({ timeout: 30000 });
    const followUp = seen.at(-1).body.messages;
    assert.ok(followUp.some((m) => m.role === "user" && m.content === "Set the area of Room101 to 24"), "the follow-up continues the command's conversation");
    assert.equal(await panel.locator(".cp-change").count(), 1);
    assert.equal(await panel.locator(".cp-change .cp-old").innerText(), '"20"^^xsd:decimal');
    assert.equal(await panel.locator(".cp-change .cp-new").innerText(), '"26"^^xsd:decimal');
    assert.equal(await panel.locator(".cp-revised").innerText(), "revised");
    await page.screenshot({ path: path.join(OUT, "model-chat.png") });

    // Renaming the model while a command runs: the panel's model button shows the new name.
    assert.match(await page.locator("#panel-connections").innerText(), /Fake OpenAI/);
    await page.locator("#panel-connections").click();
    await page.locator("#model-dialog").getByRole("button", { name: "Edit", exact: true }).first().click();
    await page.fill("#model-label", "Renamed OpenAI");
    await page.locator("#model-save").click();
    await page.locator(".model-entry", { hasText: "Renamed OpenAI" }).waitFor();
    await page.locator("#model-dialog").getByRole("button", { name: "Close" }).click();
    assert.match(await page.locator("#panel-connections").innerText(), /Renamed OpenAI/);

    // A question while the proposal waits: the proposal stays after the turn that made it, the question follows it.
    await input.fill("hello");
    await input.press("Enter");
    await panel.locator(".cp-say", { hasText: "Hello!" }).waitFor({ timeout: 30000 });
    assert.ok(await panel.evaluate((p) => {
      const group = p.querySelector(".cp-group"), turn = [...p.querySelectorAll(".cp-turn")].find((t) => t.textContent === "hello");
      return Boolean(group && turn && group.compareDocumentPosition(turn) & Node.DOCUMENT_POSITION_FOLLOWING);
    }), "the later question comes after the proposal");
    assert.equal(await panel.locator(".cp-change").count(), 1, "the proposal still waits");

    // Hide and reopen keep the draft and the proposal.
    await input.fill("draft kept");
    await panel.getByRole("button", { name: /^Minimize/ }).click();
    await page.locator("#model-btn").click();
    assert.equal(await input.inputValue(), "draft kept");
    assert.equal(await panel.locator(".cp-change").count(), 1);
    await input.fill("");

    // Apply both edits together and undo them separately.
    await input.fill("Also create Garage");
    await input.press("Enter");
    await panel.locator(".cp-say", { hasText: "Added Garage." }).waitFor({ timeout: 30000 });
    assert.equal(await panel.locator(".cp-change").count(), 2);
    const garage = () => page.evaluate(() => window.__semanticLoom.project.classes.some((c) => c.id === "ex:Garage"));
    await page.locator("#proposal-apply").click();
    await panel.locator(".cp-phase", { hasText: "Applied" }).waitFor();
    assert.ok(await garage());
    await page.locator("#undo-btn").click();
    assert.ok(!await garage());
    assert.deepEqual(await area(), ["26"]);
    await page.locator("#undo-btn").click();
    assert.deepEqual(await area(), ["20"]);
    await page.locator("#redo-btn").click();

    // A provider error is shown; a model may answer a question without tools.
    await input.fill("please fail");
    await input.press("Enter");
    await panel.locator(".cp-error").waitFor({ timeout: 30000 });
    assert.ok(!(await panel.innerText()).includes(KEY));
    await page.locator("#command-new").click();
    await input.fill("hello");
    await input.press("Enter");
    await panel.locator(".cp-say", { hasText: "Hello!" }).waitFor({ timeout: 30000 });
    await page.locator("#command-new").click();

    // Anthropic Messages, after a reload (the page pairs again).
    await load();
    await page.locator("#model-btn").click();
    await page.locator("#panel-connections").click();
    await page.locator("#model-add").click();
    await page.fill("#model-label", "Fake Anthropic");
    await page.selectOption("#model-protocol", "anthropic-messages");
    await page.fill("#model-base", endpoint);
    await page.fill("#model-name", "fake-claude-1");
    await page.fill("#model-key", KEY);
    await page.locator("#model-save").click();
    await page.locator(".model-entry", { hasText: "Fake Anthropic" }).locator('input[type="radio"]').check();
    await page.locator("#model-dialog").getByRole("button", { name: "Close" }).click();
    const before = seen.length;
    await input.fill("Set the area of Room101 to 24");
    await input.press("Enter");
    await panel.locator(".cp-say", { hasText: "Proposed Room101 area 24." }).waitFor({ timeout: 30000 });
    assert.ok(seen.slice(before).every((r) => r.url.endsWith("/v1/messages") && r.auth === KEY));
    await page.locator("#proposal-apply").click();
    await panel.locator(".cp-phase", { hasText: "Applied" }).waitFor();
    assert.deepEqual(await area(), ["24"]);

    assert.deepEqual(errors, []);
    console.log("PASS model chat: settings without the key in the page, both protocols, blocked then corrected, follow-up revision, hide/reopen, apply, errors, reload");
  } finally {
    await browser.close();
    fake.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
