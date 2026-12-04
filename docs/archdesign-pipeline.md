# archdesign Pipeline Design

Status: **design agreed, pipeline not yet implemented** (`archdesign/pipeline.run()`
raises `NotImplementedError`). The shared-layer groundwork it depends on is done:
`shared/parser/`, `shared/models.py`, `shared/cache.py`, `shared/compare.py`,
`shared/images.py`. Sample config: `examples/ad-example-ato/archdesign.toml`.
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
  format, ai}`; unknown keys are rejected with the `fail()` convention. There
  is no platform knob: the document is the full map, every build visible.
- Document sections come from the analysis: one per entrance, in config order.
- Entrance names are unique across the tree (they are `extern`-level), so plain
  strings are the whole interface. Two validation outcomes, both `fail()`-friendly:
  - name absent from the function cache → loud stderr warning
    ("entrance X not found; did you mean …?"), a "not found" stub section in
    the rendered document, and **exit 1** — visible in CI, never silently
    missing from the doc;
  - name defined in two translation units → `fail()` asking to clarify.

## Pipeline

```
config ─► extract ─► call-site guard analysis ─► resolve & AI enrich ─► docgen
```

### Stage 1 — Extract

Walk `root_dir`, parse all `.c`/`.h` with `shared/parser` in **record-guard mode**,
cache the results (see Cache shapes). Entrance names are validated against the
function cache immediately after.

### Stage 2 — Call-site guard analysis

For each entrance's **own body only** (depth 1 — the document covers one
generation), enumerate every call expression and record its **macro guards**:
the `#ifdef` / `#if` / `#elif` / `#else` chain enclosing it. The **enter
condition** vocabulary in v1 is exactly:

```jsonc
{ "always": true }                              // unconditional call
{ "guards": ["PLATFORM_CVC_300C"] }             // #ifdef PLATFORM_CVC_300C
{ "guards": ["!PLATFORM_EVC"] }                 // #ifndef PLATFORM_EVC
{ "guards": ["defined(A) && !defined(B)"] }     // complex #if, kept as text
```

`guards` is the directive's own condition text, conjuncted outermost-first and
rendered verbatim — nothing in the pipeline evaluates it, so no structured
polarity is stored; label, don't select. Implementation: a tree-sitter
ancestor walk over each call node inside the father's raw source range — the
call-site-level sibling of the function-level guard collection in
`shared/parser` (`_scan_conditional_regions`). The same walk extends later
with `if` condition text, `switch` `case`, and loop membership as condition
kinds; v1 stops at preprocessor guards because that is how these entrances
are actually written.

**Preprocessor mode (decided).** archdesign always parses in **record-guards
mode**: every branch of each `#if/#elif/#else` chain survives the parse,
labeled with its guard text, so one document shows both the EVC and the
CVC_300C call sites, each attributed to its macro. One exception: provably-false
branches (`#if 0`) are **dropped at extraction** — dead code is not
architecture. This mode lives in `shared/parser` alongside moduledesign's
collapse-to-one-branch mode (`preprocess_c_code`). Because there is no
`defines` key, the parser never evaluates a macro condition on archdesign's
behalf — it only reads and labels, so no platform state enters the pipeline.

### Stage 3 — Resolve + AI enrich

- Each call site joins against the function cache on name → `(name, file)`,
  signature. A son with no definition in the tree is marked `external` and
  **kept as a row** — reaching outside the analyzed scope is architectural
  information.
- AI runs **once per son** (dedup by identity before the batch), prompt:
  *"describe in ≤6 words what this function accomplishes from its father's
  perspective"*.
- Descriptions are cached against the son's `body_md5` (hash of his
  `normalized_body` at describe time), so unchanged sons are never re-described
  (the change-gated reuse pattern of `shared/compare.py`).

### Stage 4 — Docgen

One document; one section per entrance, **in config order**. Rows stay in
**source order** — the call sequence is part of the architecture (init before
proc, input before output); platform grouping reads out of the condition column.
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

