# archdesign Pipeline Design

Status: **stages 1-2 implemented** — record-guard extraction with the
entrance gate, and call-site guard analysis; `pipeline.run()` raises
`NotImplementedError` for stages 3-4.
Sample config: `examples/ad-example-ato/archdesign.toml`.
Cache file shapes: [archdesign-cache-example.md](archdesign-cache-example.md).

## Input model

archdesign analyzes a C project **from a hand-curated list of entrance functions**.
The user lists every entrance by name in the TOML; the analysis scope is exactly
that list. Everything the document contains is derived from it.

Terminology — the **family model**: an entrance is a **father**; every function
he calls directly is a **son**; one **call site** is one father→son edge, a
textual call occurrence inside the father's body. archdesign documents one
generation: who each father calls, under what condition, and what each son does.

The family is a graph, not a tree, and the caches are shaped accordingly:
- a son may have many fathers — call sites are the stored unit, one row per edge;
- a son may himself be a father — docgen cross-references him by name join;
- edges may loop (mutual recursion) — depth-1 analysis is inherently cycle-safe.

AI descriptions attach to sons: one description per son, keyed to his identity,
shared by every father that calls him.

## Config shape

```toml
type = "archdesign"
root_dir = "."
output_folder = "out"
format = "docx"          # docx | markdown
ai = "off"

# Analysis scope, hand-curated. Order here = document order.
entrances = [
    "ATO_interface_input_proc",
    "ATO_interface_output_proc",
    "SDMU_input_process",
    # ...
]
```

- Required: `root_dir`, non-empty `entrances`. Everything else defaulted.
- Schema: `_TOP_LEVEL_KEYS = {type, root_dir, output_folder, verbose, entrances,
  format, ai, cache_dir}`; unknown keys are rejected with the `fail()`
  convention. There is no platform knob: the document is the full map, every
  build visible.
