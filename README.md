# swift-doc

C code analysis CLI that generates documentation with call graphs.

## Quick Start

```bash
# Setup
python -m venv .venv && source .venv/bin/activate
pip install -e .

# Run on the built-in C example
swift-doc examples/c/swift-doc.toml
```

Output lands in the config's `output_folder` (default `out/` next to the config
file) — docs per file, call-graph PNGs in `figures/`, and a type appendix.

## Usage

Point swift-doc at a TOML config file — or at a folder containing one:

```bash
swift-doc <config.toml>
swift-doc <project-folder>   # uses the folder's single top-level .toml
```

On Windows, drag a `swift-doc.toml` — or its folder, when it is the only `.toml`
inside — onto `swift-doc.exe` for the same result.
The config file carries every option. Relative paths (`root_dir`,
`output_folder`, `cache_dir`) resolve against the config file's directory,
and `analyse_dirs` entries resolve against `root_dir`.

Start from the template config in the release bundle, or from the worked
example at [`examples/c/swift-doc.toml`](examples/c/swift-doc.toml).

### Document types

The config's required `type` key selects the document:

- **`moduledesign`** (default) — the shipped document: a design doc per
  function/file with call graphs and a type appendix.
- **`archdesign`** — architecture document: one markdown file per
  configured module, each entrance a section with its declaration,
  callers, inputs and a depth-1 son table. `format = "docx"` still reports
  a friendly "not implemented" — use `markdown`.

## Project Configuration (`swift-doc.toml`)

| Key | Default | Description |
|---|---|---|
| `type` | *required* | Document type: `moduledesign` (shipped) or `archdesign` (markdown) |
| `root_dir` | *required* | Project root to analyze |
| `analyse_dirs` | `[root_dir]` | Subset of directories/files to generate docs for |
| `cache_dir` | platform cache | Intermediate JSON directory |
| `output_folder` | `out` | Output directory for docs and figures |
| `ai` | `off` | `on` / `off` for AI-generated descriptions |
| `ai_workers` | `6` | Number of parallel AI workers for enrichment |
| `format` | `docx` | Output format (`markdown`, `docx`; archdesign supports markdown only) |
| `group_by` | `file` | Group docs per `function` or per `file` |
| `style` | `plain` | Call-graph style (`plain`/`slate`/`fearless`/`red` images, or `table` inline) |
| `embedded_global_reference` | `no` | Embed renumbered type references (A_1, A_2, …) in each document |
| `out_param_location` | `inputs` | Place out-only pointer params under inputs or outputs |
| `verbose` | `false` | Enable debug logging |
| `[ignore] calls` | `[]` | Function names to exclude from call graphs |
| `[ignore] types` | `[]` | Type names to exclude from extraction |
| `[ignore] kinds` | `[]` | Type kinds to exclude: struct, union, enum, typedef |
| `[define] macros` | `[]` | Preprocessor macros to mark as defined |
| `[sections] *` | all `true` | Set any section key to `false` to skip it in generated docs |

Example:

```toml
root_dir = "my-project"

# Output options
output_folder = "out"
format = "docx"
group_by = "file"
style = "plain"

# Extraction options
ai = "off"
# cache_dir = ".analysis"
# analyse_dirs = ["my-project/sub", "my-project/other"]

# Ignore lists
[ignore]
calls = ["memcpy", "memset", "free"]
types = ["noisy_type"]
kinds = []
```

## AI Configuration

Set `ai = "on"` to enrich descriptions with AI. The first run prompts you
through an interactive onboarding (API key, base URL, model name); settings
are stored per-user and stay editable in that file:

| OS | Path |
|---|---|
| Linux | `~/.config/swift-doc/config.json` |
| macOS | `~/Library/Application Support/swift-doc/config.json` |
| Windows | `%APPDATA%\swift-doc\config.json` |

Keys: `api_key`, `base_url`, `model_name` (required); `temperature` (1.0),
`max_tokens` (800), `retry_count` (1) (optional).

## Windows Release

The `Build Windows release` GitHub workflow ships an artifact with:

- `swift-doc.exe` — the single-file executable
- `README.md`
- `swift-doc.toml` — the template project config

Build the exe locally with:

```bash
pip install pyinstaller
pyinstaller --name swift-doc --onefile --clean --paths src src/cli.py
# dist/swift-doc.exe
```

## Running Tests

```bash
pytest tests/ -v
pytest tests/test_module_analysis.py -v
pytest tests/test_module_analysis.py::TestAnalyzePointerDirections -v
```
