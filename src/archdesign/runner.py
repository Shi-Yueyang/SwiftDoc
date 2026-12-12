"""archdesign config resolution and pipeline wiring.

``run(config_path, raw_config)`` is the doctype entry point invoked by cli
dispatch: schema via ``config.load_toml``, paths resolved against the
config file's directory, AI onboarding for ``ai = "on"``, then the pipeline.
"""

import os

from archdesign import pipeline
from archdesign.config import load_toml
from shared.manager import ensure_ai_config_interactive
from shared.utils import fail, get_default_cache_dir


def _resolve_relative(value: str, base_dir: str) -> str:
    """Resolve *value* against *base_dir* unless it is already absolute."""
    if os.path.isabs(value):
        return os.path.normpath(value)
    return os.path.normpath(os.path.join(base_dir, value))


def run(config_path: str, raw_config: dict) -> None:
    """Validate the archdesign TOML at *config_path* and run the pipeline.

    The config is (re)parsed through this doctype's own ``load_toml`` —
    schema ownership stays here, cli only pre-reads the ``type`` key.
    *raw_config* is part of the symmetric doctype contract and unused.
    """
    config = load_toml(config_path)
    config_dir = os.path.dirname(os.path.abspath(config_path))

    root_dir = _resolve_relative(config["root_dir"], config_dir)
    if not os.path.isdir(root_dir):
        fail(f"root_dir does not exist: {root_dir} (from {config_path})")

    cache_dir = _resolve_relative(
        config["cache_dir"] or str(get_default_cache_dir()), config_dir)
    output_folder = _resolve_relative(config["output_folder"], config_dir)

    # All cheap validation passed; anything interactive goes last.
    if config["ai"] == "on":
        ensure_ai_config_interactive()

    pipeline.run(root_dir=root_dir, cache_dir=cache_dir,
                 entrances=config["entrances"], modules=config["modules"],
                 output_folder=output_folder, config_path=config_path,
                 ai=config["ai"], doc_format=config["format"])
