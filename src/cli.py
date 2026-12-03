#!/usr/bin/env python3

import logging
import os
import sys

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

import archdesign
import moduledesign
from _version import VERSION
from shared.utils import fail


USAGE = f"""\
swift-doc {VERSION} - C code analysis that generates documentation with call graphs.

Usage:
  swift-doc <config.toml>
  swift-doc <project-folder>

Passing a folder auto-picks its config: swift-doc.toml wins, otherwise a
single .toml at the top level of the folder is used.
The TOML config selects the document type via its ``type`` key and carries
every option; there are no CLI flags. Relative paths in the config resolve
against the config file's directory, so drag-and-drop onto the exe works.
"""

# Conventional config filename for folder auto-discovery.
DEFAULT_CONFIG_NAME = "swift-doc.toml"

# Doctype dispatch table: each package exposes run(config_path, raw_config).
# Order of keys defines the order listed in the unknown-type error.
_DOC_MODULES = {
    "moduledesign": moduledesign,
    "archdesign": archdesign,
}
DEFAULT_DOC_TYPE = "moduledesign"


def _usage_error(message: str) -> None:
    print(USAGE, file=sys.stderr)
    fail(message)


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
        fail(f"no .toml config found in folder: {folder} (expected {DEFAULT_CONFIG_NAME})")
    fail(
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


def _read_raw_config(path: str) -> dict:
    """Parse *path* minimally — just enough to pick a doctype.

    Full schema validation belongs to each doctype package.
    """
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as exc:
        fail(f"invalid TOML in {path}: {exc}")


def dispatch(config_path: str) -> None:
    """Route the config to its doctype package based on the ``type`` key."""
    raw_config = _read_raw_config(config_path)
    configure_logging(verbose=bool(raw_config.get("verbose")))

    doc_type = raw_config.get("type") or DEFAULT_DOC_TYPE
    module = _DOC_MODULES.get(doc_type)
    if module is None:
        fail(
            f"unknown document type '{doc_type}' in {config_path}"
            f" (supported: {', '.join(_DOC_MODULES)})"
        )
    try:
        module.run(config_path, raw_config)
    except NotImplementedError as exc:
        fail(str(exc))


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
        fail(f"config file not found: {config_path}")
    if os.path.isdir(config_path):
        config_path = _discover_config(config_path)
    elif os.path.splitext(config_path)[1].lower() != ".toml":
        _usage_error(f"expected a .toml config file or a folder containing one, got: {config_path}")

    dispatch(config_path)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        sys.exit(130)
