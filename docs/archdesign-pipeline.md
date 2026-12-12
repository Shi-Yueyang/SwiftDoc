# archdesign Pipeline Design

Status: **stages 1-4 implemented for markdown and docx, behind a freshness
gate** — record-guard extraction with the description graft and the
entrance gate, call-site analysis with guards and runtime arms, AI
enrichment of son and father records plus every father's input entries,
and docgen writing one document per module in the configured format;
unchanged code and entrances make stages 1-2 hand their caches to stage 3
instead of running.
Sample config: `examples/ad-example-ato/archdesign.toml`.
Cache file shapes: [archdesign-cache-example.md](archdesign-cache-example.md).

## Input model

archdesign analyzes a C project **from a hand-curated list of entrance
functions, grouped into named modules**. The user lists every entrance by
name under its module in the TOML; the analysis scope is exactly that list,
flattened. Everything the document contains is derived from it.

Terminology — the **family model**: an entrance is a **father**; every function
he calls directly is a **son**; one **call site** is one father→son edge, a
textual call occurrence inside the father's body. archdesign documents one
generation: who each father calls, under what condition, and what each son does.

The family is a graph, not a tree, and the caches are shaped accordingly:
- a son may have many fathers — call sites are the stored unit, one row per edge;
- a son may himself be a father — docgen cross-references him by name join;
- edges may loop (mutual recursion) — depth-1 analysis is inherently cycle-safe.

AI descriptions are fields on function records in the functions cache: one
`ai_desc` per `(name, file, guards)` body variant — for a son, what it
does from the caller's perspective, shared by every father that calls him;
for a configured father, what the entrance does as a whole — plus, on a
configured father's record only, one `ai_desc` per **input entry**. A call
whose condition matches one variant's definition `guards` reads that
variant's description; the entrance's input table reads its inputs'.

## Config shape

```toml
type = "archdesign"
root_dir = "."
output_folder = "out"
format = "docx"          # docx | markdown
ai = "off"

# Analysis scope, hand-curated, grouped into document modules.
# Module order = document order; entrances order = section order within a
# module. Group everything under one module for a flat document.
[[modules]]
name = "ATO接口处理"
entrances = [
    "ATO_interface_input_proc",
    "ATO_interface_output_proc",
]

[[modules]]
name = "ATO主任务"
entrances = [
    "nvram_data_process",
    # ...
]
```

- Required: `root_dir`, one or more `[[modules]]` tables. Everything else
  defaulted. The v2 top-level `entrances` key has its own guided `fail()`
  ("replaced by [[modules]]").
- Schema: `_TOP_LEVEL_KEYS = {type, root_dir, output_folder, verbose,
  modules, format, ai, cache_dir}`; each module holds exactly
  `{name, entrances}` — unknown keys anywhere are rejected with the
  `fail()` convention. Module names unique; entrance names unique across
  all modules; both lists non-empty, strings stripped. There is no
  platform knob: the document is the full map, every build visible.
- **Modules are presentation, not analysis**: stages 1–3 see only the
  flattened entrance list (module order, then in-module order) — that is
  also what `fathers.json`'s gate header records. Renaming or regrouping
  modules without changing the flat order is a gate hit; docgen reads
  `config["modules"]` for the grouping and titles.
- Document sections come from the analysis: one per entrance, in config
  order, grouped under their module's heading.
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

### Freshness gate

Stages 1-2 run only when their inputs changed. `pipeline.code_stamp`
digests the project: SHA-256 over the sorted `(path, bytes)` of every
walked `.c`/`.h` under `root_dir` — exactly the set the two stages
consume — salted with the tool `VERSION`. Any content add, delete,
rename, or edit flips the digest; a touch does not; a version bump
invalidates every cache by construction.

The digest rides the cache headers: `code_stamp` in `functions.json`,
`code_stamp` + the `entrances` list in `fathers.json`. A run whose stamp
matches both headers **and** whose entrances equal the recorded list
skips stages 1-2 wholesale: it loads the two caches and hands the live
objects to stage 3 — the caches are the cross-run contract, exactly what
they are for. Absent caches are a first run (plain re-extraction);
corrupt ones abort the run rather than silently voiding paid
descriptions. The skip path still runs `validate_entrances` — a typo is
fatal whether or not extraction did. There is no force key: deleting the
cache directory is the reset.

