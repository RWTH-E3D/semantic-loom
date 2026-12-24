# Help and technical guide

This guide covers the Semantic Loom workflow and the command-line tools. For every
field in a project, see the [JSON and workbook format](json-format.md).

## Requirements and start-up

Use Python 3.12, [uv](https://docs.astral.sh/uv/), and a modern browser. From
the repository root:

```bash
uv run python scripts/gui-server.py
```

Open <http://127.0.0.1:8765>. The local server binds to `127.0.0.1` on port
`8765`; pass `--port` to choose another port. A project with no external
imports needs no import map. To resolve a local import while editing, start the
server with a mapping from the imported ontology IRI to its file:

```bash
uv run python scripts/gui-server.py --import-map core=path/to/core.ttl
```

This example mapping serves the terms of the ontology bound to the `core`
prefix, from a local file. The
server reads mapped files on your machine; a project's JSON stores ontology
IRIs, not local paths. See [Local imports](imports.md) for maps and catalogs.

The HTML page can be opened directly from `gui/index.html` to edit JSON and
work with imports already open in another tab. Turtle export, RDF-file
import, and mapped imports need the local server.

## A first ontology in Semantic Loom

1. Click the ontology title in the header. Enter an absolute **Ontology IRI**
   and a **Default term prefix**. Set a title, description, and language tags
   if you need them. The default term prefix uses the Ontology IRI plus `#`
   unless the IRI already ends in `#`, `/`, or `:`, or an explicit binding
   overrides it.
2. Double-click an empty area to add a class. Select it to edit its ID, labels,
   definitions, superclass, and other fields in the inspector. Use the tools
   near the lower left to add a class or object property and to arrange the
   graph. Drag a class's blue handle onto another class to connect them.
3. Use the left sidebar to find classes, object properties, data properties,
   annotation properties, and datatypes. Select an item to edit it. The
   legend can show or hide edge types; the zoom controls fit the graph to the
   canvas.
   The icon rail at the left edge switches between TBox, ABox and Shapes and
   lists the levels of the view (**C** classes, **OP** object properties, **DP**
   data properties, **AP** annotation properties, **DT** datatypes, **NS** node
   shapes, **SS** shared shapes; **DS** datasets and **I** instances in the
   ABox; a project with [named graphs](#choosing-graphs-in-a-trig-file) has
   no **DS**). An icon shows only that level; it stays open while you select, and
   the selection is highlighted on the canvas. Click the icon again or the
   arrow at the panel's edge to close it; in a window up to 900 px wide the
   list lies over the view, and Escape closes it too. **All** lists every
   level; a search that finds nothing in one level offers the others. The
   inspector opens and closes with its own arrow; **New instance** and the
   ontology name in the status bar also open it. The browser remembers both.
4. Open **Problems** in the status bar to review invalid references and
   modeling warnings. Correct errors before exporting. The status bar counts
   problems of the ontology only; instance data is checked with **Validate**.
5. Click **Save** (the disk icon, Ctrl+S) to keep your changes in this
   browser: the project, its canvas layout and its instance datasets. Save
   never writes a file. Every file comes from **Export**:
   **Export ▸ Project · JSON** writes the editable project (Ctrl+Shift+S or
   Shift-click to choose a new file), **Export ▸ Ontology · TBox** downloads
   the ontology as Turtle and **Export ▸ Shapes · SHACL** its shapes. The
   layout does not affect the OWL axioms.

   The browser keeps every open project until you close its tab, also
   between saves, so a reload or a closed page loses nothing and does not
   ask. Two marks tell the states apart. A filled dot on a project's tab
   and "Unsaved changes" in the status bar: that project changed since its
   last Save. Each project shows its own dot and status. A
   hollow dot and "changed since <file>" or "not exported to a file":
   saved in the browser, but in no file yet. Closing a tab removes its
   project from the browser, so it asks first while the project or a
   dataset is not exported. If the browser refuses to store the project
   (storage full or disabled), the status bar says so and leaving the page
   asks again.

   In Chrome and Edge, **Export ▸ Project · JSON** writes the file you
   choose, and cancelling the dialog changes nothing. Other browsers export
   by downloading, and the page cannot tell whether the browser's dialog was
   cancelled: the status says "download not confirmed" and closing the tab
   asks first. Turtle and instance data exports are downloads and are
   treated the same.

### Choosing graphs in a TriG file

Use **Open ▸ Open project…** for TriG. Choose the graphs to import.
Each can hold any combination of classes, properties, individuals and
shapes. Graphs left unchecked at import stay outside the project. The
default graph always exists and starts empty if unchecked.

- Each graph is a chip in the graph row. Its eye shows or hides it; **All**
  shows every imported graph. TBox, ABox and Shapes use that selection.
  Switch views with the buttons at the top of the icon rail. With
  many graphs the row shows as many as fit; search the rest behind **+N**.
- The chip marked ✎ is the **write target**: new edits go to that graph.
  Click another graph's name to write there; a hidden graph is shown
  with it and the other graphs stay as they are. The ABox inspector shows
  the target under **Statements** (**Writes to**) and beside **Apply**.
- Right-click a chip (long-press on touch, Shift+F10 from the keyboard)
  for **Write new edits here**, **Show only this graph**, **Hide** and
  **Rename…**. The **Graphs** list also has **Show only**.
- While edits are unapplied the write target is locked: apply or discard
  them first. Removing a statement that another graph holds shows where
  it is, with **Switch to** that graph; after switching, remove it again.
  The editor shows a shared statement once. Use **Inspect statements**
  to see its origins and remove just one occurrence.
- **Manage graphs** creates, renames and deletes named graphs. Changes
  from the graph dialogs appear in the review panel for **Apply** or
  **Discard**. The default graph cannot be renamed or deleted.
- **Export ▸ TriG** includes all retained graphs, even hidden or empty
  named graphs. Project JSON keeps their internal IDs. A backup also
  includes external rule files. Turtle export uses the current view.

The editor shows one ontology header. If several are in scope it uses the
first named ontology by IRI. Adding to a project keeps its current header
when still visible. With no named ontology it uses a temporary
header. The original graph statements remain available in TriG export.
To edit an individual ontology, use **Show only this graph** on its chip first.

**Open instance data**, standalone rule binding and file validation still
use a Turtle union of the chosen graphs. Use **Open project** when source
graph membership matters. A traditional project exports components as
separate TriG graphs. To convert a project with several independent ABox
datasets, export TriG and reopen it as a project.

**Open ▸ Open project…** (the folder icon, Ctrl+O) accepts a saved JSON project and supported RDF files (`.ttl`, `.trig`,
`.owl`, `.rdf`, `.xml`, `.nt`, `.n3`, `.jsonld`). An RDF file opens as a new
editable JSON project; the source file is not changed. Review any `not
imported` notes after conversion, because some source triples may not fit the
editable project format.

### Define a class with Manchester syntax

Select a class and enter an expression in **Equivalent class definition**. For
example, in the building ontology give a new class `ex:WindowedRoom` the
definition `ex:Room and (ex:hasWindow some ex:Window)`. The
condition determines exactly who belongs to the class. The **Restrictions**
rows below it give subclass conditions.

![Editing a Manchester definition with an alternative and a qualified minimum cardinality](images/manchester-expression.png)

Separate multiple definitions with a semicolon (`;`). Each definition is
independently sufficient for membership in the class.

The **Problems** panel identifies malformed expressions and missing or
incorrectly typed names. After exporting the ontology to Turtle, open that
file as a project to edit the definition again. See the supported syntax and
the corresponding JSON and Excel field in the [project format guide](json-format.md#equivalentclassexpression-classes).

### Browse instance data

**Open ▸ Open instance data…** reads a Turtle or TriG file of individuals (an ABox) and binds
it to the open project. It needs no ontology header, TBox or SHACL shapes, so a
dataset can also be opened alone in an empty tab. The file is checked on the
local server; a file that does not parse shows the error and leaves the
current data unchanged. Open more files to bind several datasets to the same
project.

A file that also holds an ontology or SHACL shapes (an `owl:Ontology` header,
OWL classes or properties, shapes) does not open at once. A dialog lists its parts
and asks what to open:

- **Add the instance data to** the open project (the default). Only the statements
  about individuals become a dataset, `<name>.instances.ttl`. The file's ontology is
  not merged into the project. With **Bind the file's shapes**, on by default, all
  its shapes are bound as a rule file, `<name>.shapes.ttl`, so **Validate** runs
  them as written.
- **Open as a new project**: the same as **Open project**, with the ontology, the
  shapes and the instance data each in their place (see
  [Open a file that mixes ontology, shapes and instance data](#open-a-file-that-mixes-ontology-shapes-and-instance-data)).
  It needs the one `owl:Ontology` header a project has.

Instances carry a round light-blue **I** mark and classes a square **C** mark, on the
canvas, on the class names in ABox cards and in the legend, so ABox and TBox nodes are told
apart in either view.

### Drop an RDF file

Drop a file in **TBox**, **ABox** or **Shapes**. For TriG, select the source
graphs first. Review the counts and choose how to import the selection.

- **Open as new project** keeps the selected graphs separate with their
  ontology, instances and shapes.
- **Add to current project** combines the selected statements in one
  existing or new graph. Choose **Undo** to reverse the whole addition.
- **Import instance data only** skips the ontology and shapes. It adds a
  dataset to an ordinary project or writes to the chosen graph in a graph
  project. ABox preselects this option when the file contains instances.

The explicit **Open** menu commands keep their own import workflows.

The **ABox** view shows one dataset at a time. The chip above the graph
and the dot in the **Datasets** list name the active dataset; click another
dataset to switch. Each dataset keeps its own focus, selection and view **×** on a dataset's row unbinds it from the project, with its undo steps;
it asks first when the dataset has changes that are not exported or not
confirmed as saved.

- The graph is laid out in layers like the TBox canvas. The focus instance
  sits in the middle row; what it links to is drawn a row above (as a
  superclass sits above its subclasses), what links to it a row below. Object
  links are labelled arrows, and three or more links with the same predicate
  into one card, or out of one card, share a single label such as
  `ex:locatedIn ×7`. Literal
  values sit inside the cards, under the classes the instance has
  (`rdf:type`). IRIs the dataset only refers to are drawn with a dashed border.
- Click a card to select it and see all its statements and incoming links in
  the inspector. Double-click it, or use **Set as focus**, to centre the graph
  on it. **2 hops** also shows the neighbours' neighbours.
- A node with more than eight neighbours folds the rest into **+N more**;
  click it to show the next eight.
- **All** in the depth menu draws the whole dataset without folding, with
  unconnected parts side by side. It is offered up to 500 nodes; larger
  datasets keep the neighbourhood view.
- Search the **Instances** list by name, IRI or type. Long lists page by 100.
- Drag the background to pan, Ctrl + wheel to zoom, **Fit** to show the whole
  neighbourhood again. Drag a card to move it; moved cards keep their place
  until the focus, depth or expansion changes, and **Re-layout** puts them
  back.
- Double-click empty space to create an instance there: fill in its IRI and
  class in the inspector. The new card stays where you made it and the focus
  does not change, until the layout changes or **Re-layout**.
- Hover a card and drag its blue dot onto another card to link them. A menu
  offers the object properties of the TBox whose domain and range fit the two
  instances' classes (marked **TBox**, super-classes included), then the
  predicates this data already uses between instances of those classes
  (**used**), and a field for any other property. Drop the dot on empty space
  to create the linked instance there; its class is taken from the chosen
  property's range. Each link is one undo step.

Instance data is not required to match the project's TBox, so it is checked
rather than refused. The classes (`rdf:type` objects) and predicates the
data uses are compared with the terms the TBox and its open imports define;
terms of RDF, RDFS, OWL, XSD, SKOS, DC terms and SHACL need no definition.
Undefined terms are listed as warnings in **Problems**, counted in the chip
under the graph, marked **not in TBox** in the inspector, and listed with
their uses when no instance is selected. A file that uses none of the
project's terms asks before it is bound. SHACL shapes remain the place for
rules about the data's content.

Cards and the instance list name each instance's classes; the
`owl:NamedIndividual` declaration is left off them (the inspector lists every
`rdf:type`). A class the project's TBox defines is marked **C** on a card and
opens in the TBox when clicked.

When the project defines an instance's class, its name on the card and **View class**
open that class on the canvas. The class inspector counts the class's
instances in each bound dataset and links to them; following a link, or
switching back to **ABox**, restores the graph's selection and view.

### Infer individual types and links

Click **Run reasoning**, pinned at the right of the project tab row in every
view. The dialog names the active project and offers **TBox only**, which needs
no dataset, or the TBox with the active dataset when the project has one. The local server
applies OWL 2 RL rules to the current ontology and, if chosen, the dataset's
applied statements. For example, with `ex:WindowedRoom` defined as above, a room that
has a window appears as a `WindowedRoom` on an orange line in its card and
under **Inferred types** in the inspector. The example also gives
`ex:hasSpace` the property chain `ex:hasStorey o ex:hasSpace`, so a building
gets an inferred `hasSpace` link to each space on its storeys. Inferred links appear
as dashed orange arrows in the neighbourhood and as navigable references under
**Inferred links**. The **Statements** editor and exports keep the asserted data.

![The building canvas shows RM-101 inferred as a WindowedRoom and inferred hasSpace links from HQ to its rooms](images/building-inference.png)

TBox results (inferred subclasses, equivalent classes, subproperties, conflicts
and unsatisfiable classes) are listed in the dialog, not on the ABox graph. Each
project tab keeps its own last run and shows its state; a reply that arrives
after you switch tabs belongs to the project that started it. After you edit
the ontology or the dataset the run read, the results are marked **Outdated**.
They stay in the dialog but leave the graph and inspector until you run again.
Switching to another dataset does not outdate them. Inferred statements show
only on the dataset the run read, and they return when you switch back, if that
dataset is unchanged. To see the last results again, click the scope button on
the tab row to reopen the dialog. Its label is **Reasoning results** once a run
has finished, **Reasoning…** while it runs, **Reasoning failed** after an error
and **Run reasoning** before any run. The run uses the active
ontology and dataset only. It leaves imports unresolved and omits generic
types such as `owl:Thing` from the display. The reasoning request allows up to
10 MB for the ontology project and a separate 20 MB for the Turtle snapshot.

### Edit instance data

The inspector of a selected instance lists its statements as fields. Change a
value, its type (`decimal`, `string`, `date`, …, or **language** with a tag
such as `en` or `de-CH`), a class or a linked IRI; **×** marks a statement for removal; **+ Type**, **+ Value**
and **+ Link** add one. Write IRIs as `prefix:name` with the dataset's or the
project's prefixes, or in full as `<https://…>`.

Changes are drafts until you click **Apply N**: the fields turn amber, the
card on the graph shows the draft values, and the chip under the graph counts
what is not applied yet. A value that does not fit its type, such as
`24 m²` as a decimal, is red with a suggested fix, and while any field is red
nothing of the batch is applied. Amber notes, such as a predicate the data
does not use yet, do not block. **Discard** drops the drafts of the instance.

**+** next to **Instances** creates an instance from an IRI and a class. In a new row of **+ Value**, the predicate list starts
with the data properties whose domain fits the instance's classes, and
choosing one sets the value's type from the property's range (or from the
type the data uses most for it) until you pick a type yourself. **Also declare as owl:NamedIndividual** adds that type too, as OWL
editors such as Protégé write it; RDF and SHACL do not need it. It is ticked
when most named instances of the dataset already declare it.
To add instances to a TBox that has no instance data yet, use
**+** beside **Datasets**, **New instance data** in the empty ABox view,
or **+ New instance** in a class's inspector, which also fills in the class.
This binds an empty dataset named after the project (`building-abox.ttl`)
that uses the project's prefixes; its export declares only the prefixes it uses.
Its instances get their own namespace, apart from the ontology's terms, as
DBpedia keeps `dbo:` and `dbr:` apart: the dataset declares `inst:` as the
ontology IRI followed by `/id/` (for `https://example.org/building`,
`https://example.org/building/id/`; `inst2:` if the project already binds
`inst`). The **New instance** form shows this namespace and lets you change it
until an instance uses it. Data opened from a file keeps its IRIs; when its
instances share the ontology's namespace, **Problems** notes it, without
blocking anything.
**Delete instance** removes every statement about it and every link to it.

Each applied field, created instance and deleted instance is one step of the
project's history. **Undo** and **Redo** (Ctrl+Z, Ctrl+Shift+Z, also in the
ABox view) walk the project's last 20 steps, TBox and ABox edits in the order
they were made, across all of its datasets; the button tooltip names the next
step. Undo and redo of instance data are checked first (see
[Undo checks the change too](#undo-checks-the-change-too)). Older steps stay applied but can no longer be undone. Every project tab
has its own history. Undo keeps unapplied drafts of fields it does not touch.

Datasets are not part of the JSON project. The browser keeps them with their
project (in IndexedDB), edits, unapplied drafts, selection and layout
included, so a reload or a crash brings them back and returns to the ABox
view; the undo history is not kept. Closing the project tab forgets them.
An edit writes only the part of the dataset it changed, so large datasets stay
quick to edit. When the browser refuses a write (storage full, or not
available) a message says so and the status bar shows **Not kept**: export
the data to a file before leaving the page. Export them to keep them anywhere
else. A dataset changed since its last export carries a dot in the
**Datasets** list and on its project tab. Closing the project tab asks
first, also when drafts are not applied yet; undoing back to the file clears the mark. **Export ▸ Instance data · ABox** downloads the active dataset:
its original file unchanged while it is not edited; after an edit, Turtle
written from its statements, where untouched literals keep their exact
spelling, datatype and language and blank nodes keep their links. Comments
and the file's layout are not kept then.

#### Change log and provenance

Every dataset keeps a log of what happened to it since it was opened or
created: each applied action, undo and redo with the statements it changed,
and each export with the SHA-256 of the exported bytes. Unlike the 20-step
undo history, the log is complete, and it is kept in the browser with the
dataset, so a reload keeps it. Closing the dataset or its project tab forgets
it.

**Export ▸ Provenance · PROV-O** downloads `<name>.prov.ttl`, a
[PROV-O](https://www.w3.org/TR/prov-o/) description of the dataset's exported
versions. The dataset file itself never holds provenance; its bytes are the
same with or without this file.

- Each version is a `prov:Entity` named by the SHA-256 of its bytes as an
  [RFC 6920](https://www.rfc-editor.org/rfc/rfc6920) `ni:` URI, so anyone can
  check that a file is the version described. The opened file is the first
  version; a dataset started with **New instance data** has none.
- Each exported version `prov:wasDerivedFrom` the version before it and
  `prov:wasGeneratedBy` a `prov:Activity`: the edits between the two exports,
  with their first and last time and a count of actions, undos and redos.
- The software is the `prov:SoftwareAgent` (Semantic Loom and its
  version). No person is recorded.
- Exporting the same bytes again adds no version. Edits made after the last
  export are not described: export the instance data first, and the export
  message says how many actions are left out.

Which statements each action changed is logged but not written to the
provenance file yet.

### Check instance data with SHACL shapes

SHACL shapes describe what instance data must look like, for example "every
room has exactly one identifier such as RM-101". The ontology says what the
terms mean; the shapes check a data file that uses them.

1. Click **Shapes** at the top of the icon rail. The Shapes view
   replaces the canvas until you click **TBox**; the sidebar lists node shapes and shared property
   shapes first.
2. Click **+ Node shape**, or **+ Node shape** in a class's inspector to start
   with that class as the target. A node shape picks its focus nodes: the
   instances of classes, specific nodes, or the subjects or objects of a
   property. Set **Closed** to **True** to allow only the property paths listed
   by the shape. Add exceptions such as `rdf:type` under **Ignored properties**.
3. In a node shape's card, click **+ Property constraint**. Each constraint
   checks the values of one property, or of a path such as `^bot:interfaceOf`
   (the elements an interface belongs to), `ex:a / ex:b`, `ex:a | ex:b` or
   `ex:p*` (see [paths](json-format.md#shacl-shapes-node_shapes-property_shapes)): how many (min/max count), their
   datatype, class or node kind, a range (greater than, at most, …), a
   pattern and length, allowed values (`sh:in`) or a required value. Under
   **Text, allowed values, required value**, add **Allowed languages** such as
   `en` or `pt-BR` and set **Unique language** to allow at most one value per
   language tag. Under **Compare with other properties**, add properties to
   **Equals**, **Disjoint from**, **Less than**, or **Less than or equal to**.
   The comparison uses the values of both properties on the same focus node.
   **Order** and **Default value** are exported for tools that use them and have
   no effect on validation. Severity and a message in one or more languages are
   optional.
   A node shape's own inspector has the value fields too, except the counts.
   They check the focus node itself, for example that every object of a
   property is an IRI of a class.
   Both inspectors have **Must also conform to**: other node shapes of the
   project that the checked nodes must meet too (`sh:node`). A property
   constraint can also count only the values that meet a node shape: open
   **Count values of a node shape**, pick the shape and set at least or at most
   (`sh:qualifiedValueShape`). Renaming a node shape updates these references;
   deleting one first asks, naming the shapes that refer to it, and then
   removes the references.
   Under **Logic**, a shape lists **Any of** (`sh:or`), **All of** (`sh:and`),
   **Exactly one of** (`sh:xone`) and **Not** (`sh:not`). Each member is a card
   with a one-line summary, an **Open** link and a remove button; **+ Add**
   offers a value condition (datatype, class, pattern …), a property condition
   (a path with counts) or an existing named node shape. A member is an anonymous shape
   that belongs to its parent only: it shows in the parent's card, not in the
   sidebar, and deleting the parent deletes it. To reuse a condition, make it a
   named node shape and pick **An existing named node shape**. For example, a contact
   that is either a string with `@` or an `ex:Address` is one property
   constraint with **Any of** two value conditions.
4. To use the same constraint in several node shapes, select it and click
   **Make shareable…**, which gives it an id. In another node shape, click
   **Reuse a shared shape…**.
5. Click **Validate data…**, choose the data to check and click **Validate**.
   When datasets are bound to the project, **Data to check** lists them and
   the active one is chosen: it is checked with the project's shapes and its
   bound rule files, and its report also marks the instances in the ABox view.
   With several datasets, **All bound datasets** checks each one; the Shapes
   view shows the first that does not conform. Choose **A data file**, or
   bind no dataset, to choose or drop a file (`.ttl`, `.trig`, `.nt`, `.n3`,
   `.jsonld`, `.rdf`, `.owl` or `.xml`) instead; a file is checked with the
   project's own shapes only.
   Keep **Add this ontology to the data** checked (the default) when the data
   uses sub-classes: the ontology's sub-class axioms then let a target class
   reach instances of its sub-classes. Clear it to check the data alone.
6. The report under the shapes says whether the data conforms and lists each
   result with its severity, focus node, path, value and message. Click a
   result to select the shape it came from. The report says when the shapes
   have changed since the run; click **Validate again**.

![The Shapes view with the example's ex:RoomShape and its node shape inspector](images/shacl-shapes-view.png)

*Steps 1–2: the Shapes view and a node shape's inspector.*

![The inspector of the ex:area property constraint: path, counts, datatype and range](images/shacl-property-constraint.png)

*Step 3: a property constraint's inspector.*

![A maxCount of "x" reported as an error in the Problems panel and the status bar](images/shacl-live-check.png)

*Live checks: an invalid value is reported in the status bar and the Problems panel before validation or export.*

![The class inspector of ex:Room with its SHACL shapes section, which lists ex:RoomShape, and the + Node shape button](images/shacl-class-shapes.png)

*A class's inspector lists the shapes that target it; **+ Node shape** starts one for the class.*

![The Validate data with SHACL dialog with a chosen data file and the option to add the ontology](images/shacl-validate-dialog.png)

*Step 5: the validation dialog.*

![A validation report with 3 violations and 1 warning; the selected result shows its property constraint in the inspector](images/shacl-validation-report.png)

*Step 6: the report under the shapes. The selected result's constraint is open in the inspector, with the result counts per constraint in the table.*

The screenshots use `data/example.json` and the sample data file
[`tests/fixtures/shacl-rooms.ttl`](../tests/fixtures/shacl-rooms.ttl).

Validation runs on the local server with pySHACL (the command line can do the
same: see "Validate instance data from the command line"). The data file is sent only
to that server and is not saved in the project. The shapes are saved in the
JSON project and exported by **Export ▸ Shapes · SHACL**, or with the ontology (see
[Separate and combined exports](#separate-and-combined-exports)). For the
columns, the supported SHACL subset and the checks, see
[JSON and workbook format](json-format.md#shacl-shapes-node_shapes-property_shapes).

### Rule files maintained elsewhere

A project can bind SHACL files that another team keeps, with **Open ▸ Bind SHACL
rules…** or **+ Rule file…** under **Rule files** in the Shapes view. A rule file
runs as written: it is never edited, rebuilt or exported here, and it needs no
`owl:Ontology` header. The project JSON records only its name, format and SHA-256
(`bound_rules`); the text is kept with the project in this browser. A project
opened from its JSON file elsewhere lists the rule file as *not in this browser*:
click **Bind file…** to choose it again. **Download** saves a rule file kept in
this browser. A different file than the one recorded is bound with a notice that
results may change. Results show IRIs with the prefixes of the project, the
dataset and the rule files.

In the ABox view, **Validate** checks the dataset shown against the project's
shapes and every bound rule file. Each runs on its own while a spinner shows the
step and the time so far. The report opens under the graph and belongs to that
dataset:

- It names the rule file of each result and the blank node it found (`_:b3`, not
  just "a blank node"). Click a result to open its instance.
- Instances with results carry a count in the list and on their card; the **N ⚠** chip
  above the list (tooltip: "N with results") shows only those. The inspector lists the selected
  instance's results under **Validation**.
- After an edit to the data, the shapes or the rule files, the report says it is
  out of date and the marks are hidden until you validate again.
- If a rule file is not available, or cannot be read or run, the report says
  **Incomplete check** rather than "conforms". Every result is listed.
- Closing the report leaves a **Report** button in the graph toolbar.

#### Apply checks the change

With shapes or bound rule files, **Apply** in the instance editor first checks
the dataset as it would be after the change, against the dataset as it is now
(the state after the last Apply). A spinner shows the check under the editor.

- A **new violation**, or a result that becomes a violation, blocks Apply. The
  panel lists what the change would break; change the draft or discard it.
- A check that is **incomplete** (a rule file not available or not runnable, or
  the server not reachable) also blocks Apply.
- **New warnings or info** are listed and applied only with **Apply anyway**.
- Violations and warnings that were there **before** the change are shown once
  per dataset and then accepted, since this change did not cause them.
- A change that adds nothing is applied at once; the toast says how many
  results it fixed. The checked version becomes the dataset's report.

Editing the draft after a check drops its outcome: Apply checks again. Without
shapes or rule files there is nothing to check and Apply is immediate. Creating,
linking and deleting instances on the canvas are not checked; validate the
dataset to see their effect.

#### Undo checks the change too

**Undo** and **Redo** of an instance-data step are checked the same way before
anything changes. First, each statement the step takes back (or puts back) must
still be as the step left it. Then, with shapes or rule files, the rules run
on the result: a new violation or an incomplete check blocks the step, and new
warnings need confirming. An ontology step is undone at once.

A blocked step changes neither the data nor the history. The **Undo history**
opens instead (also from the clock button next to Redo). It lists the last
steps, newest first, each with its number and time, and says why the step is
blocked: the rule it would break, or the later step that changed its statement.
Only the step you tried is selected. Select other instance-data steps to undo
with it, adjacent or not, then click **Check**: their combined change is
checked like a single step. **Undo N actions** applies only that selection;
the steps in between stay applied. Changing the selection needs a new check.
Ontology steps are project snapshots and are undone in order only.

For example: create Room101, rename a window, then add Room101's required
location. Undoing the location alone would leave a room without one, so it is
blocked. Select the creation as well: both are undone and the rename stays.
Redo is checked the same way, with the **Redo history**.

#### Ontology changes and bound datasets

An ontology edit, and its undo or redo, is never blocked, but Semantic Loom says
what it means for the project's datasets:

- **Rules changed.** A dataset's results depend on the shapes, the bound rule
  files, and the ontology's axioms and namespaces (the ontology is added to
  the data). When one of these changes, a dataset report from before is out of
  date: a toast names what changed, and so does the report, with **Validate
  again**. Labels, definitions and other annotations change no result, so they
  leave the report current. Undoing the change makes the report current again.
- **Terms no longer defined.** When a class or property the data uses is no
  longer defined in the TBox (deleted, renamed or changed in kind), a toast
  names it with its number of uses, and **Problems** lists it. The data keeps
  the term: instance data may use terms the TBox does not define.

**Check ontology** in the Shapes view runs the same rules on the ontology itself:
its classes and properties are the data. Its report stays in the Shapes view,
apart from any dataset's report.

### Open a file that mixes ontology, shapes and instance data

**Open ▸ Open project…** also opens a Turtle or other RDF file that holds an
ontology together with SHACL shapes and instance data, as in
[`tests/fixtures/mixed-building.ttl`](../tests/fixtures/mixed-building.ttl). The
file needs one `owl:Ontology` header; a file without one opens with **Open
instance data** or **Bind SHACL rules**. Each statement goes to one part:

| Part | Holds | Opens as |
|---|---|---|
| Ontology · TBox | The classes, properties, restrictions and annotations the project can hold | A new project tab |
| Shapes · SHACL | The shapes the Shapes view can hold | The project's shapes, editable |
| Shapes · SHACL, not editable | The shapes the Shapes view cannot hold: `sh:sparql`, shapes that share an anonymous shape and the like | A bound rule file, `<name>.unsupported-shacl.ttl` |
| Instance data · ABox | Statements about individuals: their types, values and links, with the blank nodes only they use | A dataset of the project, `<name>.instances.ttl` |
| Unassigned | Everything else, for example `owl:hasKey` or `owl:AllDifferent` | Nothing: not imported |

A subject typed with an RDF, RDFS, OWL or SHACL class (other than
`owl:NamedIndividual`) is schema, so its statements are never instance data.

A shape with anything the Shapes view cannot hold goes to the rule file whole, so
it is never split between the two. A property shape takes the link from its node
shape and that shape's targets along, so the rule file runs on its own; the node
shape's other property shapes stay editable. A node shape moves with all its
property shapes if it uses an unsupported constraint such as `sh:sparql`. A closed
node shape also moves if it needs a property path from a moved constraint.
Named shapes that a moved shape refers to (`sh:node`) are repeated in the
rule file without their targets, so their checks do not run twice. The rule file
keeps the source file's prefixes, and **Validate** shows its results with them
(`^bot:interfaceOf`). It is read-only, but unlike a rule file maintained
elsewhere it is part of the project's shapes: **Shapes · SHACL**, **Ontology ·
TBox + shapes** and **Combined · one file** export it with them, so the export
holds every shape of the source file, and opening the export makes the same
rule file again. Its row under **Rule files** says *exported with the shapes*.
The rule file's text stays in the browser that imported it, not in the project
JSON; in another browser, **Download** it here and **Bind file…** there, or the
export says which rule file it left out. Repeated definitions of named shapes
are written once.

When the file has instance data, SHACL the Shapes view cannot hold, or
unassigned statements, a preview lists the
parts and their statement counts before anything opens. It names every
unassigned statement and every statement the project holds but writes back
differently, and warns of this possible export loss. Clear **Instance data ·
ABox** to open only the project. After the import, the status bar keeps the
unassigned statements as import notes. Instance literals keep their exact
spelling (`007`, `"1"^^xsd:boolean`, `20.00`), datatype and language. An
ontology file without instance data opens at once, as before.

### Portable project backups

To move a project to another machine, choose **Export ▸ Backup · .loom.zip**.
The archive contains the editable project JSON (including layout, ontology
and shapes), the current Turtle of each dataset, the active dataset index,
dataset names and prefixes, and the text of every bound rule file. Imported
ontologies referenced by IRI remain references. Back up those projects separately.

1. Apply or discard pending proposals, finish new instances and apply or
   discard instance edits. Rebind any missing rule files under **Shapes**.
2. Download the backup. Keep it private if it contains sensitive instance data.
3. Choose **Open ▸ Restore backup…** and select that file. Loom checks the
   archive and opens a copy in a new tab. Your existing tabs stay open.
4. Check the dataset list in **ABox** and run **Validate** for a fresh report.

The copy starts with a new editing history. It preserves current statements
including edits since import. The original source files, past versions,
undo and redo stacks, validation reports, client tokens and model settings
are outside the archive. For a record of past edits, also export **Provenance**.
The local server limits the request and expanded archive to 100 MiB each
and permits up to 4,096 entries including the manifest and project.
Checksums detect damaged contents. Restore only backups from trusted sources.

### Separate and combined exports

A new project, and one imported from RDF, exports each part to its own file:

| Export item | File | Holds |
|---|---|---|
| **TriG** | `<name>.trig` | Graph projects keep the imported graphs. Other projects get a named graph per nonempty component. |
| **Ontology · TBox** | `<name>.ttl` | The ontology |
| **Shapes · SHACL** | `<name>.shapes.ttl` | The project's shapes, without an ontology header |
| **Instance data · ABox** | the dataset's name | The active dataset |
| **Combined · one file** | `<name>.combined.ttl` | The ontology, its shapes and the active dataset |

Choose **Combined · one file** for a tool that expects a single mixed file;
opening that file again previews the same three parts. A project made before
separate exports keeps its shapes in the ontology file: the item then reads
**Ontology · TBox + shapes**. **Shapes in a file of their own**, at the end of
the Export menu, switches a project between the two and is saved with it
(`shapes_export` in the [JSON format](json-format.md#shapes_export-where-shapes-are-exported)).

### Work with several ontologies

Use **+** in the tab bar or **Open ▸ Open project…** to create another tab. In one project's **Imports**
field, enter the other project's Ontology IRI. Semantic Loom uses the open
project's current terms for autocomplete and reference checks, including
unsaved changes. **Export ▸ Ontology · TBox** still exports one ontology at a time.

**Export ▸ Bundle** downloads all non-empty open projects as one ZIP. It includes
one Turtle file per project and a `catalog-v001.xml` beside them. The catalog
maps each bundled ontology IRI and version IRI to its Turtle file by relative
path. Extract the entire ZIP and open a Turtle file from the extracted folder
in Protégé. Imports between bundled files then resolve locally. An import of
an ontology outside the bundle is reported as a warning and needs a separate
resolution. Duplicate ontology or version IRIs, or an invalid project, block
the export. For tabs and draft recovery, see [Multiple projects](multi-project.md).

## Command-line generator

The generator takes an input and an output path:

```bash
uv run python scripts/generator.py INPUT OUTPUT [options]
```

| Input | Output | Action |
|---|---|---|
| `.xlsx` or `.json` | RDF file | Generate OWL. Turtle is the default; `--format` selects another rdflib format. |
| `.xlsx` | `.json` | Convert a workbook into a JSON project. |
| `.ttl`, `.owl`, `.rdf`, `.xml`, `.nt`, `.n3`, `.jsonld` | `.json` | Import an RDF ontology into an editable project. |

Examples:

```bash
uv run python scripts/generator.py data/example.xlsx /tmp/example.json
uv run python scripts/generator.py /tmp/example.json /tmp/example.ttl
uv run python scripts/generator.py /tmp/example.ttl /tmp/imported.json
```

`--force` replaces an existing output. `--import-map KEY=PATH` maps an imported
ontology IRI to a local file and can be repeated. `--catalog FILE` reads an
existing XML catalog; `--no-catalog` skips catalog output. Use `--help` for
the full option list. The generator checks serialized RDF before writing it.
Errors name the sheet and row; OWL 2 DL warnings do not stop valid RDF from
being written. RDF import reports unsupported statements as `not imported`
notes. JSON-LD import requires inline contexts. See [Local imports](imports.md)
for catalog behavior and [Project format](json-format.md) for validation rules.

### Validate instance data from the command line

`--validate-data FILE` checks an instance data file (`.ttl`, `.trig`, `.nt`, `.n3`,
`.jsonld`, `.rdf`, `.owl` or `.xml`) against the input project's SHACL shapes,
the same check as **Validate data…** in Semantic Loom. The input must be a JSON
project or a workbook; the output is written first, as without the option:

```bash
uv run python scripts/generator.py data/example.xlsx /tmp/example.ttl --validate-data tests/fixtures/shacl-rooms.ttl
```

```text
Wrote /tmp/example.ttl (146 triples)
Validated tests/fixtures/shacl-rooms.ttl (7 triples, ontology added): does not conform — 3 violations, 1 warning, 0 info
  violation: ex:room-12 ex:identifier: Give exactly one identifier such as RM-101. (MinCount; property_shapes row 2)
  violation: ex:room-14 ex:area = "-3.0"^^xsd:decimal: The area is one positive decimal number. (MinExclusive; property_shapes row 3)
  ...
```

Each result names its focus node, path, value, message, constraint and the
shape's row (the Excel row number for a workbook, the 1-based list position for
JSON). The exit status is `0` when the data conforms, `3` when it does not (any
result, also a warning, breaks conformance), and `1` for an error, in which case
nothing is written. The data file is parsed before the output is written.
By default the ontology is added to the data graph, so a target class also
reaches instances of its sub-classes; `--data-only` checks the file alone.
Up to 200 results are listed.

JSON is the primary project format: Semantic Loom saves it, and new features are
added there first. An Excel workbook is an alternative for people who prefer to
fill in a spreadsheet; it maps one-to-one onto the JSON format, and converting it
to JSON loses nothing. `data/` holds the starting points, each as JSON and as a
workbook:

- [`template.json`](../data/template.json) / [`template.xlsx`](../data/template.xlsx):
  empty; the workbook has every sheet and column, the JSON every metadata key
  and an empty list per sheet.
- [`example.json`](../data/example.json) / [`example.xlsx`](../data/example.xlsx):
  a small building ontology that uses every sheet and column.

The workbooks are generated from the JSON files (the empty workbook takes its
columns from the example); after editing one, run
`uv run python scripts/build-template.py`.

### Inspect a Turtle file

`scripts/tbox-parser.py` loads an RDF file with rdflib and prints it, which helps
when checking what a generated ontology contains:

```bash
uv run python scripts/tbox-parser.py /tmp/example.ttl --quiet           # re-serialized Turtle
uv run python scripts/tbox-parser.py /tmp/example.ttl --triples         # one triple per line
uv run python scripts/tbox-parser.py /tmp/example.ttl --json-out        # triples as JSON next to the file
```

`--in-format` and `--out-format` select other rdflib formats; `--help` lists
every option.

## Install the agent skill

The [bundled skill](../skills/simple-ontology-generator/SKILL.md) contains the
generator, the empty and example templates, and format references. Copy the whole directory,
including its `SKILL.md`, `scripts`, `assets`, and `references`. If your agent
scans `$HOME/.agents/skills`, run this from the repository root:

```bash
mkdir -p "$HOME/.agents/skills"
cp -R skills/simple-ontology-generator "$HOME/.agents/skills/"
```

The skill directory must contain `SKILL.md` directly, along with its support
files. Ask your agent to use `simple-ontology-generator` explicitly if it does
not select the skill automatically. Skill discovery locations and reload
behavior vary by agent; use the destination in that agent's documentation if
it differs from the example. See the
[Agent Skills specification](https://agentskills.io/specification) for the
portable skill format.

After updating the generator, template, or shared format documentation in
this repository, rebuild and check the skill copy before committing:

```bash
uv run python scripts/build-skill.py
uv run python scripts/build-skill.py --check
```

## Local server API

Every `POST /api/*` request requires the `X-Semantic-Loom: 1` header. The
server is intended for local use.

| Endpoint | Request | Result |
|---|---|---|
| `POST /api/ttl?part=all` | JSON project | Turtle and warnings in `X-Ontology-Warnings`; `part=ontology` leaves the shapes out, `part=shapes` writes only them |
| `POST /api/combined` | JSON project, then a dataset's Turtle bytes; `X-Ontology-Project-Bytes` gives the project's length | One Turtle file with the ontology, its shapes and the dataset |
| `POST /api/validate` | JSON project | Validation result and warnings |
| `POST /api/import?format=ttl` | RDF text | Editable JSON `project`, `warnings`, statement `counts` per part (`ontology`, `shapes`, `rules`, `instances`, `unassigned`, `loss`), the `instances` as Turtle, the `rules` file of SHACL the shape sheets cannot hold as Turtle, and the first 500 `unassigned` and `loss` statements |
| `POST /api/imports` | JSON project | Status and terms of mapped imports |
| `POST /api/backup` | Project, dataset snapshots, selection and bound rule texts as JSON | Portable `.loom.zip` archive |
| `POST /api/restore` | Portable backup ZIP | Checked project, rules and datasets with their instance indexes |
| `POST /api/bundle` | A `projects` list of named JSON projects | ZIP of Turtle files and a relative-path catalog |
| `POST /api/export-trig` | JSON with `project` and `datasets` (each with `name` and `turtle`) | A TriG document with one named graph per nonempty component. |
| `POST /api/trig` | TriG bytes | Graph names and statement counts. Post the same bytes with `?select=0,2` for the union of graphs at those zero-based positions as Turtle. |
| `POST /api/instance-data` | Turtle text or `application/trig` | `triples`, `subjects` (each with its `statements` as predicate and value pairs; literals in N3 form, blank nodes as `_:bN`) and the file's declared `prefixes`; for a file that also holds an ontology or shapes, `schema` with `header`, part `counts` and the `instances` and `shapes` as Turtle |
| `POST /api/validate-shacl` | `{"project": …, "data": "<RDF text>", "format": "ttl", "includeOntology": true}` | `conforms`, `counts` by severity, and `results` (severity, focus node, path, value, message, constraint, and the shape's sheet and row) |

The request and bundle limits are defined in
[`scripts/gui-server.py`](../scripts/gui-server.py). For import resolution and
catalog details, see [Local imports](imports.md).

## Model command panel

**Ask**, the button left of the canvas's zoom bar (bottom right of the
Shapes view), opens the command panel over the canvas. A dot on it shows
whether a model is ready, and a number how many actions a waiting proposal
has. Set up a model with the model button in the panel's header (⚙, it
names the model and opens **Connections**) and enter a command; or connect a model client on this computer (see below). The model
reads the open projects, their datasets and rules at once. It changes
nothing itself: it sends a *proposal*, a list of operations, which appears in
the panel with each change, old → new, and the result of its check:

- an operation that cannot run (an unknown name, a value that is no longer
  what the client read) blocks the proposal;
- new errors in **Problems**, and new or worse violations that its data
  changes cause, block it, as with **Apply**;
- results that its rule changes cause on bound data are listed for you to
  accept.

**Apply N actions** applies it: each action becomes one step of the history,
so **Undo** takes it back like a manual edit. **Discard** drops it. When a
project or its data change while a proposal waits, it is rebuilt from the
current state and checked again before you can apply it, marked **Rebuilt**.

One proposal can change several open projects, for example a class in an
imported project and its subclass in the project that imports it. The panel
groups the changes by project. Each project is checked against the others'
proposed state, so a reference to a term the same proposal adds or changes in
another project resolves. If any part cannot run or is blocked, nothing is
applied; if applying one project fails, the projects already changed are taken
back. You can apply it from any tab, and each project gets its own history
steps. The changed projects are kept in the browser together: if the page
stops while it keeps them, the next start finishes the job. A waiting proposal
also survives a reload of the page: it is planned and checked again from the
restored projects, and you confirm it again.
The tools are listed in [`gui/tools.json`](../gui/tools.json). Besides
reading items, a model can list instances by class (subclasses included) and
by the properties they have or lack (**search**), and get an instance's
neighbourhood up to two steps away in one call (**neighbors**).

From a project without data, ask the model to create a dataset and add
instances in one proposal. For example, “Create people.ttl with two FOAF
people who know each other.” The model can use `create_dataset` and refer
to the new dataset by name in subsequent operations. The preview checks
the proposed data against the proposed shapes. **Apply** adds the dataset
to ABox. Undo the edits before undoing dataset creation.

A client can also supply [inline Turtle](specs/mcp-rdf-sources.md) through
`import_dataset`. For inline TriG, set `format` to `trig`. This combines all
graphs before proposal review. One call accepts one ABox document up to 64 KiB, with
at most 500 operations after expansion. Use named nodes and absolute IRIs
or an explicit absolute base. For larger files, use **Open ▸ Open instance data**.

For a graph project, use `list_graphs` to discover graph IDs, then
`read_graph` with `graphs` and an optional subject `id`. Each statement
lists its origins. `select_graphs` changes the visible scope and optional
`write` ID. Pass `graphs` to individual reads to leave the view unchanged.
Validation accepts separate `data_graphs` and `shape_graphs` arrays.

Specify the target `graph` on each write to a multi-graph project.
`create_graph`, `rename_graph` and `delete_graph` submit proposals.
A single `propose` call can group them with row edits and statement changes.
For example, after checking that the source contains the triple and the
destination does not, use this operation in the proposal's `ops` list.

```json
{"op":"move","graph":"g2","to":"g3","s":"ex:room-101","p":"ex:status","o":{"value":"active"}}
```

With `export_project`, supply `graphs` and `format` set to `trig` to keep
graph boundaries or `turtle` for their union.

Ask the client to run `validate` to check a dataset without editing it
or replacing the report in the browser. Results are paged. Each page runs
a fresh check, so compare revisions and check `outOfDate` before combining pages.

Use `run_reasoning` with a project ID and mode `tbox` or `tbox_abox` to
start OWL 2 RL reasoning. The run shares the browser’s project reasoning status
and leaves asserted triples untouched. Use `validate` separately for SHACL.
Multi-graph projects require explicit `graphs`. Use `session.tabs[].visible` for the
browser’s current scope. A different subset uses a temporary projection and
leaves the graph selection as it was. Single-graph projects default to `g0`.
For `tbox_abox`, supply a dataset ID in ordinary projects and when using a
graph project’s visible scope. Omit `dataset` for temporary subsets and
`tbox` runs.

The start call returns `run_id`, `state` and `scope`. Poll
`reasoning_status` with the project ID and the returned `run_id` to detect
if another run replaced it. Status includes `scope`, `state`, `message`,
`total` and `findings`. States are `none`, `pending`, `done`, `conflict`,
`outdated` and `error`. Findings are returned 100 at a time, starting at page 0.

For an explicit save request, `save_project` keeps the active project and
datasets in this browser. To request a file, use `export_project` with
`format` set to `json`, `ontology`, `shapes`, `abox`, `combined`, `trig`, `bundle` or
`backup`. The ABox export uses the active dataset. A bundle covers all
non-empty ontology tabs and requires at least two. A backup covers one
project and all its datasets. These tools accept no file path. A
`download_requested` result means the browser received the download request.
Check the browser's downloads for completion.

The panel shows one command at a time. While a proposal waits, what you
type revises it in the same conversation; a new command starts a fresh one
from the current workspace, and the local server keeps the conversation in
memory only. A follow-up request adds its changes to a proposal you have not
applied yet, and **Apply** applies them together, one undo step per action. When
a check blocks the proposal, the model's correction replaces only the changes of
the current request. Ask the model to drop or redo the pending changes to
replace them all. A change the new proposal no longer has is struck through and
marked **dropped**, an added one **new**, and a value changed again is marked **revised** and
shows the change from the current value (20 → 26 after 20 → 24). Click a
change, or focus it and press Enter, to select its item; the graph pans to it
without changing the zoom. **Discard and start new** clears the panel; edits
already applied stay in the history.

The panel grows with the conversation up to 260 px, the same in TBox, ABox
and Shapes, then scrolls, showing the latest turn; drag its top edge (or focus
it and use the arrow keys) to make it taller, and double-click the edge for the
standard height again. It stays above the canvas bars and any open validation
report; when almost no room is left it keeps only its head and the input.
**—** (or Escape inside the panel) minimizes it to the Ask button, which reads
**Close** while the panel is open; opening it again brings back the command,
the draft and the proposal. In the Shapes view, the Ask button has a strip of
its own below the shapes, so it covers none of them.

A validation report docked at the bottom of the ABox canvas or the Shapes view
can be resized the same way: drag its top edge (at least 112 px), or
double-click it for the default height. The height is kept in this browser.

### Model settings

The command panel uses the model settings saved by the local server in
`~/.config/semantic-loom/models.json`
(`%APPDATA%\semantic-loom\models.json` on Windows). Set `LOOM_CONFIG_DIR` to
use another directory outside the repository. Settings from before the rename,
in `~/.config/sog/` or `$SOG_CONFIG_DIR`, are still read: the first start
copies the old directory to the new one. Supply your API key through an
`api_key_env` name and the server's environment, or as an `api_key` in the
settings file. Keep keys out of project files. The model endpoint receives
your instructions and the tool results, which can include project and
dataset content. The provider bills requests to your API account.

- `GET /api/models` lists the entries and the active entry ID. It shows
  `has_key` and an optional four-character `key_hint`.
- `PUT /api/models` adds or updates an `entry` by `id`, or removes one by ID
  with `{"delete": "entry-id"}`. Include `"active": "entry-id"` to select an
  entry or `"active": null` to clear the selection. A new entry needs an
  `id`, `label`, `protocol`, `base_url`, and `model`. Omit the credential
  fields in an update to keep the current credential. Set one to `null` to clear it.
- `POST /api/models/test` makes one tool-calling request without project data.
  Send `{}` to test the active entry or `{"id": "entry-id"}` to test a specific
  entry. Errors include a stable `code` and a user-facing `error` message.

Use `openai-chat` with an OpenAI-compatible API base URL such as
`https://api.openai.com/v1`. Use `anthropic-messages` with
`https://api.anthropic.com`. Choose a model that supports function calling. An `openai-chat` entry may set
`reasoning_effort` (**Reasoning effort** in Connections): some gateways refuse
tools together with a model's default reasoning and accept them with `none`,
while other models refuse `none`; leave it at the provider default unless the
error names `reasoning_effort`.
Model API writes require `X-Semantic-Loom: 1`. If a request includes an
`Origin` header, it must match the local server origin.

### External model clients

A client's `propose` after the pending proposal is ready adds its operations
to it. While the proposal is being checked or is blocked, a `propose` replaces
only the operations added since it was last ready. `replace: true` withdraws all
pending changes. `session` and `proposal` show the combined actions.

In **Connections**, choose **Make token**, then copy the token before closing
the dialog. Semantic Loom shows it only when it is made and saves only its hash in
`mcp-client.json` in the settings directory (`$LOOM_CONFIG_DIR` or
`~/.config/semantic-loom/` on Linux). Use the loopback MCP URL that Connections shows,
with your server's port in place of `8765` if it differs.

For Codex CLI, set and export `LOOM_MCP_TOKEN` to the copied token in the
environment that starts Codex. Run this command once to add the server.

```bash
codex mcp add loom --url http://127.0.0.1:8765/mcp --bearer-token-env-var LOOM_MCP_TOKEN
```

For Claude Code, replace `<token>` with the copied token in this command.

```bash
claude mcp add --transport http loom http://127.0.0.1:8765/mcp --header "Authorization: Bearer <token>"
```

Choose **Connect this page** to let the client read open projects and propose
changes in that browser tab. The route survives a reload. Connecting another
tab moves the route there, and the previous tab shows that it lost the
connection. **Turn off** pauses access until you connect a tab again with the
same token. After restarting the server, choose **Connect this page**
again. **New token** immediately revokes the old token and shows the
replacement for updating your client. Deleting `mcp-client.json` revokes the
token and clears the route. Changes still need your approval in the page.

A client registered before the rename as `sog` keeps working with its token;
to use the new name, remove it (`codex mcp remove sog`,
`claude mcp remove sog`) and add it again as above.

## Not supported yet

What this release does not do, and what is planned:

| Area | Not supported yet | Today | Planned |
|---|---|---|---|
| SHACL editing | SHACL-SPARQL, SHACL-AF rules | Rule files only | Not planned in the Shapes view |
| Open instance data | Merging a file's ontology into the open project | Add its instances (and its shapes as a rule file), or open it as a new project | Not planned |
| Provenance | Each changed statement in the PROV-O export | Exported versions and actions | #33 |
| Large datasets | **All** above 500 nodes; fast inspectors for hub nodes | Neighbourhood views and paging | #40, #41 |
| Models | ChatGPT or Claude subscription inside the page; an external client applying its own proposal | A model API with your key; Codex or Claude Code over MCP from your terminal, applied in the page | #48 for not opening the panel |

The epic for SHACL coverage is #49.

## Tests and troubleshooting

Run the Python suite with `uv run pytest`. Browser tests also need Node.js,
Playwright, and Chromium:

```bash
cd tests/e2e
npm ci
npx playwright install chromium
```

The browser tests skip when those tools are absent locally. CI runs them in a
Playwright image. If an **Export** item says it needs a server,
open Semantic Loom at `http://127.0.0.1:8765` after starting
`scripts/gui-server.py`, rather than opening `gui/index.html` as a file. If an
import says it is unmapped, start the server with `--import-map` or `--catalog`
for that ontology IRI. If **Validate data…** reports that pySHACL is not
installed, run `uv sync` and restart the server. If an imported TTL works in Semantic Loom but not in
Protégé, check that the `owl:imports` IRI exactly matches the catalog entry,
and keep the catalog next to the extracted Turtle files.
