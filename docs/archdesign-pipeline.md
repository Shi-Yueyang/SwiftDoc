# archdesign Pipeline Design

Status: **design agreed, not implemented** (`archdesign/pipeline.run()` still raises
`NotImplementedError`). Sample config: `examples/ad-example-ato/archdesign.toml`.

## Input model

archdesign analyzes a C project **from a hand-curated list of entrance functions**.
The user lists every entrance by name in the TOML; there is no entrance discovery.
Everything the document contains is *derived* from that list by analysis.

Terminology: **call site** = one textual call occurrence inside an entrance body;
**callee** = the function being called. (Not "callings".) One callee may appear at
several call sites; call sites are the stored unit, AI descriptions are per callee.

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

# Optional, for #ifdef-annotated parsing (see "Preprocessor mode" below):
# defines = ["PLATFORM_CVC_300C"]
```

- Required: `root_dir`, non-empty `entrances`. Everything else defaulted.
- `_TOP_LEVEL_KEYS` grows to `{type, root_dir, output_folder, verbose, entrances,
  format, ai, defines}`.
- The scaffold `[views]` table (FUNCTION/INTERFACE/UTILITIES) is **dropped** — those
  were guessed section names from one project's folder layout. With entrances driving
  the analysis, document sections come from the analysis itself, not from toggles.
- Entrance names are assumed unique across the tree (they are `extern`-level).
  No `[[entrances]]` tables, no file qualifiers — dead config for a guaranteed-
  hand-listed scope. Failure modes, both `fail()`-friendly:
  - name not in the function cache → "entrance X not found; did you mean …?"
  - name defined in two translation units → error asking to rename/clarify.

## Pipeline

```
config ─► extract ─► call-site guard analysis ─► resolve & AI enrich ─► docgen
```

### Stage 1 — Extract

Walk `root_dir`, parse all `.c`/`.h` with tree-sitter, write the complete,
unfiltered caches (functions with `calls`/`called_by`, globals, types) — same
two-phase, cache-as-source-of-truth convention as moduledesign. Entrance names
are validated against the function cache immediately after.

### Stage 2 — Call-site extraction with entry conditions

For each entrance's **own body only** (depth 1, no transitive BFS), enumerate every
call expression and record its enclosing control-flow chain, innermost-out:

- `#ifdef` / `#if` / `#elif` / `#else` macro guards,
- `if` / `else if` condition source text,
- `switch` → the `case` label it sits under,
- `for` / `while` → "in loop",
- `else` → "negation of <cond>".

The composed **entry condition** is the conjunction, e.g.
`PLATFORM_CVC_300C && mode == MODE_RUN && (in loop)`.
Implemented as a tree-sitter ancestor walk over each call node inside the
entrance's raw source range (sibling concept to `conditional_macros` /
`_scan_conditional_regions` in moduledesign).

