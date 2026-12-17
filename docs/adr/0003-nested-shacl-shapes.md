# Keep nested SHACL shapes as anonymous rows of the shape sheets

Accepted · 2026-12-17 · Issue #55 (epic #49)

`sh:or`, `sh:and`, `sh:xone` and `sh:not` usually take anonymous shapes:

```turtle
ex:PersonShape a sh:NodeShape ; sh:targetClass ex:Person ;
  sh:property [ sh:path ex:contact ;
    sh:or ( [ sh:datatype xsd:string ; sh:pattern "@" ]
            [ sh:class ex:Address ] ) ] .
```

The shape sheets hold one shape per row and refer to other shapes by id
(`property`, `shape`, `node`, `qualifiedValueShape`). An anonymous shape has no
id, so it cannot be referred to, and import sends every such shape to the rule
file of #50.

## Decision

**An anonymous shape is a row with a blank-node id.** A row of `node_shapes`
or `property_shapes` whose `id` is written `_:label` is built as a blank node,
not an IRI. Everything else about the row stays the same: the same columns,
the same build, import, checks and inspector. A property shape row with a
`_:` id and a `path` is an anonymous property shape. A node shape row with a
`_:` id is an anonymous node shape, with value constraints (#53) and its own
`property` rows.

**The logical columns refer to shapes by id.** Both sheets get `or`, `and` and
`xone` (multi, an RDF list in the given order) and `not` (one id). Their values
are ids of shapes of the project: named shapes or `_:` rows. `node` and
`qualifiedValueShape` (#54) accept `_:` ids too, which closes the gap #54 left.

The example above becomes:

| sheet | id | shape | path | or | datatype | pattern | class |
|---|---|---|---|---|---|---|---|
| node_shapes | `ex:PersonShape` | | | | | | |
| property_shapes | | `ex:PersonShape` | `ex:contact` | `_:contact-or-1; _:contact-or-2` | | | |
| node_shapes | `_:contact-or-1` | | | | `xsd:string` | `@` | |
| node_shapes | `_:contact-or-2` | | | | | | `ex:Address` |

The `_:` label is a project-local name. It is stored in the JSON project and
the workbook, so it stays the same across saves. It never reaches the RDF: the
Turtle export writes `[ … ]` or `_:b0`-style nodes as rdflib chooses.

## Rules

- **A `_:` shape is used exactly once.** One logical, `node`,
  `qualifiedValueShape` or `property` value refers to it; with none it checks
  nothing (warning), with two the RDF would share a node, which SHACL allows
  but the sheets do not (error). This keeps the shapes a tree and makes delete
  and rename local.
- **A `_:` shape has no targets** (error): it runs only where it is used.
- **No cycles** through any reference column, named shapes included (error).
  SHACL leaves the validation of recursive shapes undefined.
- **`minCount`/`maxCount` need a `path`**, as for any node shape (#53).

## Build, import and checks

- **Build** creates every shape node first (an IRI or one blank node per `_:`
  id), then adds its statements, so references in any order work. Lists use
  `Collection` like `sh:in`.
- **Import** walks from the shapes it already maps. A blank node reached once,
  through a logical list, `sh:not`, `sh:node` or `sh:qualifiedValueShape`,
  becomes a row when every statement of it maps; its label is derived from its
  parent: `_:<parent local name>-<column>-<position>` (`_:contact-or-1`), with
  a number added on a clash. Anything that does not map, or a blank node used
  twice, keeps the whole top shape in the rule file, as today.
  Import → build stays isomorphic.
- **Checks** (generator and live) run per row as today, plus the reference
  rules above. Errors name the row by its id, so `_:contact-or-2: class
  ex:Adress is not a class` points at one sub-shape.
- **Validation reports.** pySHACL names the top shape of a logical constraint
  as `sh:sourceShape`, not the member. The existing row mapping handles that
  unchanged; a result on a nested property shape maps to its `_:` row through
  `shape_nodes`.

## Model tools

`rules` lists `_:` rows like any other row, with their `_:` id as the ref.
`propose` creates one with `{op: "create", sheet: "node_shapes", id:
"_:contact-or-3", fields: {...}}` followed by a `set` of the parent's `or`.
Both go into one action, so one undo removes both. The check that a `_:` shape
is used exactly once runs on the proposed state, so a proposal that leaves an
orphan is reported, not applied silently.

## Shapes view

- A shape's inspector gets a **Logic** section: **Any of** (`or`), **All of**
  (`and`), **Exactly one of** (`xone`) and **Not**. Each lists its members as
  cards with a one-line summary (`xsd:string · pattern @`), an **Open**
  link and a remove button.
- **+ Add** offers **a value condition** (an anonymous node shape: datatype,
  class, pattern …), **a property condition** (an anonymous property shape
  with a path and counts) or **an existing shape** (a named one).
- Opening a member shows its usual inspector with a breadcrumb back to its
  parent (`ex:PersonShape › ex:contact › any of › 2`). `_:` rows show only in
  their parent's card: the sidebar and the shared-shape list never list them.
- Deleting a parent deletes its `_:` members (they are used only there).
  Moving a member to another parent is out of scope; remove and add again.

## Alternatives considered

- **A JSON tree inside a cell** (`"or": [{ "datatype": "xsd:string" }, …]`).
  It is closest to Turtle, but a workbook cannot hold it, every column's
  checks and inspector field would need a second, nested code path, and
  `propose` would need paths into a cell.
- **A third sheet for anonymous shapes.** It works like the decision but
  repeats every column of the two shape sheets, and a property condition and
  a value condition would still need to be told apart. The `_:` id does that
  with no new sheet.
- **Keep nested shapes read-only (#34)** and stop at #54. That keeps the
  sheets simple, but `sh:or` between a datatype and a class is common in
  building data, and #34 alone does not make it editable.

## Consequences

- The JSON format gains four columns and the `_:` id convention; old projects
  load unchanged. Older SOG versions reject a `_:` id with an unknown-prefix
  error, so the format note says which version reads them.
- `property` rows and `shape` owners work as today for named shapes. A `_:`
  node shape's property shapes name it in `shape`, like a named node shape.
- Estimate: because `_:` rows reuse every column, check and inspector, the
  new code is the reference handling, the import walk and the Logic section.
  About 3 working days in all: build, import and checks 1 day, Shapes view
  1–1.5 days, model tools, docs and tests 0.5–1 day.

## Decided

- A `_:` shape is used exactly once and cannot be reused; reuse is what a named shape is for (2026-12-17).
- `_:` rows show only in their parent's card, not in the sidebar (2026-12-17).
