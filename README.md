# swift-doc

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

```bash
swift-doc help
swift-doc config
swift-doc <config.toml>
swift-doc <project-folder>
```

Pass a TOML file or a folder containing exactly one top-level TOML file.
