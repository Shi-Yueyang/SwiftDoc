"""archdesign project config schema.

Standalone by design: nothing from ``moduledesign`` is imported here.
The key set is a placeholder until the document shape is specced;
validation keeps the ``shared.utils.fail`` Error/exit-1 convention.
"""

import sys

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from shared.utils import fail


_TOP_LEVEL_KEYS = {"type", "root_dir", "output_folder", "verbose"}

# Placeholder view names for the architecture document sections.
_VIEWS: tuple[str, ...] = ("FUNCTION", "INTERFACE", "UTILITIES")

ARCHDESIGN_CONFIG_TEMPLATE = '''\
# archdesign config -- scaffold template (generation not implemented yet)
# Usage: swift-doc <this file>
type = "archdesign"
root_dir = "."              # project root to analyze
# output_folder = "out"     # where generated docs will land
# verbose = false           # true enables debug logging

# Which architecture views to include (all default to true).
[views]
# FUNCTION = true
# INTERFACE = true
# UTILITIES = true
'''


def load_toml(path: str) -> dict:
    """Parse and validate an archdesign TOML config into a flat dict.

    Returns ``{type, root_dir, output_folder, verbose, views}``. Unknown
    keys are rejected outright — a config-only tool must not silently
    ignore typos.
    """
    with open(path, "rb") as f:
        raw = tomllib.load(f)

    unknown = sorted(set(raw) - _TOP_LEVEL_KEYS - {"views"})
    if unknown:
        fail(f"unknown key(s) {', '.join(unknown)} for type 'archdesign' in {path}")

    doc_type = raw.get("type")
    if doc_type is not None and doc_type != "archdesign":
        fail(f"config {path} declares type '{doc_type}', not 'archdesign'")

    root_dir = raw.get("root_dir")
    if not root_dir:
        fail(f"root_dir is required in {path}")

    views_raw = raw.get("views", {})
    unknown_views = sorted(set(views_raw) - set(_VIEWS))
    if unknown_views:
        fail(
            f"unknown view(s) {', '.join(unknown_views)} in {path}"
            f" (supported: {', '.join(_VIEWS)})"
        )
    for name, enabled in views_raw.items():
        if not isinstance(enabled, bool):
            fail(f"views.{name} must be a boolean in {path}")
    views: dict[str, bool] = {name: views_raw.get(name, True) for name in _VIEWS}

    return {
        "type": "archdesign",
        "root_dir": str(root_dir),
        "output_folder": raw.get("output_folder") or "out",
        "verbose": bool(raw.get("verbose")),
        "views": views,
    }
