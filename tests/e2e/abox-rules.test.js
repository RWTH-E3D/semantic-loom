"use strict";
// Issue #25, part 1: bind a headerless SHACL rule file to a project, validate a
// bound dataset with it, and find each result's instance. Env: BASE_URL, OUT_DIR.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("fs");
const path = require("path");

const OUT = process.env.OUT_DIR;
fs.mkdirSync(OUT, { recursive: true });
const CHAIN = path.join(OUT, "chain.ttl");
fs.writeFileSync(CHAIN, `@prefix ex: <https://example.org/building#> .
${[1, 2, 3, 4, 5, 6].map((i) => `ex:c${i} a ex:Room ; ex:next ex:c${i + 1} .`).join("\n")}
ex:c7 a ex:Room .
`);
const DATA = path.join(OUT, "rooms.ttl"), RULES = path.join(OUT, "room-rules.ttl");
fs.writeFileSync(DATA, `@prefix ex: <https://example.org/building#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
ex:r1 a ex:Room ; ex:area "20.00"^^xsd:decimal .
ex:r2 a ex:Room .
[] a ex:Room .
[] a ex:Room ; ex:area "large" .
`);
// No owl:Ontology header: a rule file as another team keeps it.
fs.writeFileSync(RULES, `@prefix sh: <http://www.w3.org/ns/shacl#> .
@prefix ex: <https://example.org/building#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
ex:RoomShape a sh:NodeShape ; sh:targetClass ex:Room ;
  sh:property [ sh:path ex:area ; sh:minCount 1 ; sh:datatype xsd:decimal ] .
`);

async function pick(page, menu, item, file) {
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: menu, exact: true }).click();
  await page.getByRole("menuitem", { name: item }).click();
  await (await chooser).setFiles(file);
}
const report = (page) => page.locator("#instance-report section.report");

