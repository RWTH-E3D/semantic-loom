# Changelog

## v0.5.2

### Workspace

- The status bar reads **No ontology problems**: it covers the ontology, not
  the validation of instance data.
- The message with **Ctrl+Z to undo** stays for seven seconds instead of 2.6.
- **+ Graph** no longer looks disabled.
- The **TBox**, **ABox** and **Shapes** buttons show their names on hover or
  keyboard focus, like the level icons. A window under 640 px high no longer
  cuts these names off, and shades the edge of the rail that scrolls.
- In a project with named graphs, the ABox list no longer shows the merged
  dataset under **All**.

### Keyboard and accessibility

- Selecting a term or an instance with the keyboard keeps the focus on it.
- The accessible name of a level icon includes its visible text.
- **Escape** closes the term list that lies over a window up to 900 px wide.

## v0.5.1

### Workspace

- An icon rail at the left edge replaces the view switch above the term list.
  It holds TBox, ABox and Shapes and the levels of the current view. Each
  icon shows only its level (classes, object properties, instances, …), and
  the list stays open while you select. **All** lists every level.
- The side panel and the inspector open and close with an arrow at their
  edge, and the browser remembers it. **New instance** opens the inspector
  for its form.
- A search that finds nothing in one level offers the matches in the others.
- Selecting a datatype highlights the data properties that use it.
- In windows up to 900 px wide the term list opens over the view. It was
  missing there before.

## v0.5.0

### TriG and named graphs

- Preview the default and named graphs in TriG files. Choose graphs for
  project import, instance editing, SHACL rules or validation.
- Keep graph membership when opening TriG projects. Switch scope,
  choose a write graph and inspect duplicate statement origins.
- Navigate graph projects from a searchable graph row. The write graph is
  marked ✎ on its chip; click a graph's name to write there. **Show only**
  is in the chip's context menu. The ABox inspector shows where edits go,
  and the write graph is locked while edits are unapplied.
- Export the ontology, shapes and datasets as separate graphs in one
  TriG file.
- Read, validate and export graph selections through MCP. Review graph
  changes and statement moves before applying them.
- Read TriG as a union from the CLI and inline MCP proposals. Request
  a TriG download through MCP with `export_project`.

### Workspace

- Drop RDF in any view to open a project, add to a target graph or import
  only instances. New projects retain the selected TriG graph boundaries.
- Each project tab shows its own unsaved dot and status, and **Run
  reasoning** sits on the tab row in every view, with TBox-only or
  TBox-plus-dataset scope for the active project. Each tab keeps its own
  results and marks them outdated after edits.
- One type scale (11 / 12 / 13 / 16 px), one spacing scale and fixed-height
  bars across the editor. Bars collapse their labels to icons instead of
  wrapping when the window narrows; field help shows as a tooltip.

### Model clients

- Start OWL 2 RL runs over MCP and retrieve their status, scope and findings
  from the same project run shown in the browser.
- Tool results stay small for models with short context windows: `read` and
  `neighbors` cut literals over 400 characters and state their full length,
  and search hits without `rdfs:label` show a short literal as their label.

## v0.4.1

- Create an ABox dataset, add instances and define shapes in a single
  reviewed proposal. Import inline Turtle into a new or existing dataset.
- Run SHACL validation on demand through MCP and page through the results.
  Reports flag changes made while validation was running.
- Save the active project in the browser or request downloads through MCP.
  Export project JSON, ontology, shapes, instance data, combined Turtle,
  an ontology bundle or a portable backup.
- Move a project between browsers with **Export ▸ Backup · .loom.zip** and
  **Open ▸ Restore backup…**. The archive includes every current dataset
  and bound rule file. Restore opens a separate copy with a new edit history.

## v0.4.0

