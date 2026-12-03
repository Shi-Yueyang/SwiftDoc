"""moduledesign config validation and pipeline orchestration.

All schema knowledge for the moduledesign document type lives here:
built-in defaults, choice validation, path resolution, and the wiring
of the extract and docgen phases. ``run()`` is the doctype entry point
invoked by cli dispatch.
"""

import os
from types import SimpleNamespace

from moduledesign.pipeline import run_docgen_phase, run_extract_phase
from moduledesign.toml_config import load_toml
from shared.manager import ensure_ai_config_interactive
from shared.utils import fail, get_default_cache_dir


# -- built-in defaults for generate params (used when TOML doesn't set them) --
_DEFAULTS: dict[str, str | int] = {
    "output_folder": "out",
    "format": "docx",
    "group_by": "file",
    "style": "plain",
    "ai": "off",
    "ai_workers": 6,
    "embedded_global_reference": "no",
    "out_param_location": "inputs",
}

# Valid values per option key, validated after TOML resolution.
_CHOICES: dict[str, tuple[str, ...]] = {
    "format": ("markdown", "docx"),
    "group_by": ("function", "file"),
    "style": ("plain", "slate", "fearless", "red", "table"),
    "ai": ("on", "off"),
    "embedded_global_reference": ("yes", "no"),
    "out_param_location": ("inputs", "outputs"),
}


def validate_paths(root_dir: str, analyse_dirs: list[str]) -> None:
    root_path = os.path.abspath(root_dir)
    for analyse_dir in analyse_dirs:
        analyse_path = os.path.abspath(analyse_dir)
        try:
            common_path = os.path.commonpath([root_path, analyse_path])
        except ValueError as exc:
            raise ValueError(f"analyse_dir must be inside root_dir: {analyse_dir}") from exc
        if common_path != root_path:
            raise ValueError(f"analyse_dir must be inside root_dir: {analyse_dir}")


def _resolve_relative(value: str, base_dir: str) -> str:
    """Resolve *value* against *base_dir* unless it is already absolute."""
    if os.path.isabs(value):
        return os.path.normpath(value)
    return os.path.normpath(os.path.join(base_dir, value))


def run(config_path: str, raw_config: dict) -> None:
    """Validate the moduledesign TOML at *config_path* and generate the docs.

    The config is (re)parsed through this doctype's own ``load_toml`` —
    schema ownership stays here, cli only pre-reads the ``type`` key.
    *raw_config* is part of the symmetric doctype contract and unused.

    Relative paths are resolved against the config file's directory
    (root_dir, output_folder, cache_dir) or against root_dir (analyse_dirs).
    """
    toml_config = load_toml(config_path)
    config_dir = os.path.dirname(os.path.abspath(config_path))

    root_dir = toml_config.get("root_dir")
    if not root_dir:
        fail(f"root_dir is required in {config_path}")
    root_dir = _resolve_relative(root_dir, config_dir)

    # Resolve every option that has a built-in default, then validate.
    options: dict[str, str | int] = {
        key: toml_config.get(key) or default for key, default in _DEFAULTS.items()
    }
    for key, allowed in _CHOICES.items():
        if options[key] not in allowed:
            fail(
                f"invalid {key} = '{options[key]}' in {config_path}"
                f" (allowed: {', '.join(allowed)})"
            )
    try:
        ai_workers = int(options["ai_workers"])
    except ValueError:
        fail(f"ai_workers must be an integer in {config_path}, got '{options['ai_workers']}'")

    # Path options resolve against the config dir; analyse_dirs against root_dir.
    output_folder = _resolve_relative(options.pop("output_folder"), config_dir)
    cache_dir = _resolve_relative(
        toml_config.get("cache_dir") or str(get_default_cache_dir()), config_dir)

    analyse_dirs = [_resolve_relative(d, root_dir) for d in
                    toml_config.get("analyse_dirs") or [root_dir]]

    ignore_calls = set(toml_config.get("ignore_calls") or [])
    ignore_types = set(toml_config.get("ignore_types") or [])
    ignore_kinds = toml_config.get("ignore_kinds") or []
    defines = set(toml_config.get("define_macros") or [])
    sections: dict[str, bool] = toml_config["sections"]

    try:
        validate_paths(root_dir, analyse_dirs)
    except ValueError as exc:
        fail(str(exc))

    # All cheap validation passed; anything interactive goes last.
    if options["ai"] == "on":
        ensure_ai_config_interactive()

    extract_args = SimpleNamespace(
        root_dir=root_dir,
        cache_dir=cache_dir,
        ai=options["ai"],
        ai_workers=ai_workers,
        analyse_dirs=analyse_dirs,
        defines=defines,
    )
    run_extract_phase(extract_args)

    docgen_args = SimpleNamespace(
        root_dir=root_dir,
        analyse_dirs=analyse_dirs,
        cache_dir=cache_dir,
        output_folder=output_folder,
        format=options["format"],
        group_by=options["group_by"],
        style=options["style"],
        ignore_calls=ignore_calls,
        ignore_types=ignore_types,
        ignore_kinds=ignore_kinds,
        sections=sections,
        embedded_global_reference=options["embedded_global_reference"],
        out_param_location=options["out_param_location"],
    )
    run_docgen_phase(docgen_args)

    print(f"Docs written to: {output_folder}")