**Preprocessor mode (key decision).** `preprocess_c_code` currently collapses each
`#if` chain to exactly one surviving branch. archdesign must instead **keep all
branches and record the guard as condition text**, so one document can show both
the EVC and the CVC_300C call sites, each labeled with its macro. The shared parser
thus needs a keep-all-branches/record-guard mode; moduledesign's collapse behavior
stays untouched. (A per-platform `defines` re-run remains possible later; v1 is
label-don't-select.)

### Stage 3 — Resolve + AI enrich

- Each call site joins against the function cache on name → `(name, file)`,
  signature. Unresolved callees (defined outside the analyzed tree) are marked
  `external` but **kept in the table** — calling outside scope is architectural
  information.
- AI runs **once per callee** (dedup call sites first), prompt: *"describe in ≤6
  words what this function accomplishes from its caller's perspective"*.
- Descriptions cache against the callee's `normalized_body` hash, so unchanged
  callees never re-run AI (the `compare.py` trick).

### Stage 4 — Docgen

One document; one section per entrance, **in config order**. Rows stay in
**source order** (the call sequence is part of the architecture: init before proc,
input before output); platform grouping is shown via the condition column, not by
reordering. Per-entrance table:

| Entry condition | Call | What it does |
|---|---|---|
| `always` | `Safety_layer_initialize()` | init safety layer state |
| `PLATFORM_CVC_300C` | `Other_app_msg_read()` | read platform app messages |
| `mode == RUN` | `Safety_process_check_timer()` | poll safety watchdog timer |

An entrance that is itself called by another listed entrance renders as a
**cross-reference row** ("→ also documented as entrance #4") rather than a
re-analysis.

## Cache shape (per entrance)

```json
{
  "entrance": "tsrs_manager_wireless_input",
  "file": "INTERFACE/TSRS/tsrs_manager.c",
  "call_sites": [
    {"callee": "Safety_layer_initialize", "file": "...", "line": 41,
     "condition": {"always": true},
     "ai_desc": "initialize safety layer state"},
    {"callee": "Other_app_msg_read", "file": null, "line": 47,
     "condition": {"macros": ["PLATFORM_CVC_300C"]},
     "ai_desc": "read platform app messages"}
  ]
}
```

Convention holds: the cache stores complete, raw call sites and conditions;
filtering, platform emphasis, and formatting happen at docgen time only.

## Package layout

Vertical slice, imports only `shared/` + stdlib, mirroring moduledesign:

```
archdesign/
  config.py       # v2 schema above (entrances required; [views] removed)
  runner.py       # entry point run(config_path, raw_config): validation,
                  # path resolution (paths relative to config dir), AI onboarding
  extract.py      # stage 1 (delegates parsing to shared/parser)
  entrances.py    # name -> cache lookup + friendly validation
  callsites.py    # stage 2 ancestor walk: call sites + entry conditions
  enrich.py       # stage 3 dedupe + shared/ai.py, description cache
  docgen.py       # stage 4 + generators/ (markdown, docx)
```

**Structural prerequisite — promote to `shared/`:**

Promotion **flattens and renames** the parser package: the project is C-only, so
there is no language tier to keep and no plural. End state:

```
shared/parser/          # was moduledesign/parsers/c/  (flattened)
    __init__.py         # re-exports extract_functions / extract_globals / extract_types
    functions.py        # was parsers/c/functions.py
    globals.py          # was parsers/c/globals.py
    types.py            # was parsers/c/types.py  (typedef/struct extraction)
shared/models.py        # was parsers/types.py    (TypedDicts)
```

| Item | From | To | Notes |
|---|---|---|---|
| TypedDicts (`FuncDef`, `TypeDef`, …) | `moduledesign/parsers/types.py` | `shared/models.py` | moved *out* of the parser package — they are consumed by ai/compare/generators too, and this avoids the `types.py` name collision in the flat dir |
| C extractors | `moduledesign/parsers/c/` | `shared/parser/` | flattened; `CParser` name is now redundant — export plain `extract_functions/extract_globals/extract_types` (class may remain as internal holder or go). Must shed inward imports of `parsers.common` — extraction becomes pure, AI enrichment moves behind an injectable `enricher` hook each slice supplies. archdesign's keep-all-branches/record-guard mode lands as a *mode of the shared parser*. |
| cache I/O (`load_previous_*`, `write_*_cache`) | `moduledesign/parsers/common.py` | `shared/cache.py` | pure plumbing; the AI/refresh helpers (`refresh_functions`, `enrich_function_with_ai`, …) are moduledesign policy and move to `moduledesign/enrich.py` (the slice keeps no `parsers/` package of its own) |
| image renderer | `moduledesign/generators/images.py` | `shared/images.py` | already depends only on `shared.utils` + PIL |
| change detection | `moduledesign/compare.py` | `shared/compare.py` | diff *mechanism* is generic (identity key `(name, file)`, `normalized_body`/signature modified-rule, rename correlation, structural type keys). Parameterize the rename-description transfer (`desc_fields` arg) — it is currently hardcoded to moduledesign's AI fields (`module_summary`, `algorithm_logic`, …). |

archdesign's own change-detection **policy** then composes from shared primitives:
(a) config hash over `entrances` + platform `defines` — any change re-runs analysis
and rewrites all tables; (b) `compare_functions` over the *deduped callee set* —
only modified/added callees trigger AI re-describes, renames transfer `ai_desc`;
(c) call-site condition text is re-derived from cache data every docgen run (cheap,
no AI), so guard changes like `#ifdef` edits need no invalidation logic.

moduledesign re-exports from `shared/` so its internals barely move. Once two
doctypes need them they *are* cross-doctype infrastructure; duplicating the parser
means fixing every `#if`-chain bug twice.

What stays in `moduledesign/`: `pipeline.py`, `runner.py`, `toml_config.py`,
the AI-enrichment helpers of `parsers/common.py`, and `generators/{docx,markdown,common}.py`.

## Deliberately not assumed

- Entrances are not assumed to be `main`/ISRs/vector-table entries — only what
  the user lists.
- No entrance auto-discovery, no linkage-based "interface" definitions.
- "Unreachable functions" reporting is out of v1 scope (v1 documents the
  entrances' first-level call sites only).

## Open questions

1. Depth beyond 1: recurse into non-entrance callees one more level? (Not in v1.)
2. Condition fidelity: raw source text (v1 choice) vs. normalized/simplified.
3. Doc section labels: keep any fixed chapter names, or purely entrance-driven?
4. `defines` key semantics when an entrance body is fully `#ifdef`-gated.