Completes the ABox and model-assisted editing release (epic #19) and most
of SHACL Core in the Shapes view (epic #49).

### New name: Semantic Loom

Simple Ontology Generator is now **Semantic Loom**: it edits instance data
and SHACL rules next to the ontology, not only ontologies. The repositories
are `semantic-loom`. Names that change with it:

- **Project files** are `"format": "semantic-loom/1"`; files with
  `simple-ontology/1` are refused. Change that line in older project files
  by hand.
- **Browser storage** has new names (`semantic-loom:*`, the IndexedDB
  database `semantic-loom-abox`). Projects and data saved in the browser
  before the update are not carried over: export them first.
- **Model clients**: the MCP server is `loom` (was `sog`), the token
  variable in the docs `LOOM_MCP_TOKEN`, and new tokens start with
  `loom_`. Earlier tokens keep working. Register the client again under the
  new name.
- **Settings** live in `~/.config/semantic-loom/` (`%APPDATA%\semantic-loom`
  on Windows), or `$LOOM_CONFIG_DIR`. The first start copies the old
  `~/.config/sog/` there; `$SOG_CONFIG_DIR` is still read.
- **Scripts**: `scripts/generator.py` (was `simple-ontology-generator.py`),
  `mcp_bridge.py`, `model_chat.py` and `model_api.py` (were
  `sog_bridge.py`, `sog_chat.py`, `sog_models.py`). Run the CLI as
  `uv run python scripts/generator.py`.
- The page sends `X-Semantic-Loom: 1` (was `X-Ontology-Canvas`) with its
  API requests. XML catalogs mark their entries `id="semantic-loom"`.
  PROV-O exports name the software agent "Semantic Loom".
- The Python project is `semantic-loom`.
- Unchanged: the agent skill `simple-ontology-generator` and its script
  `scripts/generate.py`.

### Model-assisted editing

- **Ask** opens a frosted command panel at the bottom of the canvas. A
  model configured in **Connections** answers questions about the open
  projects and proposes changes. The model can use an OpenAI-compatible or
  Anthropic API endpoint, with its own key and an optional
  `reasoning_effort`. Settings and keys live in `~/.config/semantic-loom/`, never in
  projects.
- Nothing changes until you apply a proposal. Every action is planned and
  checked first:
  - structure and references;
  - lint;
  - SHACL, against the project's shapes and bound rule files.

  A new or worse violation blocks the proposal. Remaining results need an
  explicit confirm. A manual edit makes the proposal stale, and it is
  rebuilt from the current drafts.
- Proposals cover ontology terms, restrictions, metadata, namespaces,
  project-owned SHACL shapes and instance data. One applied action is one
  undo step.
- **A follow-up request adds to a proposal you have not applied** (#57).
  Before, a new proposal replaced the pending one, and the changes of the
  earlier request were lost without notice. A correction after a blocked
  check replaces only the current request's changes; `propose` with
  `replace: true` drops all pending changes, for when you ask the model to
  redo them. Changes a new proposal no longer has are struck through and
  marked **dropped**.
- **One proposal can change several open project tabs.** The changes are
  grouped by project, checked against each other's proposed state, and
  applied all or nothing. One IndexedDB transaction records them as a batch,
  which is completed after a crash. A waiting proposal survives a page reload
  and is checked again.
- **External MCP clients.** Codex CLI, Claude Code or another client in your
  own terminal can use the same tools: `session`, `search`, `read`,
  `neighbors`, `rules`, `problems`, `propose`, `proposal`, `select` and
  `discard`. They connect over `http://127.0.0.1:8765/mcp` with a token made
  once in Connections; only its hash is stored. **Connect this page** picks
  the tab the client works on.
- The report and the command panel can be resized. History says why it is
  disabled.

### Instance data (ABox)

- New datasets mint instances in a namespace of their own, not the
  ontology's.
- **Open instance data** with a file that also holds an ontology or shapes
  asks what to open:
  - add only its instance statements to the open project, binding its shapes
    as a rule file;
  - or open it as a new project.

  Before, all of its statements became instance data.

### SHACL

- Importing a file keeps the SHACL the Shapes view cannot edit. Shapes with
  `sh:sparql`, a blank-node shape that several shapes share and the like
  go, whole, to a bound rule file, `<name>.unsupported-shacl.ttl`, so **Validate** still
  runs them. Before, they were listed as not imported and dropped.
- Validation results show IRIs and complex paths with prefixes, for example
  `^bot:interfaceOf` and `(ex:a / ex:b)`, using the prefixes of the project,
  the dataset and the rule files.
- **Download** saves a bound rule file, to bind it again on another machine.
- **Exports keep that SHACL** (#34). The Shapes, Ontology + shapes, Combined
  and bundle exports write the shapes of the project's
  `.unsupported-shacl.ttl` rule files with the editable ones, so import,
  export and import again give the same graph. An export says which rule
  file it left out when the browser lacks its text.
- The Shapes view now edits most of SHACL Core, so far fewer shapes go to
  the rule file:
  - **property paths**: inverse, sequence, alternative and the `*`, `+`,
    `?` modifiers, written in SPARQL path syntax (`^bot:interfaceOf`,
    `ex:a / ex:b`) (#51);
  - `sh:languageIn`, `sh:uniqueLang`, `sh:equals`, `sh:disjoint`,
    `sh:lessThan`, `sh:lessThanOrEquals`, closed shapes with
    `sh:ignoredProperties`, and `sh:order` and `sh:defaultValue`
    (#52);
  - value constraints on node shapes (datatype, class, node kind, pattern,
    lengths, ranges, `in`, `hasValue`) (#53);
  - references to named node shapes with `sh:node` and qualified value
    shapes; deleting a referenced node shape asks first and names the shapes
    that use it (#54);
  - `sh:or`, `sh:and`, `sh:xone` and `sh:not` over nested anonymous shapes,
    rows with a `_:` id shown under their parent (#55,
    [ADR 0003](docs/adr/0003-nested-shacl-shapes.md)).

  Renaming a property renames it inside paths. The model tools read and
  propose the same columns.
- A named node shape used through `sh:node` or a logical combination no
  longer gets the warning that it has no target. `sh:order 1` (an integer)
  imports into the sheets instead of the rule file.

### Local server API

- New:
  - `POST /mcp` (Streamable HTTP, bearer token);
  - `GET`/`PUT /api/models`, `POST /api/models/test`;
  - the page bridge under `/api/bridge/` and `/api/chat/`.
- `/api/import` also returns `counts.rules` and `rules`, the rule file's
  Turtle.
- The export endpoints accept `kept_shacl`, the Turtle texts of the
  project's own rule files, and write them with the built shapes.
- `/api/instance-data` returns `schema` (the parts and their Turtle) for a
  file that holds an ontology or shapes.

### Not supported yet

- **SHACL-SPARQL and SHACL-AF** are not editable; they stay in rule files
  and run from there. So does a blank-node shape that several shapes share.
- **Provenance.** It records exported versions and actions, but not yet each
  changed statement (#33).
- **Large datasets.** "All" draws up to 500 nodes, and hub inspectors are
  slow (#40, #41).
- **Model access.** The panel uses a model API with your key; Codex and Claude
  Code connect over MCP from your own terminal. ChatGPT plan access in the
  page and an embedded Claude Code terminal are not planned.

## v0.3.0

### Instance data (ABox)

- New **ABox** view next to TBox and Shapes. **Open ▸ Open instance data**
  (or a Turtle file dropped on the view) binds a dataset to the project
  without an ontology header, TBox or shapes. Several datasets per project,
  one active; **+** starts an empty one for the TBox.
- Instance literals keep their exact spelling, datatype and language
  (`007`, `"1"^^xsd:boolean`, `20.00`), and blank nodes keep their links,
  through export and reopening.
- Browse neighbourhoods in layers with paging, search instances, jump between
  a class and its instances; each view keeps its selection and viewport.
  Large files (tens of thousands of statements) open and draw in linear time.
- Edit individuals in the inspector: types, values and links as drafts until
  **Apply**, each applied field one undo step. Create, link and delete
  instances on the canvas. Terms the TBox does not define are marked and
  listed in **Problems**, never blocked.
- **Save** keeps projects and datasets in the browser (IndexedDB, record by
  record); every file comes from **Export**.
- Each dataset keeps a change log; **Export ▸ Provenance · PROV-O** writes its
  exported versions and the edits between them.
- **Run reasoning** shows OWL 2 RL inferred types and object property links
  on the canvas, apart from the asserted data.

### SHACL validation

- **Bind SHACL rules** adds a rule file maintained elsewhere, without an
  ontology header, read-only and run as written. A dataset is validated with
  the project's shapes and its bound rule files; the report names each rule
  source, marks instances and pages results.
- **Apply** checks a draft first: a new or worse violation, or an incomplete
  check, blocks it; new warnings need confirming; earlier results are shown
  once.
- **Undo** and **Redo** of instance data are checked the same way. A blocked
  step changes nothing and opens the **Undo history**, where actions (also
  not adjacent ones) are selected, checked together and undone together;
  the action tried is the only one preselected.
- A dataset report depends on the rules only (shapes, rule files, axioms,
  namespaces): annotation edits leave it current. An ontology edit, undo or
  redo that changes the rules, or leaves a term the data uses undefined, says
  so by name.
- **Validate data…** in the Shapes view checks a bound dataset (the active
  one by default, or all of them), or a file.

### OWL

- Equivalent class definitions in Manchester syntax, with Boolean, value,
  enumeration and cardinality expressions, several definitions per class,
  imported from and exported to Turtle.

### Mixed files and exports

- **Open project…** splits an RDF file that mixes ontology, shapes and
  instance data: the project gets what it can hold, a bound dataset gets the
  instance data, and a preview lists the parts, every unassigned statement and
  any possible export loss before anything opens.
- New and imported projects export shapes to their own file
  (**Export ▸ Shapes · SHACL**, `shapes_export` in the project); older projects
  keep them in the ontology file. **Export ▸ Combined · one file** writes the
  ontology, its shapes and the active dataset to one Turtle file.
- Top bar: **Open**, **Save** and **Export** menus; an app icon pack.

### Local server API

- New: `POST /api/instance-data`, `/api/reason`, `/api/validate-rules`,
  `/api/combined`; `/api/ttl?part=ontology|shapes`. `/api/import` returns the
  parts of a mixed file (`counts`, `instances`, `unassigned`, `loss`).
- New dependency owlrl 7.6 for reasoning.

## v0.2.0

### SHACL shapes

- New optional `node_shapes` and `property_shapes` sheets (JSON and Excel):
  node shapes with targets, severity, deactivated and language-tagged
  name/description/message; property shapes on one property path with
  `minCount`/`maxCount`, `datatype`, `class`, `nodeKind`, `pattern`/`flags`,
  `minLength`/`maxLength`, the four range constraints, `in` and `hasValue`.
  Inline property shapes are blank nodes of their node shape; shared ones have
  an id and can be listed by several node shapes.
- The generator writes them as SHACL into the ontology graph, with errors that
  name the sheet and row; the importer maps the same subset back and reports
  the rest (complex paths, nested shapes, rules) as not imported.
- Canvas: a Shapes view next to the canvas, with inspectors, live checks and
  shortcuts from a class to its shapes.
- Validate an instance data file with pySHACL from the command line
  (`--validate-data FILE`, exit status 3 when it does not conform; `--data-only`
  leaves the ontology out of the data graph) and from the Canvas
  (`POST /api/validate-shacl`), optionally with the ontology added to the
  data graph; the report links each result to its shape.
- `sh` is a standard built-in prefix: JSON exports list
  `sh=http://www.w3.org/ns/shacl#` next to the other built-ins.
- New dependency pySHACL 0.40, which needs rdflib 7.6; the skill's script
  header lists it too.

## v0.1.0

First public release.

### Simple Ontology Canvas

- Visual editor for OWL ontologies (TBox): classes, object, data and annotation
  properties, and datatypes, with labels, definitions and other annotations in
  several languages.
- Class restrictions (some/all values, has value, plain and qualified
  cardinalities), including union fillers such as "an author is a Person or an
  Organization".
- Property axioms: domain and range (intersection or union), characteristics,
  inverses, sub-properties, equivalent and disjoint properties, property chains.
- Ontology metadata: ontology and version IRI, title and description with
  language tags, namespace bindings, imports and custom annotations.
- Live checks for invalid references and OWL 2 DL issues, and a note when a
  project puts domain or range on another vocabulary's properties.
- Open JSON projects and RDF ontologies (Turtle, RDF/XML, N-Triples, N3,
  JSON-LD); save JSON; export Turtle.
- Several projects in tabs, with imports between open projects, and a bundle
  export of their Turtle files with an XML catalog for Protégé.

### Generator and agent skill

- Command-line generator: JSON project or Excel workbook to OWL (Turtle or
  another rdflib format), Excel to JSON, and RDF to an editable JSON project.
  It validates the project, names the sheet and row of every error, and writes
  `catalog-v001.xml` for local imports.
- Agent skill `simple-ontology-generator`, which bundles the generator, the
  templates and the format references, and runs without the Canvas.
- Templates: an empty project and a small example ontology, each as JSON and as
  an Excel workbook.