A stamp miss is never an AI cost cliff: stage 1's graft rewrites the
cache on body-text equality, so an edit re-pays enrichment only for the
bodies that actually changed.

### Stage 1 — Extract

Walk `root_dir`, parse all `.c`/`.h` with `shared/parser` in **record-guard mode**,
cache the results (see Cache shapes). Entrance names are validated against the
function cache immediately after.

Record-guard mode parses the union of macro branches, so one `#ifdef`-variant
function in one file yields **one record per variant body**: the identity key
is `(name, file, guards)`, where `guards` names the preprocessor chain
enclosing the **definition** (`[]` = unconditional) — the build(s) in which
that body is the live one. Each record is paired to its raw definition by
body-text equality (`archdesign/guards.py`), not by position, and only
records identical down to `guards` collapse (first kept). All
duplicate-definition notices — kept variants, collapsed identicals, and
cross-file duplicate sons — log at debug level: they are expected shapes.
Two variant bodies of one entrance in one file resolve to that one file —
they are not entrance ambiguity.

That same pairing also captures each definition's **`declaration`**: the raw
source from the node's first byte up to the body's opening `{`, whitespace
trimmed and line endings normalized — storage class, return type, pointer
stars, and the parameter list exactly as written. It is structure, not AI:
regenerated on every extraction, no graft. The document shows the real
declaration instead of reconstructing one from `return_type` + `inputs`; an
unpairable record (the warning path below) simply carries none.

The rewrite is read-modify-write: extraction grafts every old description
onto its successor in the fresh list — identity `(name, file, guards)`
first, then equal `normalized_body` within one `(name, file)` for drifted
guard text and renames. The record `ai_desc` rides that match. Each
**input** `ai_desc` additionally requires the input's identity tuple
`(name, kind, type, direction)` to be unchanged, and is matched
by that tuple, never by position — the parser emits globals from a set
union, so their order can differ between runs. Every previous record with
a body is indexed, not only described ones: the record summary and its
input descriptions are independent fields, so a record whose summary call
failed may still hold input text worth carrying. First scan-order old
record wins a body tie; an empty body never matches. The graft is
archdesign-local (`extract.py`), not `shared/compare.py`: variant
identity, file scope, and graft-on-every-match are archdesign semantics.
A missing previous file is a first run; a corrupt one is `fail()` —
silently reading nothing would void every paid description on disk. This
rule maintains the cache's invariant: **every `ai_desc` present ⇔ it
describes its object's current state — the record's `normalized_body`, or
the input's identity tuple within an unchanged body**. A re-extract never
discards the description of an unchanged body; a changed body's stale
text vanishes with it — absence is both the staleness signal and the
retry queue.

### Stage 2 — Call-site guard analysis

Depth 1: for each entrance, read **his own body only**; every call
expression becomes a row with the preprocessor chain enclosing it.

```jsonc
{ "guards": [], "arms": [] }                            // nothing gates it
{ "guards": ["PLATFORM_CVC_300C"], "arms": [] }         // #ifdef
{ "guards": ["!PLATFORM_EVC"], "arms": [] }             // #ifndef
{ "guards": ["defined(A) && !defined(B)"], "arms": [] } // complex #if
{ "guards": ["!defined(A)", "FEATURE_X"], "arms": [] }  // #elif
{ "guards": ["!defined(A)", "!FEATURE_X"], "arms": [] } // chain's #else
```

Every row carries both keys; `arms` is filled by the stage 2.x pass.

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
`(son, file)` — father's own TU first (statics), then a unique match; a
name defined in several TUs (the per-platform implementation pattern)
keeps **one row per candidate file**, sorted, each carrying the
occurrence's own condition — no build's implementation is dropped, and
every candidate file joins its own description in stage 3; a name with no
definition in the tree → `file: null`, external, kept as a row.
`fathers.json` is born
complete, leaving stage 3 purely AI. The walk is tree-sitter-only and
AI-free: stage 2 **recomputes every run**, no invalidation machinery.