Freshness is carried as readable data and checked at load by direct comparison:
every file has `"version"`, and `fathers.json`'s father-name sequence is
compared against the current config — any mismatch → recompute. The one hash in
the design is `body_md5` per son record in `sons.json`: the fingerprint of the
body that was described, compared against the functions cache at enrich time.

| File | Contents | Lifetime |
|---|---|---|
| `…_archdesign_functions.json` | record-guard extraction index: name, file, signature, `calls`, `normalized_body` — `called_by` and function-level `conditional_macros` are absent because depth-1 stages read neither. Entrances are validated and sons resolved against it | project only |
| `…_archdesign_fathers.json` | one record per configured father, config order; depth-1 `call_sites`, each with `"son"`, his `"file"` (null → external), and enter `condition` (`always` \| `guards[]`); header `version` | re-validated vs config on load |
| `…_archdesign_sons.json` | `"sons"` map keyed `name\|file` → `{body_md5, ai_desc}` | survives entrance-list edits; `body_md5` handles staleness |

Conventions: the cache stores complete, raw call sites and conditions;
filtering, platform emphasis, and formatting happen at docgen time only.
At depth 1, globals and types are parser-internal inputs — extraction reads
them, nothing renders them, so they stay in memory.

## Change detection policy

Composed from shared primitives, per run:

1. `entrances` name order vs the `fathers.json` records — any change re-runs
   the analysis stage and rewrites the tables;
2. `shared/compare.compare_functions` over the son set — only modified or added
   sons trigger AI re-describes; renames transfer `ai_desc` (archdesign passes
   `("ai_desc",)` as its `desc_fields`);
3. call-site conditions are re-derived from cache data at docgen — cheap, no AI —
   so `#ifdef` guard edits need no invalidation logic of their own.

## Package layout

Vertical slice, imports only `shared/` + stdlib, mirroring moduledesign:

```
archdesign/
  config.py       # v2 schema above
  runner.py       # run(config_path, raw_config): validation, path resolution
                  # (relative to config dir), AI onboarding trigger
  extract.py      # stage 1 orchestration over shared/parser (record-guard mode)
  entrances.py    # name -> cache lookup + validation messages
  callsites.py    # stage 2 ancestor walk: call sites + enter conditions
  enrich.py       # stage 3 son dedupe, shared/ai.py calls, description cache
  docgen.py       # stage 4 + generators/ (markdown, docx)
```

### Shared layer (done)

The infrastructure both slices need now lives in `shared/`, flattened because
the project is C-only — no language tier:

```
shared/parser/     functions.py · globals.py · types.py   pure extraction, no AI, no cache writes
shared/models.py   FuncDef, GlobalVar, TypeDef, TypesData, FuncInput, FuncReturn (TypedDicts)
shared/cache.py    atomic load/write for the three JSON kinds
shared/compare.py  diff mechanism + rename correlation; transfers take desc_fields
shared/images.py   Pillow call-graph renderer
```

`moduledesign/pipeline.py` calls `shared/parser` scans and pairs them with
`moduledesign/enrich.py` (its AI-refresh policy, incl. `_FUNC_DESC_FIELDS` /
`_TYPE_DESC_FIELDS` passed to `compare`). archdesign will do the same pairing
with its own `enrich.py`. Adding another language means reintroducing a tier;
per the C-only decision, that is a future call, not a present abstraction.

## Scope commitments

- An entrance is whatever the user lists; the tool holds no notion of what an
  entrance "should" be (`main`, ISRs, vector entries all happen to qualify).
- "Interface" and "dead code" are reported observations derived from call
  edges, never config concepts.
- Unreached-function reporting and entrance auto-discovery are possible
  additions on top of these phases; v1 ships the father→son document.

## Open questions

1. Depth beyond 1: recurse into sons who are not entrances?
2. Fixed chapter labels, or purely entrance-driven sections?
3. When the ancestor walk grows `if`/`case`/loop conditions: raw source text
   or normalized form?
