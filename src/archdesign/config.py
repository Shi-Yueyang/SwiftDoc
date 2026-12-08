"""archdesign project config schema (v3).

Standalone by design: nothing from ``moduledesign`` is imported here.
The analysis scope is a hand-curated list of **modules**, each naming a
document module (verbatim display text) and the entrance functions it
groups. The flattened entrance list — module order, then in-module order —
is the document order and every downstream stage's ``entrances``; nothing
outside this package learns the word "module". See
docs/archdesign-pipeline.md for the family model and pipeline. Validation
keeps the ``shared.utils.fail`` Error/exit-1 convention.
"""

import tomllib

from shared.utils import fail


_TOP_LEVEL_KEYS = {
    "type", "root_dir", "output_folder", "verbose",
    "modules", "format", "ai", "cache_dir",
}

_MODULE_KEYS = {"name", "entrances"}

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

# Analysis scope, hand-curated, grouped into document modules.
# Module order = document order; entrances order = section order within
# a module. No discovery — list every entrance, in exactly one module.
# One [[modules]] block holding everything is a valid flat document.
[[modules]]
name = "Main module"
entrances = [
    "main",
]
'''


def _validate_module(modules: list, index: int, path: str) -> list[str]:
    """Validate one ``[[modules]]`` table; return its cleaned entrances."""
    module = modules[index]
    label = f"modules[{index}]"
    if not isinstance(module, dict):
        fail(f"{label} must be a table with keys name and entrances in {path}")
    unknown = sorted(set(module) - _MODULE_KEYS)
    if unknown:
        fail(f"unknown key(s) {', '.join(unknown)} in {label} of {path} "
             f"(allowed: name, entrances)")
    name = module.get("name")
    if not isinstance(name, str) or not name.strip():
        fail(f"{label}.name must be a non-empty string in {path}")
    entrances = module.get("entrances")
    if not isinstance(entrances, list) or not entrances:
        fail(f"{label}.entrances must be a non-empty list of function "
             f"names in {path}")
    cleaned: list[str] = []
    for i, fn in enumerate(entrances):
        if not isinstance(fn, str) or not fn.strip():
            fail(f"{label}.entrances[{i}] must be a non-empty string "
                 f"in {path}")
        cleaned.append(fn.strip())
    dupes = sorted({n for n in cleaned if cleaned.count(n) > 1})
    if dupes:
        fail(f"duplicate entrance name(s) {', '.join(dupes)} in {label} "
             f"of {path}")
    return cleaned


def load_toml(path: str) -> dict:
    """Parse and validate an archdesign TOML config into a flat dict.

    Returns ``{type, root_dir, output_folder, verbose, modules, entrances,
    format, ai, cache_dir}`` — ``entrances`` flattened from ``modules`` in
    document order. Unknown keys (top level or inside a module) are
    rejected outright — a config-only tool must not silently ignore typos.
    The v2 top-level ``entrances`` key gets its own guided error.
    """
    with open(path, "rb") as f:
        raw = tomllib.load(f)

    if "entrances" in raw:
        fail(f"{path} uses the v2 'entrances' key — it was replaced by "
             "named groups: add one or more [[modules]] tables, each with "
             "a name and its entrances list")

    unknown = sorted(set(raw) - _TOP_LEVEL_KEYS)
    if unknown:
        fail(f"unknown key(s) {', '.join(unknown)} for type 'archdesign' in {path}")

    doc_type = raw.get("type")
    if doc_type is not None and doc_type != "archdesign":
        fail(f"config {path} declares type '{doc_type}', not 'archdesign'")

    root_dir = raw.get("root_dir")
    if not root_dir:
        fail(f"root_dir is required in {path}")

    modules_raw = raw.get("modules")
    if not isinstance(modules_raw, list) or not modules_raw:
        fail("modules must be a non-empty list of [[modules]] tables "
             f"(each with name and entrances) in {path}")

    modules: list[dict] = []
    entrances: list[str] = []
    for i in range(len(modules_raw)):
        cleaned = _validate_module(modules_raw, i, path)
        modules.append({"name": modules_raw[i]["name"].strip(),
                        "entrances": cleaned})
        for fn in cleaned:
            if fn in entrances:
                fail(f"duplicate entrance name(s) {fn} across modules "
                     f"in {path}")
        entrances.extend(cleaned)

    dup_names = sorted({m["name"] for m in modules
                        if [x["name"] for x in modules].count(m["name"]) > 1})
    if dup_names:
        fail(f"duplicate module name(s) {', '.join(dup_names)} in {path}")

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
        "modules": modules,
        "entrances": entrances,
        "format": fmt,
        "ai": ai,
        "cache_dir": str(raw.get("cache_dir") or ""),
    }