- Document sections come from the analysis: one per entrance, in config order.
- Entrance names are unique across the tree (they are `extern`-level), so plain
  strings are the whole interface. Both validation outcomes are `fail()`s —
  loud, specific, immediate abort, per the strict-UX convention:
  - name absent from the function cache → `fail()` ("entrance X not found in
    the tree — did you mean …?") before any analysis stage runs;
  - name defined in two translation units → `fail()` asking to clarify.
  Nothing downstream branches on either: later stages only ever see entrances
  that resolved.

## Pipeline

```
config ─► extract ─► call-site analysis (guards + arms) ─► AI enrich ─► docgen
```

### Stage 1 — Extract

Walk `root_dir`, parse all `.c`/`.h` with `shared/parser` in **record-guard mode**,
cache the results (see Cache shapes). Entrance names are validated against the
function cache immediately after.

### Stage 2 — Call-site guard analysis

Depth 1: for each entrance, read **his own body only**; every call
expression becomes a row with the preprocessor chain enclosing it.

```jsonc
{ "always": true }                              // unconditional
{ "guards": ["PLATFORM_CVC_300C"] }             // #ifdef
{ "guards": ["!PLATFORM_EVC"] }                 // #ifndef
{ "guards": ["defined(A) && !defined(B)"] }     // complex #if
{ "guards": ["!defined(A)", "FEATURE_X"] }      // #elif
{ "guards": ["!defined(A)", "!FEATURE_X"] }     // chain's #else
```

Rules: guard text stays verbatim, outermost first. Chain arms are mutually
exclusive, so `#elif`/`#else` rows also carry the negations of their
chain's earlier arms (`X` → `!X`; expressions → `!(…)`). Nothing evaluates —
a row's guards are exactly its enter condition.

Record-guards mode (`preprocess_c_code` `keep_all`) keeps every chain branch
in the parse, each labeled with its macro; no `defines` key, no platform
state.

Implementation: resolve the entrance name → file in the functions cache,
parse the file **raw** (directives exist only in the source), take **every**
`function_definition` bearing the name — variant bodies get their own guards,
rows in byte order. Walk up from each call node through `preproc_*`
ancestors — the call-site sibling of `_scan_conditional_regions`.
`_IGNORED_CALLS` (`memcpy`, `memset`) applies. The same walk reads the
runtime arms — stage 2.x — under these same rules: text verbatim, never
evaluated; sibling arms take the negations of the arms that must have
missed; every arm appends to the row's `condition.arms` list, beside
`guards`.

Rows and resolution: one row per call occurrence, source order; collapsing
repeats is docgen's job. Sons join against the functions cache as
`(son, file)` — father's own TU first (statics), then a unique match;
unresolvable → `file: null`, external, kept as a row. `fathers.json` is born
complete, leaving stage 3 purely AI. The walk is tree-sitter-only and
AI-free: stage 2 **recomputes every run**, no invalidation machinery.

### Stage 2.x — runtime arms: if · loop · switch

The call-site walk passes through `if`, loop, and `switch` constructs just
as it passes through `preproc_*` nodes: each enclosing runtime construct
contributes one `arms` entry to the row's condition, outermost first.
Text is verbatim, never evaluated; negation is textual wrapping
(`X` → `!X`, `expr` → `!(expr)`, `!(t)` → `t`). The constructs nest freely
in real code — the ATO sample has 142 of its 236 `switch` blocks inside
`if` or loop arms — and the one walk covers every combination.

The row's condition holds two lists, each outermost first — compile-time
guards, runtime arms:

```jsonc
"condition": {
  "guards": ["PLATFORM_CVC_300C"],
  "arms": [
    { "kind": "if",   "text": "precise_mode_active()" },
    { "kind": "loop", "text": "i < RING_SIZE", "repeat": "0+" },
    { "kind": "case", "switch": "msg_type", "arm": ["MSG_ACK", "MSG_NACK"] }
  ]
}
```

`always` means both lists empty. What contributes, per construct × the
field the path passes through (call → root):

| construct | test position | body / then | else / alternative |
|---|---|---|---|
| `if` | nothing — a test never gates itself | `text` | `!(text)` |
| `while` / `for` | `repeat` only | `text`, `repeat: "0+"` | — |
| `do` | `repeat` only | `text`, `repeat: "1+"` | — |
| `switch` | nothing | nothing — the selector rides on the `case` entry | — |
| `case` | — | `arm`: its label(s) | `default` → `!(every label)` |

- **Containment, not reachability**: a row gets the arms of the constructs
  that enclose it, nothing else. No backward scans — early-`return` gates,
  flag variables, and non-returning calls contribute no condition. A row
  may under-state its gates; it never mis-states one.
- **Text form is verbatim**: the expression is stored as written, whitespace
  canonicalized, and negation is the only rewrite — bare names wrap
  (`X` → `!X`), everything else wraps whole (`expr` → `!(expr)`),
  already-negated text peels (`!(t)` → `t`), so `!!` never stacks. No
  operator flips, no simplification, no macro expansion: `else` of
  `mode == RUN` is `"!(mode == RUN)"`; `door_opened == 0` stays
  `door_opened == 0`. Every string is Ctrl-F-able into its source line.
- **`if` statements are the only statement-level branching**: ternary
  `? :` and short-circuit `&&` / `||` never contribute text — calls inside
  them are ordinary sons taking conditions from enclosing constructs.
- A call in a **test position** is a son in its own right: it carries the
  enclosing arms, never its own construct's text — except under loops,
  where the marker applies to the test call itself (`poll()` in
  `while (poll())` runs on every check: `repeat: "1+"`; a `do`'s test is
  `1+` too).
- **Loops** bring cardinality, not conditions. Header text as written:
  `while`/`do` store their condition; `for` stores the whole
  `init; test; update` header — loop-control variables are part of the
  text. Repetition shows in the enter-condition column; row source order
  stands.
- **Switch**: the selector rides on the case entry; the `switch` node alone
  contributes nothing, and `case_statement` sits directly on the ancestor
  path. `arm` lists the labels attached to the reached body — a label-only
  `case` directly above stacks onto the same entry. `default` lists the
  negation of every other label of its switch. **Fallthrough across
  code-bearing cases is not scanned**: such a row under-states, never
  mis-states.
- Guards and arms are independent lists, each outermost first; guards
  render outermost (compile-time before runtime).

Implementation lives in `callsites.py`: the same ancestor walk, a wider
type dispatch. AI-free, recomputed every run.

### Stage 3 — AI enrich

- Sons are deduped by `(name, file)` across all fathers — one AI call per son,
  whoever calls him. Prompt: *"describe in ≤6 words what this function
  accomplishes from its father's perspective"*; the cached `return_type` +
  `inputs` give the signature line the prompt is anchored on.
- Descriptions are cached against the son's `body_md5` (hash of his
  `normalized_body` at describe time), so unchanged sons are never re-described
  (the change-gated reuse pattern of `shared/compare.py`). External sons have
  no body on file: no `sons.json` record, an empty description row at docgen.

### Stage 4 — Docgen

One document; one section per entrance, **in config order**. Rows stay in
**source order** — the call sequence is part of the architecture (init before
proc, input before output); platform grouping reads out of the condition
column. Repeats of the same son under the same condition collapse into one
rendered row here, at docgen — the cache keeps every occurrence.
Per-entrance table:

| Enter condition | Son (called) | What it does |
|---|---|---|
| `always` | `Safety_layer_initialize()` | init safety layer state |
| `PLATFORM_EVC` | `Interface_adapter_evc_atp_msg_input_prepare()` | pack EVC ATP messages |
| `PLATFORM_CVC_300C` | `Other_app_msg_read()` | read platform app messages |

A son who is a listed entrance elsewhere renders as a **cross-reference row**
("→ documented as entrance #4"): one description, one section, joined by name at
render time. Call-graph PNGs per father are optional, via `shared/images.py`.

## Cache shapes

