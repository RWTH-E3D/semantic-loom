# Semantic Loom

**Weave an ontology, its rules and its data into one knowledge graph, on a
canvas, with a model at your side, and in standard OWL and SHACL.**

![Semantic Loom with the example building ontology on the TBox canvas and the class inspector of ex:Room](docs/images/canvas-overview.png)

An ontology, the SHACL rules for it and the data they describe usually live
in separate tools: an ontology editor, a text editor and a triple store.
Semantic Loom puts all three layers in one browser page and keeps them in
step:

- **Draw the ontology (TBox).** Classes, properties, restrictions and
  Manchester definitions on a canvas, not in nested forms.
- **Write the rules (SHACL).** Node and property shapes in editable tables,
  checked against your data in one click.
- **Walk the data (ABox).** Open a Turtle or TriG file of instances and follow their
  links hop by hop. An edit that breaks a rule is stopped before it lands,
  and an OWL 2 RL reasoner shows what follows from what you asserted.
- **Let a model do the typing, and keep the last word.** Describe a change in
  your own words, in the page or from Codex or Claude Code over MCP. Every
  proposal is checked and listed change by change, and nothing changes until
  you apply it.
- **No lock-in.** Everything is standard OWL 2 and SHACL, exported as Turtle
  that Protégé, pySHACL or any triple store reads. It runs from one command on
  your own computer.