The stage closes with one reverse pass over the raw trees giving each
father its `callers`: the unique in-tree function names that call him, in
first-appearance order (sorted-file walk, trees shared with the forward
walk). The document cites a father's callers by name only, so this is the
single collapsed field of `fathers.json` — no conditions, no occurrence
rows; the raw shape stays re-derivable from source.

### Stage 2.x — runtime arms: if · loop · switch

The call-site walk passes through `if`, loop, and `switch` constructs just
as it passes through `preproc_*` nodes: each enclosing runtime construct
contributes one `{kind, text}` `arms` entry to the row's condition,
outermost first.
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
    { "kind": "loop", "text": "for (i = 0; i < RING_SIZE; i = next(i))" },
    { "kind": "case", "switch": "msg_type", "arm": ["MSG_ACK", "MSG_NACK"] }
  ]
}
```

Both keys sit on every row; a call nothing gates carries two empty lists.
What contributes:

| construct | entry |
|---|---|
| `if` | its test text in the then-arm rows, `!(text)` in the else-arm rows; nothing for a call in the test itself |
| `while` / `for` / `do` | its header `text` — on every call in the statement: body, test, or `for` clause alike |
| `switch` | nothing of its own; its selector rides on the `case` entries |
| `case` | its label(s) as `arm`; `default` carries every case label in the switch body, positive — `kind` says which |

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
  `door_opened == 0`. Negation applies only to bare expressions — guard
  conditions, `if` tests, `case` labels; loop headers and switch
  selectors store as written and are never negated, so `!(while (…))`
  is unconstructible. Every string is Ctrl-F-able into its source line.
- **`if` statements are the only statement-level branching**: ternary
  `? :` and short-circuit `&&` / `||` never contribute text — calls inside
  them are ordinary sons taking conditions from enclosing constructs.
- A call in a **test position** is a son in its own right: the call in an
  `if` test or `switch` selector carries the enclosing arms, never its own
  construct's text. Loops contribute by position-blind ancestorship, so
  the loop entry holds even for a call in the loop's own test — `poll()`
  in `while (poll())` rows as `text: "while (poll())"`, the header
  naming it.
- **Loops** contribute one entry per enclosing loop, its header verbatim:
  `while (poll())`, `for (i = 0; i < n; i++)`, and a `do`'s trailing
  `while (again())` — a do's header is split by its own body, and the
  test substring is its verbatim form (loop-control variables are part of
  the text). Repetition reads out of the header itself; `kind: "loop"`
  is docgen's flag for it. Row source order stands.
- **Switch**: the selector rides on the case entry; the `switch` node alone
  contributes nothing, and `case_statement` sits directly on the ancestor
  path. `arm` lists the labels attached to the reached body — a label-only
  `case` directly above stacks onto the same entry. A `default` stores
  every case label in the switch body as `kind: "default"` with the same
  positive label list — `#ifdef`-guarded labels included; the sweep is
  lexical and consults nothing else. The kind is the only difference: a
  `case` is a set of alternatives, a `default` the complement of that set,
  and docgen makes the distinction. **Fallthrough across code-bearing
  cases is not scanned**: such a row under-states, never mis-states.
- Guards and arms are independent lists, each outermost first; guards
  render outermost (compile-time before runtime).

Implementation lives in `callsites.py`: the same ancestor walk, a wider
type dispatch. AI-free, recomputed every run.

### Stage 3 — AI enrich

- Runs after stage 2, on the live objects: the description scope is the
  **son set plus the father set** — the distinct `(son, file)` of the
  call-site rows **and** every configured father's `(name, file)`, every
  guard-variant record behind each name. A son is described from its
  caller's perspective (only functions a father calls are paid that way);
  a father that nothing in scope calls is described as the entry function
  it is, so its own section carries a summary. Father records additionally
  carry an `ai_desc` on **every input entry** — the input layer the
  document renders in the entrance's input table; sons' inputs are never
  described (no depth-1 section renders them). `ai = "off"` skips the
  stage entirely: carried descriptions survive in the cache untouched,
  and undescribed functions simply stay bare.
