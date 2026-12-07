"""archdesign project config schema (v2).

Standalone by design: nothing from ``moduledesign`` is imported here.
The analysis scope is the hand-curated ``entrances`` list — order there is
document order. See docs/archdesign-pipeline.md for the family model and
pipeline. Validation keeps the ``shared.utils.fail`` Error/exit-1 convention.
"""

import tomllib

from shared.utils import fail


_TOP_LEVEL_KEYS = {
    "type", "root_dir", "output_folder", "verbose",
    "entrances", "format", "ai", "cache_dir",
}

_FORMATS: tuple[str, ...] = ("docx", "markdown")
_AI_VALUES: tuple[str, ...] = ("on", "off")

ARCHDESIGN_CONFIG_TEMPLATE = '''\
# archdesign config
# Usage: swift-doc <this file>
type = "archdesign"
root_dir = "."              # project root to analyze
format = "docx"             # "docx" | "markdown"
ai = "off"                  # "on" enriches son descriptions via AI
# output_folder = "out"     # where generated docs land
# cache_dir = ".cache"      # override the platform default cache dir
# verbose = false           # true enables debug logging

# Analysis scope, hand-curated: every entrance function by name.
# Order here = document order. No discovery — list them all.
entrances = [
    "main",
]
'''


def load_toml(path: str) -> dict:
    """Parse and validate an archdesign TOML config into a flat dict.

    Returns ``{type, root_dir, output_folder, verbose, entrances, format,
    ai, cache_dir}``. Unknown keys are rejected outright — a config-only
    tool must not silently ignore typos.
    """
    with open(path, "rb") as f:
        raw = tomllib.load(f)

    unknown = sorted(set(raw) - _TOP_LEVEL_KEYS)
    if unknown:
        fail(f"unknown key(s) {', '.join(unknown)} for type 'archdesign' in {path}")

    doc_type = raw.get("type")
    if doc_type is not None and doc_type != "archdesign":
        fail(f"config {path} declares type '{doc_type}', not 'archdesign'")

    root_dir = raw.get("root_dir")
    if not root_dir:
        fail(f"root_dir is required in {path}")

    entrances = raw.get("entrances")
    if not isinstance(entrances, list) or not entrances:
        fail(f"entrances must be a non-empty list of function names in {path}")
    for i, name in enumerate(entrances):
        if not isinstance(name, str) or not name.strip():
            fail(f"entrances[{i}] must be a non-empty string in {path}")
    duplicates = sorted({n for n in entrances if entrances.count(n) > 1})
    if duplicates:
        fail(f"duplicate entrance name(s) {', '.join(duplicates)} in {path}")

    fmt = raw.get("format", "docx")
    if fmt not in _FORMATS:
        fail(f"invalid format = '{fmt}' in {path} (allowed: {', '.join(_FORMATS)})")

    ai = raw.get("ai", "off")
    if ai not in _AI_VALUES:
        fail(f"invalid ai = '{ai}' in {path} (allowed: {', '.join(_AI_VALUES)})")

    return {
        "type": "archdesign",
        "root_dir": str(root_dir),
        "output_folder": str(raw.get("output_folder") or "out"),
        "verbose": bool(raw.get("verbose")),
        "entrances": [name.strip() for name in entrances],
        "format": fmt,
        "ai": ai,
        "cache_dir": str(raw.get("cache_dir") or ""),
    }
