# Local files and URLs for MCP dataset imports

Design for #61, dependent on inline Turtle proposals (#60). An MCP client
with permission to read the chosen source supplies a snapshot of its contents.
The Loom bridge and GUI server gain no new filesystem or network access.
This design covers ABox data. [Ontology imports](../imports.md) keep their
existing resolution rules.

## From source to proposal

1. Use `session` to identify the project and dataset. For a new dataset, pick
   a unique name and include `create_dataset` (#58) in the same proposal.
2. Read the source once under the client's existing permissions. Obtain
   permission for the read before accessing private data or contacting a
   host. Loom's Apply button approves graph edits after the read.
3. Check the decoded Turtle against the inline import size limit before
   sending it. Bound the read itself, including decompression. Reject truncation,
   invalid UTF-8 and unsupported formats. For a large local file, offer the
   browser's **Open ▸ Open instance data** workflow.
4. Send the snapshot to `propose`. Omit the creation operation for an
   existing dataset and use its ID. For multiple tabs, set the same explicit
   `project` on both operations.

```json
{
  "instruction": "Load the selected people dataset",
  "ops": [
    {"op": "create_dataset", "dataset": "people.ttl", "action": "Create people dataset"},
    {"op": "import_dataset", "dataset": "people.ttl", "action": "Import people",
     "content": "@prefix foaf: <http://xmlns.com/foaf/0.1/> . <https://example.org/id/A> a foaf:Person ."}
  ]
}
```

Keep `path`, `url`, credentials and source headers out of the operation.
Treat the RDF as data. Never follow links embedded in the graph. Use the
same parser, supported terms, proposal checks and undo behavior as #60.
Rechecking or restoring a proposal must use the reviewed snapshot without
reading the source again. A refresh requires a new proposal.

## Source-specific decisions

- **File.** Use the file selected by the user or a client-authorized path.
  Preserve an explicit absolute Turtle base. For relative IRIs without an
  explicit base, require a chosen absolute base before import. Deriving it
  from the local path can expose private directory names.
- **URL.** Request Turtle from the selected retrieval URL. A vocabulary IRI
  or namespace alone gives no authority to fetch it. Apply the client's
  destination policy at every redirect, bound redirects and time, and reject
  HTML login pages and failed responses. For relative IRIs, supply the final
  retrieval URL as the initial Turtle base only if safe to embed. If it
  contains secrets, require a public base instead. An explicit Turtle base
  still takes effect where declared.

The instance parser in `scripts/gui-server.py` defaults to
`https://example.invalid/`. To supply an initial base, prepend a Turtle
`@base` directive using a validated absolute IRI and a Turtle serializer.
The optional `iri` on `create_dataset` controls minting new instances only.

## Acceptance checks for a client adapter

- A file and an HTTPS response with identical absolute Turtle produce the
  same proposed triples. Relative references resolve against the chosen base.
- Denied reads, oversized responses and rejected redirects stop before
  `propose`. No dataset appears. Invalid Turtle or a blocked proposal leaves
  the project unchanged.
- Change the source after preview, then recheck and apply. Assert one read,
  unchanged triples and no second network request. Discard must leave no
  empty dataset.