An [agent skill](#agent-skill) builds the same projects without the editor.

## Quick start

Install [uv](https://docs.astral.sh/uv/) and run this from the repository
root:

```bash
uv run python scripts/gui-server.py
```

Open <http://127.0.0.1:8765>. The project needs Python 3.12; `uv` installs it
and the dependencies. **Open ▸ Open project…** loads a JSON project or an RDF
ontology; `data/example.json` is a small example to start from.

## Ontology (TBox)

- **Draw the model.** Double-click the canvas to add a class, drag a class's
  handle onto another to relate them, and edit labels, definitions,
  properties, restrictions and annotations in the inspector on the right.
- **Equivalent class definitions** in Manchester syntax, with Boolean, value,
  enumeration and cardinality expressions.
- **Ontology metadata**: click the ontology title for its IRI, version,
  prefixes, imports and language-tagged title and description.
- **Live checks**: the status bar and the Problems panel report invalid
  references and modeling issues before export.
- **Several projects in tabs.** A project that imports another open project
  uses its current terms, including unsaved edits.

## Rules (SHACL)

The **Shapes** view edits node shapes and their property constraints: counts,
datatypes, classes, node kinds, patterns, lengths, ranges, allowed values,
language constraints, property comparisons, property paths (`^ex:p`,
`ex:a / ex:b`, `ex:a | ex:b`, `ex:p*`), closed shapes, references to other
shapes (`sh:node`, qualified value shapes) and logical combinations
(`sh:or`, `sh:and`, `sh:xone`, `sh:not`) with nested shapes.

SHACL that the view cannot edit, such as SHACL-SPARQL, stays in a bound rule
file: it still runs on every validation and is exported with the shapes. Rule
files maintained elsewhere can be bound read-only.

![The Shapes view with ex:RoomShape, its property constraints and the node shape inspector](docs/images/shacl-shapes-view.png)

## Instance data (ABox)

Drop an RDF file in any view to [choose what to import](docs/help.md#drop-an-rdf-file).
**Open as new project** keeps the selected TriG graphs separate. You can
also merge into a chosen graph or import only the instance data.
Try [building-mixed.trig](tests/fixtures/building-mixed.trig).
See [Graph projects](docs/help.md#choosing-graphs-in-a-trig-file).

**Open ▸ Open instance data** binds a Turtle or TriG file of individuals to the
project. The ABox view draws the neighbourhood of an instance, hop by hop;
the inspector edits its types, values and links.

- **Edits are drafts until Apply.** Apply runs the SHACL rules first: a new
  violation blocks the change, a new warning asks for confirmation. Undo and
  redo are checked the same way.
- **Validate** reports every result, linked to its instance and its shape.
- **Run reasoning**, pinned right on the project tab row, shows OWL 2 RL inferred types and links next to the
  asserted data, or only TBox results without a dataset. Each project tab keeps
  its own results, marked outdated after edits.
- Literals keep their exact spelling, datatype and language, and blank nodes
  their structure, through export and reopening.
- **Mixed files**: a Turtle file that holds an ontology, shapes and instance
  data opens as a project, its shapes, a rule file and a dataset.

![The ABox view of a building dataset with the instance RM-101 in the inspector](docs/images/abox-view.png)

![A validation report: RM-202 violates the area and identifier constraints, listed in the report and in the inspector](docs/images/abox-validation.png)

## Model-assisted editing

**Ask** opens a command panel over the canvas. Describe a change in your own
words; the model reads the open projects and proposes operations on the
ontology, the shapes or the instance data. Each proposal is checked for
structure, problems and SHACL results before you can apply it, and one
proposal can change several open project tabs at once. Applied actions are
ordinary undo steps.

The panel uses a model API you configure in **Connections** (an
OpenAI-compatible or Anthropic endpoint, with your own key). Keys stay on
your computer in `~/.config/semantic-loom/`, never in projects.

![The command panel with a ready proposal that fixes RM-202 and adds a window](docs/images/ask-proposal.png)

### Connect Codex or Claude Code

A model client on your computer can use the same tools over MCP.

Once:

1. In **Ask**, open the model button ▸ **Connections** and choose **Make
   token**. Copy the token: it is shown only now. Semantic Loom keeps only its
   hash, in `~/.config/semantic-loom/mcp-client.json` (or
   `$LOOM_CONFIG_DIR`).
2. Keep the token where your client reads it, and add the server:

   ```bash
   echo 'export LOOM_MCP_TOKEN=<token>' >> ~/.bashrc && source ~/.bashrc
   codex mcp add loom --url http://127.0.0.1:8765/mcp --bearer-token-env-var LOOM_MCP_TOKEN
   # or Claude Code:
   claude mcp add --transport http loom http://127.0.0.1:8765/mcp --header "Authorization: Bearer <token>"
   ```

Each time: choose **Connect this page** in Connections. A reload of that tab
stays connected; a new tab or a restarted server needs **Connect this page**
again. **Turn off** disconnects the page and keeps the token; **New token**
replaces it, and the old one stops working at once. See the
[Help guide](docs/help.md#external-model-clients).

## Save and export

**Save** (Ctrl+S) keeps projects and instance data in the browser, so nothing
is lost on reload. Files come from **Export**:

- **Backup · .loom.zip**: the editable project, every dataset and bound rule
  file. Use **Open ▸ Restore backup…** in another browser to open a copy.
  See [portable backups](docs/help.md#portable-project-backups) for limits.
- **Project · JSON**: the editable project.
- **Ontology · TBox** and **Shapes · SHACL**: Turtle files.
- **Combined · one file**: ontology, shapes and the active dataset.
- **Bundle**: the Turtle files of all open projects in a ZIP, with a
  `catalog-v001.xml` that maps their imports to local paths (for Protégé).
- **Provenance · PROV-O**: the exported versions of a dataset and the edits
  between them.

A command-line generator turns JSON projects and Excel workbooks into Turtle;
see the [Help guide](docs/help.md#command-line-generator).

## Agent skill

The [simple-ontology-generator skill](skills/simple-ontology-generator/SKILL.md)
lets an AI agent turn a JSON project or an Excel workbook into OWL and SHACL,
or import an existing RDF ontology as an editable project. It runs on its own,
without the Semantic Loom server, and bundles the generator script, an empty
template and an example (as JSON and as a workbook), and the format
references.

For agents that use `$HOME/.agents/skills`, install it from the repository
root:

```bash
mkdir -p "$HOME/.agents/skills"
cp -R skills/simple-ontology-generator "$HOME/.agents/skills/"
```

Then ask the agent to use the `simple-ontology-generator` skill on a file. See
the [installation guide](docs/help.md#install-the-agent-skill) and the
[Agent Skills specification](https://agentskills.io/specification).

## Not supported yet

- **SHACL-SPARQL and SHACL-AF** are not editable; they run from rule files.
- **Full provenance** records exported versions and actions, not yet each changed
  statement.
- **Large datasets**: "All" draws up to 500 nodes, and hub nodes with
  thousands of links are slow to inspect.

## More information

- [Help and technical guide](docs/help.md): setup, the editor workflow, CLI,
  local API, testing and troubleshooting.
- [Project format](docs/json-format.md): JSON and Excel fields, metadata,
  restrictions, annotations and shapes.
- [Local imports](docs/imports.md): import maps and XML catalogs.
- [Multiple projects](docs/multi-project.md): tabs, drafts, open imports and
  bundle export.
- [Changelog](CHANGELOG.md): release notes.