- The scope collapses to one record per `(name, file, guards)` — one AI
  call per body variant, whoever calls him. A record that is both a son
  and a father is described once as a function, from the caller's side.
- The prompt anchors on the record's `return_type` + `inputs`, then the
  **readable body re-derived from the raw tree**: `normalized_body` is
  whitespace-destroyed and the cache holds no `body_code` by design, so
  enrich walks the raw source (`guards.py`'s definition pairing) only
  for the records it is about to describe, truncated as moduledesign's
  prompt truncates.
- The ask: for a son, what the function accomplishes **from its
  father's perspective**; for a father, what the **entry function** as a
  whole accomplishes; for one of a father's input entries, what that
  input supplies or consumes (its siblings listed beside it). All
  简洁中文、**不超过 20 字**, the same Chinese prompt culture as
  `shared/ai.py`.
- Enrich describes every scoped record's missing summary and every
  undescribed father-input entry — **one call per missing item** — and
  only a successful call writes that field. There is nothing to re-check:
  stage 1's graft rule guarantees a present `ai_desc` describes its
  object's current state, so unchanged records and inputs are never
  re-described and the per-run cost is new-or-changed items.
- A failed attempt (retries exhausted in `shared/ai.py`) leaves
  `ai_desc` absent — the next run enriches it again. No failure marker
  is cached; archdesign never stores moduledesign's `AI_FAILED` text.
- Enrich is the sole writer of `ai_desc`. It mutates the live records
  and atomically rewrites the functions cache **after every AI
  response**, so an interrupt never loses a paid description — the next
  run's stage-1 graft carries whatever landed. A final rewrite closes
  the stage, leaving the written file equal to the returned records,
  per the data-flow rule.
- External sons have no record and no body: their rows render without a
  description.

### Stage 4 — Docgen

`docgen.py` joins the live `records` and `fathers` into a module model;
the `generators/` registry dispatches on `format` — `markdown.py` and
`docx.py` each export `EXTENSION` and `render_module(doc) -> bytes`, and
docgen writes those bytes. An unknown format raises
`NotImplementedError`, which cli turns into a friendly failure.

**Files.** One `.md` or `.docx` per `[[modules]]` table, matching the
configured format, in `output_folder` (resolved
against the config file's directory, created on demand). The filename is
the module name with illegal Windows filename characters and whitespace
replaced by `_`; two names sanitizing to the same file abort the run
**before anything is written**, and the whole document set is rendered
before the first write — no partial output.

**Section shape** (fathers in config order, entrances within a module in
config order):

- `# {module name}`, then `## {father name}`.
- One plain-text header line, no code fence or backticks:
  `{ai_desc}。函数：{declaration}{该函数由 A、B 调用|该函数无工程内调用者}，{返回 int|无返回值}。`
  `ai_desc` is the literal `no description` when absent; the
  `declaration` is the cached text with runs of whitespace collapsed to
  one space (`（声明不可用）` when absent); when there are no inputs the
  line continues with `无输入。`.
- When inputs exist, `输入参数` bullets follow
  (`- name（direction）：desc`). Inputs are sorted by name: the parser
  emits globals from a set union, so the raw order shifts between
  processes and would churn regenerated documents.
- The sons table below it.

**Variant bodies.** A father with several `#ifdef`-variant records
renders one block per variant under `### {guards joined with &&}`
(`无条件` for `[]`), each with its own description, declaration, return
type and inputs; the sons table is shared and appears once, since call
sites are per father, not per variant.

**Sons table.** `| 函数名称 | 描述 | 有效等价类 | 无效等价类 |`.

- The two class cells are produced by `conditions.py` while the son row
  is built; the renderer prints each returned piece as its own `•`
  bullet — `<br>`-separated in markdown (a markdown table cell cannot
  hold a real list), one paragraph per bullet in the docx table. A
  condition is a conjunction of independently translated
  pieces, each giving a `(positive, negative)` pair — one bullet per
  piece: 有效 bullets are all required, 无效 bullets are alternatives
  (any one invalidates, the De Morgan negation of that conjunction).
  An ungated call — `guards` and `arms` both empty — is 任何条件均成立 /
  无. A bare-identifier guard (or `!identifier`) reads 定义了A / 未定义A;
  `#ifdef A` and `#if A` are indistinguishable in the cache, so both read
  定义了A. An `if` arm is parsed with the shared C parser and its
  operators mapped to Chinese — `==` 等于, `!=` 不等于, `>` 大于,
  `>=` 大于等于, `<` 小于, `<=` 小于等于, `&&` 且, `||` 或 — leaving
  operands verbatim and preserving parentheses; the negative side swaps
  the comparison or applies De Morgan, so an else arm stored as
  `!(A == B)` reads 不等于 on the valid side and 等于 on the invalid one.
  A `case` arm reads every label as `{selector} 等于 {label}` — the
  labels are alternatives (positive side 或, negative side 且). A
  `default` is the complement of the switch body's labels (positive
  side 且, negative side 或); a switch with no case labels contributes
  nothing. A non-identifier guard (comparison, `defined()`, compound
  text) is copied **verbatim** — its old 定义了A shorthand does not
  apply — with the mechanical `!(…)` wrapper as the invalid bullet; no
  interpretation, no cache change. A `loop` arm translates **only** its
  condition, with the `if` renderer: a `for`'s initializer and update
  never gate entry, and a `do`'s trailing `while` arrives in the same
  header form. An empty condition (`for (;;)`) or a literal-true one
  (`while (1)`) gates nothing and contributes no bullet. Rows with an
  unparseable `if`/loop expression or an unusable switch label (a GNU
  `...` range) fall back to the raw condition JSON (with 无效等价类
  empty) — all or nothing; docgen never interprets an arm.
- Exact duplicate rows (same son, file, condition) collapse; source
  order stands.
- The description is the `(son, file)` record's `ai_desc` (placeholder
  when absent); an external son (`file: null`) has no record and always
  shows the placeholder. A same-file son with several guard-variant
  records lists each description under its definition guards — one
  call-site row covers all variants.
