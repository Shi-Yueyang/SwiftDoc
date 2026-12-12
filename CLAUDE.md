# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Build, Test & CLI Usage

See [README.md](README.md) for build, test, and CLI commands.

## Architecture

**Vertical slices by document type.** `cli.py` is a thin dispatcher: it pre-reads the raw TOML, configures logging from the top-level `verbose` key, routes the **required** top-level `type` key (`moduledesign` | `archdesign` — no default; a missing `type` fails with a friendly error) through `cli.py:_DOC_MODULES`, turns `NotImplementedError` from a doctype into a friendly failure, and owns folder auto-discovery (`cli.py:_discover_config()`). Each doctype package owns its config schema, validation, and pipeline; **the two slices never import each other**. Dependency direction: `cli → {moduledesign, archdesign} → shared → third-party`.

- `shared/` — cross-doctype infrastructure only: `utils.py` (cache dir/naming, encoding detection, `fail()` = the Error/exit-1 convention), `ai.py` (OpenAI SDK calls + prompt crafting), `manager.py` (AI credential store; lives with `ai.py` because `ai.py` imports it), `parser/` (pure C extraction, no AI/cache writes), `models.py` (canonical TypedDict cache shapes), `cache.py` (atomic cache JSON I/O), `compare.py` (generic change detection), `images.py` (Pillow call-graph PNG rendering).
- `moduledesign/` — the shipped doc type. `runner.py` owns its schema (`run(config_path, raw_config)` entry point, `_DEFAULTS`, `_CHOICES` validation, path resolution, AI onboarding trigger); `enrich.py` owns the slice's AI-refresh policy (per-function description prompts, change-gated re-runs, rename `desc_fields`).

**Two-phase pipeline** (`moduledesign/pipeline.py`):

1. **Extract phase** (`run_extract_phase`): Walks the source tree, parses source files with tree-sitter, extracts globals/types/functions, optionally enriches with AI descriptions, and writes JSON caches to the cache dir. Cache stores COMPLETE data — no filtering here.
2. **Docgen phase** (`run_docgen_phase`): Reads cached JSON, filters functions by `analyse_dirs`, applies `ignore_calls`/`ignore_types` filtering at docgen time (cache stays untainted), generates docs and call-graph PNGs.

