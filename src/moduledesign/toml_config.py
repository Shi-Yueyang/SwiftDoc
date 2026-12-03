"""TOML project config loader.

Reads a swift-doc.toml (or any named) config file. The TOML config is the
single source of options: generation parameters, ignore lists, preprocessor
defines, and section toggles.
"""

import os
import sys

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


# Keys that can appear at the top level of a TOML config.
_TOP_LEVEL_KEYS = {
    "root_dir", "output_folder", "cache_dir",
    "format", "group_by", "style", "ai", "ai_workers", "analyse_dirs", "type",
    "embedded_global_reference", "out_param_location", "verbose",
}

# Keys that appear under [ignore]
_IGNORE_KEYS = {"calls", "types"}

# Template project config shipped in the Windows release artifact
DEFAULT_CONFIG_TEMPLATE = '''\
# swift-doc.toml -- project config template
# Usage: swift-doc swift-doc.toml   (or drag this file onto swift-doc.exe)
# This config file is the only way to set options — there are no CLI flags.
# Relative paths (root_dir, output_folder, cache_dir) resolve against this
# file's directory; analyse_dirs entries resolve against root_dir.
# Uncomment and modify fields as needed; omitted fields use the defaults shown.

type = "moduledesign"       # document type: "moduledesign"
root_dir = "."              # project root to analyze

# --- Output options ---
# output_folder = "out"     # where generated docs land
# format = "docx"           # "docx" | "markdown"
# group_by = "file"         # "file" | "function"
# style = "plain"           # "plain" | "slate" | "fearless" | "red" | "table"
# embedded_global_reference = "no"    # "yes" | "no": embed renumbered type references per document
# out_param_location = "inputs"       # "inputs" | "outputs": where to place out-only pointer params

# --- Extraction options ---
# ai = "off"                # "off" | "on" (on triggers first-run AI onboarding)
# ai_workers = 6            # number of parallel AI workers for enrichment
# cache_dir = ".analysis"   # override the platform default cache dir
# analyse_dirs = []         # scope docs to specific subdirectories/files under root_dir
# Example:
#   analyse_dirs = ["src/core", "src/utils"]
#   analyse_dirs = ["src/main.c"]              # single file

# --- Debug ---
# verbose = false           # true enables debug logging

# --- Ignore lists ---
[ignore]
calls = []                   # function names to exclude from call graphs
types = []                   # type names to skip during extraction
kinds = []                   # type kinds to skip: struct, union, enum, typedef

# --- Preprocessor defines ---
[define]
macros = []                  # preprocessor macro names to mark as defined
# Example:
#   macros = ["DEBUG", "FEATURE_X", "VERSION=2"]

# --- Section toggles ---
# Set any key to false to skip that section in generated docs.
[sections]
module_description = true
module_summary = true
inputs = true
outputs = true
global_data = true
local_data = true
algorithm = true
interface = true
appendix = true
'''


def load_toml(path: str) -> dict:
    """Parse a TOML config file and return a flat config dict.

    Returns a dict with string keys.  Keys not present in the file
    are set to None so that the caller can distinguish "not set"
    from "set to an empty value".

    Schema returned::

        {
            "root_dir": str | None,
            "output_folder": str | None,
            "cache_dir": str | None,
            "format": str | None,
            "group_by": str | None,
            "style": str | None,
            "ai": str | None,
            "analyse_dirs": list[str] | None,
            "ignore_calls": list[str] | None,
            "ignore_types": list[str] | None,
        }
    """
    with open(path, "rb") as f:
        raw = tomllib.load(f)

    config: dict = {}

    # Top-level keys
    for key in _TOP_LEVEL_KEYS:
        val = raw.get(key)
        if val is not None and not isinstance(val, str) and key not in ("analyse_dirs", "verbose"):
            val = str(val)
        config[key] = val

    # type defaults to "moduledesign" for backward compat
    if config.get("type") is None:
        config["type"] = "moduledesign"

    # analyse_dirs can be a list of strings
    config["analyse_dirs"] = raw.get("analyse_dirs")

    # [ignore] section
    ignore = raw.get("ignore", {})
    config["ignore_calls"] = ignore.get("calls")
    config["ignore_types"] = ignore.get("types")
    config["ignore_kinds"] = ignore.get("kinds")

    # [define] section
    define = raw.get("define", {})
    config["define_macros"] = define.get("macros")

    # [sections] section — dict of bool toggles, defaults to True
    _SECTION_KEYS = {
        "module_description", "module_summary", "inputs", "outputs",
        "global_data", "local_data", "algorithm", "interface", "appendix",
    }
    sections_raw = raw.get("sections", {})
    sections = {}
    for key in _SECTION_KEYS:
        sections[key] = sections_raw.get(key, True)
    config["sections"] = sections

    return config