- A son defined in several TUs keeps stage 2's one row per file; its
  name carries the file (basename, or the path relative to `root_dir`
  when two candidates share a basename) so the rows stay
  distinguishable.
- A son that is itself a father renders as a plain name — no link.
- A father with no sons renders `（无）` instead of an empty table.

**Strict data.** A father or in-tree son without a function record means
the two caches disagree: `fail()` — a corrupt cache is loud, never a
degraded document.

## Cache shapes

Flat files directly in the shared cache dir, one name format:
`{projkey}_archdesign_{kind}.json`, `projkey` from
`build_cache_name(project_root, doctype)`. The doctype in the filename is the
isolation boundary: record-guard-mode bytes and collapse-mode bytes for one
project never share a file.

Every file carries `"version"` and the gate's `"code_stamp"` header (plus
`"entrances"` in `fathers.json`). The design holds **no per-record
hashes**: description staleness is decided at extraction time by
body-text equality — the archdesign-local stage-1 graft rule — not by a
seal an enrich step must verify. The single project-wide digest exists
only to skip re-analysis; it never judges an individual body. Nothing
needs invalidation logic beyond the gate: stage 2's raw walk is cheap and
AI-free, so `fathers.json` rewrites on every gate miss.

| File | Contents | Lifetime |
|---|---|---|
| `…_archdesign_functions.json` | one record per `(name, file, guards)`: name, file, `declaration` (the raw definition text up to the body's opening `{` — storage class, return type, parameters verbatim; absent when the body could not be paired), signature, `normalized_body`, definition `guards` (the chain enclosing that variant body; `[]` = unconditional) — the structure fields extraction writes — plus `ai_desc` fields, written only by enrich: one on the record, present only when it describes the record's current body, and one on each **input entry of a configured father**, present only when it describes that input's current identity tuple. No call lists — stage 2's raw walk re-derives call sites with their guards; `called_by` and function-level `conditional_macros` are read by no depth-1 stage. Entrances validate and sons resolve against it | written on every gate miss (all `ai_desc` fields carried by the stage-1 body+identity rule); on a hit the file is loaded and enrich rewrites it after each AI response |
| `…_archdesign_fathers.json` | one record per configured father, config order; depth-1 `call_sites`, one row per occurrence × resolved candidate file in source order, each `{son, file (multi-TU sons: one row per file; null → defined only outside the tree), condition {guards[], arms[]}}` — both keys on every row, ungated calls hold two empty lists — plus `callers` (unique in-tree caller names, collapsed to a list: the doc cites callers by name); unresolved entrances never reach it — validation aborted the run; headers `version`, `code_stamp`, `entrances` | rewritten on every gate miss (entrance-list edits and code edits both count as misses); reused on hits |

Conventions: the cache stores complete, raw call sites and conditions;
filtering, platform emphasis, and formatting happen at docgen time only.
Every `file` field is an absolute path, in both caches.

**Data flow rule: caches are the cross-run contract, never an intra-run
bus.** Inside one consecutive run, each stage returns its product and the
next stage consumes the live objects — nothing reloads a JSON file that the
same run just wrote (`records` flows from stage 1 to stages 2+ in memory;
`fathers` will flow from stage 2 to stages 3+ the same way). Producers still
write every file they own: the disk copies serve the *next* run (description
reuse across entrance-list edits, AI change gating) and human review. A
returned list and its written file are always equal; that identity is what
makes the in-memory handoff safe, and it is test-enforced.
At depth 1, globals and types are parser-internal inputs — extraction reads
them, nothing renders them, so they stay in memory.

## Change detection policy

Composed per run:

1. the freshness gate (see Freshness gate) decides whether stages 1-2 run
   at all: one project-wide content digest, unchanged ⇒ both caches are
   the previous run's, loaded and handed on;
2. on a miss, `fathers.json` is recomputed whole (raw walk, no AI), so
   `entrances` edits, `#ifdef` guard edits, and `if`/loop/switch edits
   always land — no per-record invalidation machinery;
3. description reuse rides on stage 1's graft rule (see Stage 1): the
   previous functions cache is loaded and each `ai_desc` is carried onto
   fresh records on body-text equality — an input's text additionally
   needs its identity tuple — modified and added items arrive without
   one, and stage 3 describes exactly the items that lack `ai_desc`. No
   per-record hash, no diff object crossing stages, no second change-check
   anywhere.

## Package layout

Vertical slice, imports only `shared/` + stdlib, mirroring moduledesign:

```
archdesign/
  config.py       # v2 schema above
  runner.py       # run(config_path, raw_config): validation, path resolution
                  # (relative to config dir), AI onboarding trigger
  extract.py      # stage 1: shared/parser record-guard scan, the ai_desc
                  # graft against the previous cache, functions cache write,
                  # then the entrance gate (calls entrances.py; aborts on miss)
  entrances.py    # hard entrance validation: name -> unique file or fail()
  callsites.py    # stage 2 ancestor walk: call sites + enter conditions
  enrich.py       # stage 3: son+father variant dedupe, raw-tree body fetch,
                  # shared/ai.py calls for records and father inputs
                  # lacking ai_desc (Chinese, <20 chars), rewrites the
                  # functions cache
  conditions.py   # stage 4 seam: valid_items / invalid_items (one pair
                  # per piece; ungated -> 任何条件均成立 / 无; simple
                  # guards -> 定义了A / 未定义A; if arms -> operator-word
                  # Chinese with De Morgan negation; case/default ->
                  # selector equalities; else raw JSON / empty)
  docgen.py       # stage 4: join records+fathers into the module model,
                  # one document per module (format dispatch, byte writes)
  generators/     # markdown.py · docx.py renderers, EXTENSION + bytes each
```

### Shared layer

Both slices run on `shared/`, flattened because the project is C-only — no
language tier:

```
shared/parser/     functions.py · globals.py · types.py   pure extraction, no AI, no cache writes
shared/models.py   FuncDef, GlobalVar, TypeDef, TypesData, FuncInput, FuncReturn (TypedDicts)
shared/cache.py    atomic load/write for the JSON caches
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