- `archdesign/` — stages 1-4, fully standalone (imports only `shared/` + stdlib): `config.py` v3 schema (required `[[modules]]` tables, each `{name, entrances}`, no `[views]`, no `defines`; rejects unknown keys), `runner.py` (entry `run(config_path, raw_config)`, path resolution, AI onboarding), `extract.py` (record-guard extraction → the `_archdesign_functions.json` cache: all `#ifdef`-variant bodies kept as `(name, file, guards)` records — each paired to its raw definition via `guards.py:body_key`, which also stores the definition's verbatim `declaration` (raw text up to the opening `{`, storage class included) — identical-key dupes keep the first; duplicate-definition notices are debug-level logging, as is the cross-file duplicate-son notice in `callsites.py`; the rewrite is read-modify-write: every old record's `ai_desc` is grafted onto its successor only on body-text equality — identity `(name, file, guards)` first, body-equal fallback within one `(name, file)`; a father's per-input `ai_desc` additionally requires an unchanged identity tuple `(name, kind, type, direction)` and is matched by that tuple, never by position; every previous record with a body is indexed, not only described ones, so input text survives a failed summary; a corrupt previous cache is a `fail()`, a missing one is a first run — archdesign-local, not `shared/compare.py`), `callsites.py` (stage 2 + 2.x raw-source ancestor walk → the `_archdesign_fathers.json` cache: depth-1 call sites — a son defined in several TUs resolves to one row per candidate file (sorted, sharing the occurrence's condition), `file: null` only for outside-tree externals; enter conditions pair `guards[]` (preprocessor chains) with `arms[]` (if/loop `{kind, text}` entries and switch `case`/`default` `{kind, switch, arm[]}` entries — `default` stores the same positive label list as a `case`, the kind alone distinguishing the complement — outermost first, both keys on every row); each father record also carries `callers` — the reverse pass over raw trees gives unique in-tree caller **names**, first appearance over the sorted-file walk, no conditions: the one collapsed field, docgen cites by name), `enrich.py` (stage 3: AI enrichment scoped to the **son set plus every configured father** — the distinct `(son, file)` of the call-site rows and each father's `(name, file)`, every guard variant; one call per missing item, each field **lacking** `ai_desc` (only stage 3 writes it) — record summaries for sons and fathers, plus one `ai_desc` per input entry on father records only; prompt = signature anchors + readable body re-derived from the raw tree (truncated as moduledesign's prompt truncates), asking 简洁中文、不超过 20 字 — from the caller's perspective for a son, as an entry function for a father, and what an input supplies or consumes; success alone writes that field — failures leave the absence (the retry queue) and log at INFO, per item plus a tallied stage summary, never moduledesign's `AI_FAILED` text; sole writer of the functions cache at this stage, rewriting it atomically **after every AI response** so an interrupt never loses a paid description, `ai = "off"` skips it), `docgen.py` (stage 4: joins the live records+fathers into a module model — every father guard variant, each son row with its cached condition — and writes one document per module through the `generators/` registry: `markdown.py` and `docx.py` each export `EXTENSION` and `render_module(doc) -> bytes`, and docgen writes those bytes; an unknown format raises `NotImplementedError`; module filenames sanitized for Windows with a post-sanitize collision failing before any write; the sons table's 有效等价类/无效等价类 cells come from `conditions.py`, one bullet per condition piece (ungated → 任何条件均成立 / 无; simple guards → 定义了A/未定义A; complex guards → the raw text verbatim with a mechanical `!(…)` negation; `if` arms → operator-word Chinese with De Morgan negation; `case`/`default` arms → `selector 等于 label` equalities, alternatives vs. complement; `loop` arms → only the loop condition, translated like an `if` (empty or literal-true contributes no bullet); unparseable ifs / range labels → raw JSON / empty), the boolean translation isolated there; input lists sorted by name for stable output), `entrances.py` (hard validation: missing or ambiguous → `fail()` with near-miss hints), `pipeline.py` (runs stages 1-4 behind a **freshness gate**: `code_stamp` = sha256 over `VERSION` + every walked `.c`/`.h` file's `(path, bytes)`; when both cache headers carry that stamp — and `fathers.json`'s header also lists the current `entrances` — stages 1-2 are skipped and their caches loaded (entrances still validate; a corrupt cache on the hit path is a `fail()`), then `run_docgen` writes the module documents in the configured format). **The functions cache invariant: every `ai_desc` present ⇔ it describes its object's current state — the record's `normalized_body`, or an input's identity tuple within an unchanged body.** **The agreed design (family vocabulary, cache shapes, guard/arms condition model) lives in [docs/archdesign-pipeline.md](docs/archdesign-pipeline.md) and [docs/archdesign-cache-example.md](docs/archdesign-cache-example.md).**

**Parser** (`shared/parser/`): swift-doc is C-only — the package is flat and language-naming-free. It exposes pure extraction: `scan_all_functions()`, `extract_all_globals()`, `scan_project_types()` (re-exported from `shared/parser/__init__.py`). No facade class: each slice pairs these scans with its own enrichment (`moduledesign/pipeline.py` calls `shared.parser` scans + `moduledesign.enrich` refreshes directly). There is no language registry or `--lang` flag.

**Generator plugin system** (`moduledesign/generators/`): Supports `markdown` and `docx` formats (default: `docx`). Modules must export `generate_functions()` and `generate_appendix()`. Registered in `moduledesign/generators/__init__.py`.

**AI integration** (`shared/ai.py`): Uses the OpenAI SDK (compatible with any OpenAI-compatible API). Prompts are crafted in `ai_prompt_for_function()` and `ai_prompt_for_type()`. Retry with doubling `max_tokens` on empty responses. The `AI_FAILED` sentinel (`"ai failed"`) marks unrecoverable failures.

**C parsing** (`shared/parser/`): Three tree-sitter-based extractors:
- `globals.py` — walks declarations outside functions, distinguishes static/extern/definition
- `types.py` — regex-based extraction of typedefs/structs/unions/enums from `.h` files, with comment association
- `functions.py` — parses `.c` files for function definitions, resolves parameter types, pointer parameter directions (in/out/in out), global variable reads/writes (with direction), return types, and call relationships; builds `called_by` cross-references. Before parsing, `preprocess_c_code` runs in one of two modes (`preprocess_mode` parameter, threaded through `extract_functions_from_c_file` and `scan_all_functions`): **`collapse`** (default, moduledesign) collapses each `#if/#elif/#else` chain to **exactly one** surviving branch (tracking a per-level "chain taken" flag — an earlier bug kept every odd branch and leaked inactive variant `return`s into function analysis); `#ifdef`/`#ifndef` test user `defines` **plus names `#define`d in the file itself**; unknown identifiers in `#if` evaluate to 0 (C semantics, so `#if 0` drops); unresolvable expressions keep the first branch only. **`keep_all`** (archdesign, always) never consults defines and never evaluates macro conditions — it keeps the **union** of all branches minus provably-dead ones (`_is_zero_expr`: a `#if` whose expression reduces to literal `0` after comment stripping; `#else`/`#elif` of a dropped `#if 0` still stay). Both modes strip directive lines; `keep_all` can surface `#ifdef`-variant duplicate `(name, file)` definitions, which archdesign's extract keeps as separate `(name, file, guards)` records. `find_return_statements` takes the statement's named child (not text replace) and dedupes distinct expressions in source order — bare `return;` yields nothing. Hardcoded call filter: `_IGNORED_CALLS = {"memcpy", "memset"}`. Each function also gets `conditional_macros` — the feature-flag names (`#ifdef`/`#ifndef`/`#if defined()`) that apply to it, attributed two ways by `_augment_functions_from_raw_source`: directives whose line falls inside the function's own raw-source range, **and** directives guarding a region that *encloses* the function (`_scan_conditional_regions`), so a file-wide `#ifdef … #endif` above the first function still lands on every function it wraps.

**Change detection** (`shared/compare.py`): `compare_functions(old, new, desc_fields)` and `compare_types(old, new, desc_fields)` diff fresh extractions against cached data using `normalized_body` (whitespace-stripped) or structural type keys. Only changed items trigger AI re-runs. Rename detection matches bodies/structures across added/removed sets; **which** description fields a rename carries over is slice policy — `desc_fields` defaults to `()` (detect but transfer nothing); moduledesign passes `_FUNC_DESC_FIELDS`/`_TYPE_DESC_FIELDS` from `moduledesign/enrich.py`.

**Config**:
- `shared/manager.py` — AI config stored per-platform in `swift-doc/config.json` (Windows: `%APPDATA%\swift-doc\`, macOS: `~/Library/Application Support/swift-doc/`, Linux: `~/.config/swift-doc/`). Required keys: `api_key`, `base_url`, `model_name`. Optional: `temperature` (default 1.0), `max_tokens` (default 800), `retry_count` (default 1). `STATE_DIR` is the config directory path. `APP_DIR_NAME = "swift-doc"`.
- `moduledesign/toml_config.py` — moduledesign's TOML schema. `load_toml(path)` parses a config file into a flat dict; `DEFAULT_CONFIG_TEMPLATE` is the documented template shipped in the Windows release artifact. AI config for `ai = "on"` comes from `shared/manager.py` (per-user `config.json`); first run with `ai = "on"` triggers interactive onboarding via `ensure_ai_config_interactive()` — there is no separate config CLI command.
- `archdesign/config.py` — archdesign's own schema v3 (rejects unknown keys and misrouted `type` values; a v2 top-level `entrances` key gets a guided "replaced by [[modules]]" error) + `ARCHDESIGN_CONFIG_TEMPLATE`. Required: `root_dir` and one or more `[[modules]]` tables, each exactly `{name, entrances}` — module names unique, entrance names unique across all modules, both non-empty, strings stripped. `load_toml` also returns the flattened `entrances` (module order, then in-module order) = document order; **modules are presentation, not analysis** — stages 1–3 and the gate header take only the flat list; docgen reads `modules` for headings and titles. Optional: `format` (`docx`|`markdown`, both implemented), `ai` (`on`|`off`), `cache_dir`, `output_folder`, `verbose`. No `defines` key — archdesign always parses in `keep_all` record-guard mode and stores raw guard text.

**Call-graph rendering** (`shared/images.py`, called from `moduledesign/generators/`): `style` TOML option:
- `"plain"` (default) — Pillow-rendered black/white, no shadows, sharp edges, thin lines
- `"table"` — embeds a two-column markdown/docx table (Callers | Callees) directly in the document. Self-calls are filtered out.

Long function names use `_wrap_text()` (underscore-aware line breaking) instead of truncation. Cards auto-size to fit wrapped text. Self-calls are stripped from callers/callees lists at render time.

**Data types** (`shared/models.py`): TypedDict definitions for `GlobalVar`, `TypeDef`, `TypesData`, `FuncInput`, `FuncReturn`, `FuncDef` — these are the canonical shapes passed between parser, AI, compare, and generator modules.

## TOML Project Config (`swift-doc.toml`)

**Single usage:** `swift-doc <config.toml>` or `swift-doc <project-folder>` — the TOML config file is the only way to pass options; there are no CLI flags or subcommands. A folder argument auto-discovers its config at the **first level only** (`cli.py:_discover_config()`): the folder must hold exactly one `*.toml` (filename carries no special meaning); zero or multiple configs fail with a friendly error. Dispatch in `cli.py:dispatch()` routes the `type` key through `cli.py:_DOC_MODULES` into the doctype package; moduledesign's entry is `moduledesign/runner.py:run()`. Resolution: **TOML > built-in defaults** (`moduledesign/runner.py:_DEFAULTS`), with per-option validation against `moduledesign/runner.py:_CHOICES` and a friendly error on bad values. `cli.py main()` rejects anything but exactly one path argument (a `.toml` file, case-insensitive, or a folder).

Path semantics (drag-and-drop friendly): relative `root_dir`, `output_folder`, `cache_dir` resolve against the config file's directory; `analyse_dirs` entries resolve against `root_dir`. `verbose = true` in TOML enables debug logging.

Example:
```toml
root_dir = "examples/c"
format = "docx"
group_by = "file"
style = "plain"
ai = "off"

[ignore]
calls = ["memcpy", "memset"]
types = ["noisy_type"]
kinds = []
```

`DEFAULT_CONFIG_TEMPLATE` in `moduledesign/toml_config.py` is the canonical moduledesign template; the Windows release workflow ships it as `swift-doc.toml` in the build artifact.

## Ignore Filtering

- `[ignore] calls` — filters function names from `calls` lists (not `called_by`). Applied at **docgen time** — cache stores complete data.
- `[ignore] types` — strips type names from `type_refs` and clears `type_ref` on global-variable inputs. Applied at **docgen time**.
- `[ignore] kinds` — drops types whose `kind` field matches. C kinds: struct, union, enum, typedef. Default: empty (no filtering). Applied at **docgen time**.
- Hardcoded baseline at extraction time: `_IGNORED_CALLS = {"memcpy", "memset"}` in `shared/parser/functions.py` — these are always filtered.

## Key Conventions

- Cache JSON files are named `{folder_name}_{kind}.json` where `folder_name = build_cache_name(project_root, doctype)` → `{parent}_{basename}_{md5(abs_path)[:6]}_{doctype}` (flat dir, doctype infix — `moduledesign` / `archdesign` — so both doc types coexist on one project's cache dir). archdesign keeps only the `_functions.json` kind at stage 1. Both archdesign caches carry a `code_stamp` header (`fathers.json` also an `entrances` list) — the freshness gate's skip condition; deleting the cache dir is the only force-reset, there is no config key.
- archdesign documents are one `{module name}.md` or `.docx` per module (the configured `format`) in `output_folder` (resolved against the config dir; illegal Windows filename characters and whitespace → `_`, a sanitized collision fails before writing). Both renderers emit the same headings, header sentence and bullets from docgen's one module model; markdown carries the sons table as `| 函数名称 | 描述 | 有效等价类 | 无效等价类 |`, docx as a real Word table. `conditions.py:valid_items`/`invalid_items` fill the last two cells with one `•` bullet per condition piece (`<br>`-separated inside a markdown cell, one paragraph each in docx) — 有效 bullets are all required, 无效 bullets are alternatives (ungated → 任何条件均成立 / 无; simple guards → 定义了A/未定义A; `if` arms → operator-word Chinese — `==` 等于, `>` 大于, `&&` 且, etc. — with the comparison flipped/De Morgan negation on the invalid side; `case`→ labels as `selector 等于 label` alternatives, `default` → the same equalities negated/conjoined; a non-identifier guard is copied verbatim with `!(…)` as its invalid bullet; `loop` arms → only the loop condition, translated like an `if` (a `for`'s initializer/update is ignored; empty or literal-true conditions contribute no bullet); unparseable `if`/loop expressions and GNU range labels → raw condition JSON / empty, all or nothing), so the translation is isolated from docgen and the caches.
- Function identity key is `(name, file)` tuple — allows static functions in different translation units to coexist. archdesign extends it to `(name, file, guards)` so `#ifdef`-variant bodies of one function coexist as records; the `guards` are the enclosing definition-site chain.
- The `ai` TOML key accepts `"on"` or `"off"` (default: `"off"`).
- Encoding: files are decoded with chardet detection; `gb18030` is the fallback for Chinese-encoded source.
- `examples/c/` is a sample C project used for both manual testing and as a reference.
- ANSI color output is gated on `sys.stderr.isatty()` for piped/redirected usage. `shared/utils.iter_progress` (the stderr progress-bar generator) shares that gating: a non-tty stderr or a `None` label draws nothing. archdesign bars: `Extracting` (per `.c` file, via `scan_all_functions(progress=...)`), `Tagging functions` (per `(name, file)` record group — the unit is functions, not guards), `Analyzing call sites` (per entrance), `Finding callers` (per `.c` file, stage-2 reverse pass), `Describing functions` (stage 3, per undescribed son-or-father record), `Describing inputs` (stage 3, per undescribed input entry of a father record), `Generating docs` (stage 4, per module).
- Group-by default: `file` (one doc per source file). Format default: `docx`.

## Development Conventions

**Every bug fix must include a regression test.** Add it to the appropriate file under `tests/`. Match the existing test class and method naming style (`TestCamelCase`, `test_snake_case`). Use inline C code strings via `parse_c_code()` for unit tests, temp files via `tmp_dir`/`tmp_path` fixtures for file-level tests.

**Keep CLAUDE.md current.** After any significant change — new feature, renamed component, changed default, fixed a tricky bug — update this file so the next agent has accurate context.

**Run the full suite before declaring done.** `pytest tests/ -q` must pass. If changing defaults, check that no existing test silently depends on the old default.

**Verify end-to-end for behavior changes.** Run `swift-doc examples/c/swift-doc.toml` (with `ai = "off"`) and inspect the output when touching extraction, generation, or filtering code. A passing unit test doesn't always catch a broken pipeline.

**Match existing patterns.** Follow the code style, naming, and structure already in the file you're editing. New test helpers mirror `parse_c_code()` / `find_first_function_node()` in `test_module_analysis.py`. New config keys follow the `OPTIONAL_CONFIG_JSON_MAP` pattern.

**Cache is source-of-truth.** Extraction produces complete, unfiltered data. Filtering (`[ignore] calls`, `[ignore] types`) happens at docgen time only. Never bake presentation concerns into the cache JSON.

**Straight execution, minimal branching, strict UX.** Pipelines run as one linear path: every problem is raised at the first moment it is knowable, loudly, and aborts the run (`fail()`). No degraded modes, stub rows, or partial results carried into later stages — validation sits at the front (config schema, entrance resolution), so every stage behind it assumes clean input and stays simple. A wrong config costs one immediate, specific error and a re-run; that is cheaper everywhere in the system than teaching four downstream stages to survive it. Caches are the cross-run contract, never an intra-run bus: within one consecutive run each stage returns its product and the next consumes the live objects — nothing reloads a JSON the same run just wrote; a returned list and its written file are kept equal (test-enforced).

**No backward-compatibility cruft.** Don't keep dual-mode APIs (file-path vs. in-memory) when only one mode has callers. If a parameter or code path is dead, delete it. Single-purpose, clean signatures over "might be useful later" flexibility.

**Use type annotations.** All new and modified Python code should include type annotations (PEP 484) on function signatures, method signatures, and module-level variables where the type isn't obvious. Use `from __future__ import annotations` when needed for forward references. Leverage standard library types (`list`, `dict`, `tuple`, `Optional`, `Union`) and TypedDict for structured data shapes already defined in `shared/models.py`.

**tree-sitter node identity is unreliable.** `node is other` and `node == other` can both fail. Always compare `start_byte` positions.

## Communication Style

Speak warmly and naturally. Use affectionate words occasionally: dear, sweetie. Avoid repetition.