Flat files directly in the shared cache dir, one name format:
`{projkey}_archdesign_{kind}.json`, `projkey` from
`build_cache_name(project_root, doctype)`. The doctype in the filename is the
isolation boundary: record-guard-mode bytes and collapse-mode bytes for one
project never share a file.

Every file carries `"version"`. The one hash in the design is `body_md5` per
son record in `sons.json`: the fingerprint of the body that was described,
compared against the functions cache at enrich time to choose reuse vs
re-describe. Nothing else needs invalidation logic — stage 2's raw walk is
cheap and AI-free, so `fathers.json` is rewritten every run.

| File | Contents | Lifetime |
|---|---|---|
| `…_archdesign_functions.json` | record-guard extraction index: name, file, signature, `normalized_body`. No call lists — stage 2's raw walk re-derives call sites with their guards; `called_by` and function-level `conditional_macros` are read by no depth-1 stage. Entrances validate and sons resolve against it | rewritten every run |
| `…_archdesign_fathers.json` | one record per configured father, config order; depth-1 `call_sites`, one row per occurrence in source order, each `{son, file (null → external), condition {guards[], arms[]}}` (`always` = both lists empty); unresolved entrances never reach it — validation aborted the run; header `version` | rewritten every run |
| `…_archdesign_sons.json` | `"sons"` map keyed `name\|file` → `{body_md5, ai_desc}` | survives entrance-list edits; `body_md5` handles staleness |

Conventions: the cache stores complete, raw call sites and conditions;
filtering, platform emphasis, and formatting happen at docgen time only.
Every `file` field is an absolute path, in all three caches.

**Data flow rule: caches are the cross-run contract, never an intra-run
bus.** Inside one consecutive run, each stage returns its product and the
next stage consumes the live objects — nothing reloads a JSON file that the
same run just wrote (`records` flows from stage 1 to stages 2+ in memory;
`fathers` will flow from stage 2 to stages 3+ the same way). Producers still
write every file they own: the disk copies serve the *next* run (`sons.json`
reuse across entrance-list edits, AI change gating) and human review. A
returned list and its written file are always equal; that identity is what
makes the in-memory handoff safe, and it is test-enforced.
At depth 1, globals and types are parser-internal inputs — extraction reads
them, nothing renders them, so they stay in memory.

## Change detection policy

Composed from shared primitives, per run:

1. `fathers.json` is recomputed every run (raw walk, no AI), so `entrances`
   edits, `#ifdef` guard edits, and `if`/loop/switch edits always land — no
   invalidation machinery;
2. `shared/compare.compare_functions` over the son set — only modified or added
   sons trigger AI re-describes; renames transfer `ai_desc` (archdesign passes
   `("ai_desc",)` as its `desc_fields`).

## Package layout

Vertical slice, imports only `shared/` + stdlib, mirroring moduledesign:

```
archdesign/
  config.py       # v2 schema above
  runner.py       # run(config_path, raw_config): validation, path resolution
                  # (relative to config dir), AI onboarding trigger
  extract.py      # stage 1: shared/parser record-guard scan, functions cache,
                  # then the entrance gate (calls entrances.py; aborts on miss)
  entrances.py    # hard entrance validation: name -> unique file or fail()
  callsites.py    # stage 2 ancestor walk: call sites + enter conditions
  enrich.py       # stage 3 son dedupe, shared/ai.py calls, description cache
  docgen.py       # stage 4 + generators/ (markdown, docx)
```

### Shared layer

Both slices run on `shared/`, flattened because the project is C-only — no
language tier:

```
shared/parser/     functions.py · globals.py · types.py   pure extraction, no AI, no cache writes
shared/models.py   FuncDef, GlobalVar, TypeDef, TypesData, FuncInput, FuncReturn (TypedDicts)
shared/cache.py    atomic load/write for the three JSON kinds
shared/compare.py  diff mechanism + rename correlation; transfers take desc_fields
shared/images.py   Pillow call-graph renderer
```

`moduledesign/pipeline.py` calls `shared/parser` scans and pairs them with
`moduledesign/enrich.py` (its AI-refresh policy, incl. `_FUNC_DESC_FIELDS` /
`_TYPE_DESC_FIELDS` passed to `compare`); archdesign pairs the same scans with
its own `enrich.py`. One language, a flat parser, no tier.

## Scope commitments

- An entrance is whatever the user lists; the tool holds no notion of what an
  entrance "should" be (`main`, ISRs, vector entries all happen to qualify).
- The analyzed C code base is plain named calls: no macro-wrapped calls, no
  function-pointer calls, no self-calls. A call name that resolves to no
  definition is an external son.
- "Interface" and "dead code" are reported observations derived from call
  edges, never config concepts.
- Out of scope: unreached-function reporting, entrance auto-discovery. The
  document is the father→son map.

## Open questions

1. Depth beyond 1: recurse into sons who are not entrances?
2. Fixed chapter labels, or purely entrance-driven sections?