(async () => {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(process.env.BASE_URL);

    // 1. Bind the data and the rule file; the rules are listed read-only in Shapes.
    await pick(page, "Open", /^Open instance data/, DATA);
    await page.locator(".instance-subject").first().waitFor();
    await pick(page, "Open", /^Bind SHACL rules/, RULES);
    await page.locator(".toast", { hasText: "Bound room-rules.ttl" }).waitFor();
    const project = await page.evaluate(() => window.__semanticLoom.project);
    assert.equal(project.bound_rules.length, 1);
    assert.match(project.bound_rules[0].sha256, /^[0-9a-f]{64}$/);
    assert.ok(!JSON.stringify(project).includes("sh:minCount"), "the rule text is not in the project JSON");

    // 2. Validate from the ABox view: the spinner shows while the server works.
    await page.getByRole("button", { name: "ABox", exact: false }).first().click();
    await page.route("**/api/validate-rules", async (route) => { await new Promise((r) => setTimeout(r, 800)); await route.continue(); });
    await page.locator("#instance-validate").click();
    await page.locator("#instance-validating", { hasText: "Validating rooms.ttl" }).waitFor();
    assert.ok(await page.locator("#instance-validating .spinner").isVisible());
    await page.locator(".toast", { hasText: "3 violations" }).waitFor();
    assert.ok(await page.locator("#instance-validating").isHidden(), "the spinner goes away");
    await page.unroute("**/api/validate-rules");

    // 3. The report, under the graph in the ABox view: three violations, two distinct blank nodes, the rule file named.
    await report(page).locator(".verdict", { hasText: "Does not conform" }).waitFor();
    const rows = await report(page).locator("tbody tr").allInnerTexts();
    assert.equal(rows.length, 3, rows.join("\n"));
    const blanks = rows.map((r) => r.match(/_:\S+/)?.[0]).filter(Boolean);
    assert.equal(new Set(blanks).size, 2, `two different blank nodes: ${blanks}`);
    assert.ok(rows.every((r) => r.includes("room-rules.ttl")), "each result names its rule file");
    assert.ok(rows.some((r) => r.includes("ex:RoomShape › ex:area")), "a blank-node shape is named by its owner and path");

    // 4. A result opens its instance; the inspector lists its results.
    await report(page).locator("tbody tr", { hasText: blanks[1] }).click();
    await page.locator("#instance-inspector", { hasText: blanks[1] }).first().waitFor();
    await page.locator("#instance-inspector .results-section", { hasText: "Validation · 1" }).waitFor();
    assert.ok(await page.locator(`.inode.has-violation[data-id="${blanks[1]}"] .count-badge`).isVisible(), "the card is marked");

    // 5. The list: a badge per instance with results, and a filter to only those (r1 conforms).
    assert.equal(await page.locator(".instance-subject .count-badge").count(), 3);
    await page.locator("#instance-problems", { hasText: "3 ⚠" }).click();
    await page.waitForFunction(() => document.querySelectorAll(".instance-subject").length === 3);
    assert.equal(await page.locator(".instance-subject", { hasText: "r1" }).count(), 0);
    await page.locator("#instance-problems").click();

    // 6. Apply checks its change, so the report stays current; an unchecked edit (deleting r2) makes it out of date.
    const inspector = page.locator("#instance-inspector");
    await page.locator('.instance-subject[aria-label="https://example.org/building#r1"]').click();
    await inspector.getByRole("button", { name: "+ Value" }).click();
    await inspector.getByLabel("Predicate").fill("ex:note");
    await inspector.getByLabel("Value of new row", { exact: true }).fill("checked");
    await inspector.locator(".editor-actions .btn.primary").click();
    // The first Apply shows the dataset's earlier results once, to confirm.
    await inspector.locator(".gate.confirm", { hasText: "already has 3 violations or warnings" }).waitFor();
    await inspector.locator(".gate").getByRole("button", { name: "Apply", exact: true }).click();
    await page.locator(".toast", { hasText: "checked, nothing new" }).waitFor();
    assert.equal(await report(page).locator(".report-stale").count(), 0);
    assert.equal(await page.locator(".instance-subject .count-badge").count(), 3);
    await page.locator('.instance-subject[aria-label="https://example.org/building#r2"]').click();
    await inspector.getByRole("button", { name: "Delete instance" }).click();
    await report(page).locator(".report-stale").waitFor();
    assert.equal(await page.locator(".instance-subject .count-badge").count(), 0, "out-of-date results are not shown as marks");
    await page.locator("#instance-validate").click();
    await report(page).locator(".report-stale").waitFor({ state: "detached" });
    assert.equal(await page.locator(".instance-subject .count-badge").count(), 2, "fresh results mark the list again");

    // 6b. The Instances header keeps its caption, count and toggle on one 32 px row (#82).
    const hdr = await page.evaluate(() => {
      const head = document.querySelector("#instance-count").parentElement, hr = head.getBoundingClientRect();
      const rects = ["#instance-count", "#instance-problems", "#new-instance-btn"].map((q) => document.querySelector(q).getBoundingClientRect());
      const title = head.querySelector(".section-title").getBoundingClientRect(), t = document.querySelector("#instance-problems");
      return { head: hr.height, title: title.toJSON(), items: rects.map((r) => r.toJSON()), toggleH: t.getBoundingClientRect().height,
        toggleLines: t.getClientRects().length, label: t.getAttribute("aria-label") };
    });
    assert.equal(hdr.head, 32, "the header row is 32 px");
    assert.equal(hdr.toggleH, 24, "the toggle is a 24 px chip");
    assert.equal(hdr.toggleLines, 1, "the toggle label does not wrap");
    assert.match(hdr.label, /^\d+ with results/, "the full wording stays in the accessible name");
    const ordered = [hdr.title, ...hdr.items];
    ordered.slice(1).forEach((r, i) => assert.ok(r.left - ordered[i].right >= 8 - 0.5, `8 px between header items ${i} and ${i + 1}: ${r.left - ordered[i].right}`));
    for (const r of ordered) assert.ok(Math.abs((r.top + r.height / 2) - (ordered[0].top + ordered[0].height / 2)) <= 9, "header items share one row");

    // 7. Closing the report leaves a button to bring it back.
    await report(page).getByRole("button", { name: "Close report" }).click();
    await page.locator("#instance-report-btn").click();
    await report(page).waitFor();

    // 7b. Opening the report re-fits a graph that would run under it; closing keeps a graph that still fits (#82).
    await pick(page, "Open", /^Open instance data/, CHAIN);
    await page.locator('[data-dataset="chain.ttl"]').waitFor();
    await page.locator('.instance-subject[aria-label="https://example.org/building#c4"]').click();
    await page.selectOption("#instance-hops", "all");
    await page.locator(".inode").nth(5).waitFor();
    const cardsBelow = () => page.evaluate(() => {
      const c = document.querySelector("#instance-canvas").getBoundingClientRect(), rep = document.querySelector("#instance-report .report");
      const limit = rep ? rep.getBoundingClientRect().top : c.bottom;
      return { limit, cards: [...document.querySelectorAll("#instance-world .inode")].map((e) => e.getBoundingClientRect().bottom), top: c.top,
        tops: [...document.querySelectorAll("#instance-world .inode")].map((e) => e.getBoundingClientRect().top), zoom: document.querySelector("#instance-zoom").textContent };
    });
    let g = await cardsBelow();
    assert.ok(g.cards.every((b) => b <= g.limit + 0.5) && g.tops.every((t) => t >= g.top - 0.5), `graph in the canvas before the report: ${JSON.stringify(g)}`);
    // Zoom in so the graph overflows the area above a report, then dock the report.
    await page.locator("#instance-zoom-in").click();
    await page.locator("#instance-validate").click();
    await report(page).waitFor();
    await page.waitForTimeout(300);
    g = await cardsBelow();
    assert.ok(g.cards.every((b) => b <= g.limit + 0.5), `every card above the report after it opens: ${JSON.stringify(g)}`);
    assert.ok(g.tops.every((t) => t >= g.top - 0.5), "and below the canvas top");
    await report(page).getByRole("button", { name: "Close report" }).click();
    await page.locator("#instance-report-btn").waitFor();
    g = await cardsBelow();
    assert.ok(g.cards.every((b) => b <= g.limit + 0.5) && g.tops.every((t) => t >= g.top - 0.5), "the graph still fits once the report closes");
    await page.locator('[data-dataset="rooms.ttl"]').click();

    // 8. The ontology is checked on its own from the Shapes view, without touching the dataset's report.
    await page.getByRole("button", { name: "Shapes", exact: false }).first().click();
    await page.locator("#shapes-check").click();
    await page.locator("#shapes-view section.report .help", { hasText: "The ontology's own" }).waitFor();
    await page.getByRole("button", { name: "ABox", exact: false }).first().click();
    await report(page).locator(".verdict", { hasText: "Does not conform" }).waitFor();

    // 9. After a reload the rule file is still bound and runs.
    await page.waitForTimeout(800);
    await page.reload();
    await page.locator(".instance-subject").first().waitFor();
    await page.locator("#instance-validate").click();
    await page.locator(".toast", { hasText: "2 violations" }).waitFor();

    // 10. The project JSON opened elsewhere names the rule file and asks for it again.
    const saved = await page.evaluate(() => window.__semanticLoom.project);
    await page.evaluate((raw) => window.__semanticLoom.open(raw, "moved.json"), saved);
    await page.getByRole("button", { name: "Shapes", exact: false }).first().click();
    const row = page.locator(".rule-row.missing", { hasText: "room-rules.ttl" });
    await row.waitFor();
    const chooser = page.waitForEvent("filechooser");
    await row.getByRole("button", { name: "Bind file…" }).click();
    await (await chooser).setFiles(RULES);
    await page.locator(".rule-row:not(.missing)", { hasText: "room-rules.ttl" }).waitFor();

    assert.deepEqual(errors, []);
    console.log("PASS rules: bind, validate with progress, distinct blank nodes, reveal, reload, rebind");
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exit(1); });
