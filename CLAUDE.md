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

- `archdesign/` — scaffold doc type, fully standalone (imports only `shared/` + stdlib): `config.py` placeholder schema (rejects unknown keys; `[views]` table with `FUNCTION`/`INTERFACE`/`UTILITIES`), `pipeline.run()` raises `NotImplementedError` until implemented. **The agreed design (entrance-list-driven pipeline, config v2 dropping `[views]`, cache shapes, migration plan) lives in [docs/archdesign-pipeline.md](docs/archdesign-pipeline.md).**

**Parser** (`shared/parser/`): swift-doc is C-only — the package is flat and language-naming-free. It exposes pure extraction: `scan_all_functions()`, `extract_all_globals()`, `scan_project_types()` (re-exported from `shared/parser/__init__.py`). No facade class: each slice pairs these scans with its own enrichment (`moduledesign/pipeline.py` calls `shared.parser` scans + `moduledesign.enrich` refreshes directly). There is no language registry or `--lang` flag.

**Generator plugin system** (`moduledesign/generators/`): Supports `markdown` and `docx` formats (default: `docx`). Modules must export `generate_functions()` and `generate_appendix()`. Registered in `moduledesign/generators/__init__.py`.

**AI integration** (`shared/ai.py`): Uses the OpenAI SDK (compatible with any OpenAI-compatible API). Prompts are crafted in `ai_prompt_for_function()` and `ai_prompt_for_type()`. Retry with doubling `max_tokens` on empty responses. The `AI_FAILED` sentinel (`"ai failed"`) marks unrecoverable failures.

**C parsing** (`shared/parser/`): Three tree-sitter-based extractors:
- `globals.py` — walks declarations outside functions, distinguishes static/extern/definition
- `types.py` — regex-based extraction of typedefs/structs/unions/enums from `.h` files, with comment association
- `functions.py` — parses `.c` files for function definitions, resolves parameter types, pointer parameter directions (in/out/in out), global variable reads/writes (with direction), return types, and call relationships; builds `called_by` cross-references. Before parsing, `preprocess_c_code` collapses each `#if/#elif/#else` chain to **exactly one** surviving branch (tracking a per-level "chain taken" flag — an earlier bug kept every odd branch and leaked inactive variant `return`s into function analysis); `#ifdef`/`#ifndef` test user `defines` **plus names `#define`d in the file itself**; unknown identifiers in `#if` evaluate to 0 (C semantics, so `#if 0` drops); unresolvable expressions keep the first branch only. `find_return_statements` takes the statement's named child (not text replace) and dedupes distinct expressions in source order — bare `return;` yields nothing. Hardcoded call filter: `_IGNORED_CALLS = {"memcpy", "memset"}`. Each function also gets `conditional_macros` — the feature-flag names (`#ifdef`/`#ifndef`/`#if defined()`) that apply to it, attributed two ways by `_augment_functions_from_raw_source`: directives whose line falls inside the function's own raw-source range, **and** directives guarding a region that *encloses* the function (`_scan_conditional_regions`), so a file-wide `#ifdef … #endif` above the first function still lands on every function it wraps.

**Change detection** (`shared/compare.py`): `compare_functions(old, new, desc_fields)` and `compare_types(old, new, desc_fields)` diff fresh extractions against cached data using `normalized_body` (whitespace-stripped) or structural type keys. Only changed items trigger AI re-runs. Rename detection matches bodies/structures across added/removed sets; **which** description fields a rename carries over is slice policy — `desc_fields` defaults to `()` (detect but transfer nothing); moduledesign passes `_FUNC_DESC_FIELDS`/`_TYPE_DESC_FIELDS` from `moduledesign/enrich.py`.

**Config**:
- `shared/manager.py` — AI config stored per-platform in `swift-doc/config.json` (Windows: `%APPDATA%\swift-doc\`, macOS: `~/Library/Application Support/swift-doc/`, Linux: `~/.config/swift-doc/`). Required keys: `api_key`, `base_url`, `model_name`. Optional: `temperature` (default 1.0), `max_tokens` (default 800), `retry_count` (default 1). `STATE_DIR` is the config directory path. `APP_DIR_NAME = "swift-doc"`.
- `moduledesign/toml_config.py` — moduledesign's TOML schema. `load_toml(path)` parses a config file into a flat dict; `DEFAULT_CONFIG_TEMPLATE` is the documented template shipped in the Windows release artifact. AI config for `ai = "on"` comes from `shared/manager.py` (per-user `config.json`); first run with `ai = "on"` triggers interactive onboarding via `ensure_ai_config_interactive()` — there is no separate config CLI command.
- `archdesign/config.py` — standalone placeholder schema with its own `load_toml` (rejects unknown keys and misrouted `type` values) + `ARCHDESIGN_CONFIG_TEMPLATE`.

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

- Cache JSON files are named `{folder_name}_{global_variables|functions|global_types}.json` where `folder_name` is the basename of the project root.
- Function identity key is `(name, file)` tuple — allows static functions in different translation units to coexist.
- The `ai` TOML key accepts `"on"` or `"off"` (default: `"off"`).
- Encoding: files are decoded with chardet detection; `gb18030` is the fallback for Chinese-encoded source.
- `examples/c/` is a sample C project used for both manual testing and as a reference.
- ANSI color output is gated on `sys.stderr.isatty()` for piped/redirected usage.
- Group-by default: `file` (one doc per source file). Format default: `docx`.

## Development Conventions

**Every bug fix must include a regression test.** Add it to the appropriate file under `tests/`. Match the existing test class and method naming style (`TestCamelCase`, `test_snake_case`). Use inline C code strings via `parse_c_code()` for unit tests, temp files via `tmp_dir`/`tmp_path` fixtures for file-level tests.

**Keep CLAUDE.md current.** After any significant change — new feature, renamed component, changed default, fixed a tricky bug — update this file so the next agent has accurate context.

**Run the full suite before declaring done.** `pytest tests/ -q` must pass. If changing defaults, check that no existing test silently depends on the old default.

**Verify end-to-end for behavior changes.** Run `swift-doc examples/c/swift-doc.toml` (with `ai = "off"`) and inspect the output when touching extraction, generation, or filtering code. A passing unit test doesn't always catch a broken pipeline.

**Match existing patterns.** Follow the code style, naming, and structure already in the file you're editing. New test helpers mirror `parse_c_code()` / `find_first_function_node()` in `test_module_analysis.py`. New config keys follow the `OPTIONAL_CONFIG_JSON_MAP` pattern.

**Cache is source-of-truth.** Extraction produces complete, unfiltered data. Filtering (`[ignore] calls`, `[ignore] types`) happens at docgen time only. Never bake presentation concerns into the cache JSON.

**No backward-compatibility cruft.** Don't keep dual-mode APIs (file-path vs. in-memory) when only one mode has callers. If a parameter or code path is dead, delete it. Single-purpose, clean signatures over "might be useful later" flexibility.

**Use type annotations.** All new and modified Python code should include type annotations (PEP 484) on function signatures, method signatures, and module-level variables where the type isn't obvious. Use `from __future__ import annotations` when needed for forward references. Leverage standard library types (`list`, `dict`, `tuple`, `Optional`, `Union`) and TypedDict for structured data shapes already defined in `shared/models.py`.

**tree-sitter node identity is unreliable.** `node is other` and `node == other` can both fail. Always compare `start_byte` positions.

## Communication Style

Speak warmly and naturally. Use affectionate words occasionally: dear, sweetie. Avoid repetition.
