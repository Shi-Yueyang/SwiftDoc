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

## Build

Build the Windows onedir executable with PowerShell:

```powershell
python -m pip install -e .
$iconPath = (Resolve-Path assets/swift-doc.ico).Path
pyinstaller `
	--name swift-doc `
	--onedir `
	--contents-directory _internal `
	--paths src `
	--icon $iconPath `
	--collect-all tree_sitter `
	--collect-all tree_sitter_c `
	--distpath build/onedir-dist `
	--workpath build/onedir-work `
	--specpath build/onedir-spec `
	--clean `
	--noconfirm `
	src/cli.py
```

The executable bundle is written to `build/onedir-dist/swift-doc/`. The release workflow assembles the distributable files.

## Usage

```bash
swift-doc help
swift-doc config
swift-doc <config.toml>
swift-doc <project-folder>
```

Pass a TOML file or a folder containing exactly one top-level TOML file.
