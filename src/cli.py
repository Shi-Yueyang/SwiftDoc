#!/usr/bin/env python3

import logging
import os
import sys
from types import SimpleNamespace

from shared.manager import ensure_ai_config_interactive
from moduledesign.toml_config import DEFAULT_CONFIG_NAME, load_toml
from _version import VERSION
from moduledesign.pipeline import run_extract_phase, run_docgen_phase
from shared.utils import get_default_cache_dir


USAGE = f"""\
swift-doc {VERSION} - C code analysis that generates documentation with call graphs.

Usage:
  swift-doc <config.toml>
  swift-doc <project-folder>

Passing a folder auto-picks its config: swift-doc.toml wins, otherwise a
single .toml at the top level of the folder is used.
All options live in the TOML config file; there are no CLI flags.
Relative paths in the config (root_dir, output_folder, cache_dir) resolve
against the config file's directory, so drag-and-drop onto the exe works.
"""

# Document types this build can generate.
SUPPORTED_TYPES: tuple[str, ...] = ("moduledesign",)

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


def _fail(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
    sys.exit(1)


def _usage_error(message: str) -> None:
    print(USAGE, file=sys.stderr)
    _fail(message)


def _discover_config(folder: str) -> str:
    """Pick the config TOML at the first level of a dragged-in *folder*.

    ``DEFAULT_CONFIG_NAME`` wins outright; otherwise the folder's only
    ``.toml`` file is used. Zero or several ambiguous candidates fail
    with a friendly message.
    """
    preferred = os.path.join(folder, DEFAULT_CONFIG_NAME)
    if os.path.isfile(preferred):
        return preferred
    candidates = sorted(
        name for name in os.listdir(folder)
        if name.lower().endswith(".toml") and os.path.isfile(os.path.join(folder, name))
    )
    if len(candidates) == 1:
        return os.path.join(folder, candidates[0])
    if not candidates:
        _fail(f"no .toml config found in folder: {folder} (expected {DEFAULT_CONFIG_NAME})")
    _fail(
        f"multiple .toml configs in folder: {folder}"
        f" - name one '{DEFAULT_CONFIG_NAME}' or drag the config file itself"
        f" (found: {', '.join(candidates)})"
    )


def configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    fmt = (
        "%(levelname)s %(name)s: %(message)s"
        if verbose
        else "%(levelname)s %(message)s"
    )
    logging.basicConfig(level=level, format=fmt, force=True)
    logging.getLogger("PIL").setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)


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


def run_from_config(config_path: str) -> None:
    """Load the TOML config at *config_path* and run extract + docgen phases.

    The TOML config is the only source of options — relative paths in it are
    resolved against the config file's directory (root_dir, output_folder,
    cache_dir) or against root_dir (analyse_dirs).
    """
    toml_config = load_toml(config_path)
    configure_logging(verbose=bool(toml_config.get("verbose")))

    doc_type = toml_config.get("type")
    if doc_type not in SUPPORTED_TYPES:
        _fail(
            f"unknown document type '{doc_type}' in {config_path}"
            f" (supported: {', '.join(SUPPORTED_TYPES)})"
        )

    config_dir = os.path.dirname(os.path.abspath(config_path))

    root_dir = toml_config.get("root_dir")
    if not root_dir:
        _fail(f"root_dir is required in {config_path}")
    root_dir = _resolve_relative(root_dir, config_dir)

    # Resolve every option that has a built-in default, then validate.
    options: dict[str, str | int] = {
        key: toml_config.get(key) or default for key, default in _DEFAULTS.items()
    }
    for key, allowed in _CHOICES.items():
        if options[key] not in allowed:
            _fail(
                f"invalid {key} = '{options[key]}' in {config_path}"
                f" (allowed: {', '.join(allowed)})"
            )
    try:
        ai_workers = int(options["ai_workers"])
    except ValueError:
        _fail(f"ai_workers must be an integer in {config_path}, got '{options['ai_workers']}'")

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
        _fail(str(exc))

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


def main() -> None:
    args = sys.argv[1:]

    if not args:
        _usage_error("no config file given")
    if args[0] in ("-h", "--help"):
        print(USAGE)
        return
    if len(args) > 1:
        _usage_error(
            f"unexpected arguments: {' '.join(args[1:])}"
            " - all options belong in the TOML config")

    config_path = args[0]
    if not os.path.exists(config_path):
        _fail(f"config file not found: {config_path}")
    if os.path.isdir(config_path):
        config_path = _discover_config(config_path)
    elif os.path.splitext(config_path)[1].lower() != ".toml":
        _usage_error(f"expected a .toml config file or a folder containing one, got: {config_path}")

    run_from_config(config_path)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        sys.exit(130)
